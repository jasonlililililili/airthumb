from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from .devices import DeviceAdapter, create_device
from .errors import DeviceError, PolicyError, StaleGenerationError
from .models import Element, Observation
from .pruner import prune_source, screen_key
from .recipes import enforce_action_policy, list_recipes, load_recipe


class Controller:
    def __init__(self, config: dict[str, Any]):
        self.config = config
        self.default_device = str(config["defaultDevice"])
        self.max_elements = int(config.get("maxElements", 100))
        self.recipe_directory = Path(
            config.get("recipeDirectory", "recipes")
        ).resolve()
        self._devices = {
            name: create_device(name, device_config)
            for name, device_config in config["devices"].items()
        }
        self._observations: dict[str, Observation] = {}
        self._generations: dict[str, int] = {
            name: 0 for name in self._devices
        }
        self._lock = threading.RLock()

    @property
    def device_names(self) -> list[str]:
        return sorted(self._devices)

    def status(self) -> dict:
        devices = {}
        futures = {}
        with ThreadPoolExecutor(max_workers=len(self._devices)) as executor:
            for name, device in self._devices.items():
                futures[executor.submit(self._device_status, name, device)] = name
            for future in as_completed(futures):
                name = futures[future]
                devices[name] = future.result()
        return {
            "state": "ready"
            if all(device.get("state") != "error" for device in devices.values())
            else "degraded",
            "defaultDevice": self.default_device,
            "devices": devices,
        }

    @staticmethod
    def _device_status(name: str, device: DeviceAdapter) -> dict:
        try:
            return {
                "platform": device.platform,
                "session": (
                    getattr(device, "session_id", None)
                    if device.platform == "ios"
                    else None
                ),
                **device.status(),
            }
        except DeviceError as exc:
            return {
                "platform": device.platform,
                "state": "error",
                "error": str(exc),
            }

    def device_config(self, name: str) -> dict:
        try:
            return self.config["devices"][name]
        except KeyError as exc:
            raise DeviceError(f"Unknown device: {name}") from exc

    def observe(self, device_name: str | None = None) -> Observation:
        name = self._resolve_device_name(device_name)
        with self._lock:
            device = self._devices[name]
            device.ensure_started()
            viewport = device.viewport()
            source = device.source()
            active_app = device.active_app()
            elements = prune_source(
                source,
                device.platform,
                viewport,
                max_elements=self.max_elements,
            )
            self._generations[name] += 1
            observation = Observation(
                device=name,
                platform=device.platform,
                app=active_app,
                generation=self._generations[name],
                viewport=viewport,
                screen_key=screen_key(active_app, elements),
                elements=elements,
            )
            self._observations[name] = observation
            return observation

    def perform_actions(
        self, payload: dict[str, Any]
    ) -> dict[str, Any]:
        name = self._resolve_device_name(payload.get("device"))
        device = self._devices[name]
        actions = payload.get("actions")
        if not isinstance(actions, list) or not actions:
            raise DeviceError("'actions' must be a non-empty list")

        expected_generation = payload.get("generation")
        if expected_generation is not None:
            self._ensure_current_generation(name, int(expected_generation))
        elif name not in self._observations:
            self.observe(name)

        results = []
        for action in actions:
            if not isinstance(action, dict):
                raise DeviceError("Every action must be an object")
            operation = str(action.get("op") or "")
            if operation == "tap":
                element = self._element(name, action)
                device.tap(*element.center)
                results.append({"op": "tap", "element": element.index})
            elif operation in {"type", "replace"}:
                element = self._element(name, action)
                text = str(action.get("text", ""))
                if operation == "type":
                    device.type_into(element, text)
                else:
                    device.clear_and_type(element, text)
                results.append(
                    {"op": operation, "element": element.index, "length": len(text)}
                )
            elif operation == "swipe":
                start, end = self._swipe_points(device, action)
                device.swipe(start, end)
                results.append({"op": "swipe", "direction": action.get("direction")})
            elif operation == "home":
                device.home()
                results.append({"op": "home"})
            elif operation == "back":
                device.back()
                results.append({"op": "back"})
            elif operation == "launch":
                app = str(action.get("app") or self.device_config(name).get("bundleId") or "")
                if not app:
                    raise DeviceError("launch requires 'app' or a configured bundleId")
                device.launch(app)
                results.append({"op": "launch", "app": app})
            elif operation == "wait":
                timeout_ms = int(action.get("timeoutMs", 10000))
                match = self.wait_for(name, action, timeout_ms)
                results.append(
                    {"op": "wait", "matched": True, "generation": match.generation}
                )
            else:
                raise DeviceError(f"Unsupported action: {operation}")

        observation = self.observe(name) if payload.get("refresh", True) else None
        return {
            "device": name,
            "results": results,
            "observation": observation.to_dict() if observation else None,
        }

    def wait_for(
        self,
        device_name: str | None,
        predicate: dict[str, Any],
        timeout_ms: int = 10000,
    ) -> Observation:
        name = self._resolve_device_name(device_name)
        deadline = time.monotonic() + timeout_ms / 1000
        interval_ms = int(predicate.get("intervalMs", 350))
        last_observation: Observation | None = None

        while time.monotonic() <= deadline:
            last_observation = self.observe(name)
            if self._matches(last_observation, predicate):
                return last_observation
            time.sleep(interval_ms / 1000)

        summary = last_observation.screen_key if last_observation else "unobserved"
        raise DeviceError(
            f"Wait condition was not met within {timeout_ms}ms (screen {summary})"
        )

    def screenshot(self, device_name: str | None = None) -> bytes:
        name = self._resolve_device_name(device_name)
        device = self._devices[name]
        device.ensure_started()
        return device.screenshot()

    def recipes(self) -> list[str]:
        return list_recipes(self.recipe_directory)

    def run_recipe(self, name: str, payload: dict[str, Any]) -> dict:
        recipe = load_recipe(self.recipe_directory, name)
        device_name = self._resolve_device_name(
            payload.get("device") or recipe.get("device")
        )
        approved = payload.get("approvePayment") is True
        results = []

        for index, step in enumerate(recipe["steps"], start=1):
            if not isinstance(step, dict):
                raise PolicyError(f"Recipe step {index} must be an object")
            enforce_action_policy(step, approved)
            operation = str(step.get("op") or "")
            if operation == "assert":
                observation = self.observe(device_name)
                if not self._matches(observation, step):
                    raise DeviceError(
                        f"Recipe assertion failed at step {index}: {step}"
                    )
                results.append(
                    {
                        "step": index,
                        "op": "assert",
                        "generation": observation.generation,
                    }
                )
                continue

            action_payload = {
                "device": device_name,
                "actions": [step],
                "refresh": step.get("refresh", True),
            }
            if self._observations.get(device_name):
                action_payload["generation"] = self._observations[
                    device_name
                ].generation
            result = self.perform_actions(action_payload)
            results.append({"step": index, **result})

        return {
            "recipe": name,
            "device": device_name,
            "results": results,
        }

    def close(self) -> None:
        for device in self._devices.values():
            device.close()

    def _resolve_device_name(self, name: str | None) -> str:
        resolved = str(name or self.default_device)
        if resolved not in self._devices:
            raise DeviceError(f"Unknown device: {resolved}")
        return resolved

    def _ensure_current_generation(self, name: str, generation: int) -> None:
        current = self._generations.get(name, 0)
        if generation != current:
            raise StaleGenerationError(
                f"Element generation {generation} is stale; current generation is {current}"
            )

    def _element(self, name: str, action: dict[str, Any]) -> Element:
        observation = self._observations.get(name)
        if observation is None:
            observation = self.observe(name)

        index = action.get("id")
        selector = action.get("selector")
        if index is not None:
            wanted_index = int(index)
            for element in observation.elements:
                if element.index == wanted_index:
                    return element
            raise DeviceError(f"Element id {wanted_index} was not found")

        if isinstance(selector, str) and selector:
            for element in observation.elements:
                if selector.casefold() in {
                    element.text.casefold(),
                    (element.label or "").casefold(),
                    (element.name or "").casefold(),
                    (element.resource_id or "").casefold(),
                }:
                    return element
            raise DeviceError(f"Element selector '{selector}' was not found")

        if isinstance(selector, dict):
            for element in observation.elements:
                matched = True
                for field in ("role", "text", "name", "label", "resourceId", "value"):
                    expected = selector.get(field)
                    if expected is None:
                        continue
                    actual = {
                        "role": element.role,
                        "text": element.text,
                        "name": element.name,
                        "label": element.label,
                        "resourceId": element.resource_id,
                        "value": element.value,
                    }[field]
                    if str(expected).casefold() != str(actual or "").casefold():
                        matched = False
                        break
                if matched:
                    return element
            raise DeviceError(f"Element selector did not match: {selector}")

        raise DeviceError("Action requires 'id' or 'selector'")

    def _swipe_points(
        self, device: DeviceAdapter, action: dict[str, Any]
    ) -> tuple[tuple[int, int], tuple[int, int]]:
        if "from" in action and "to" in action:
            start = self._point(action["from"])
            end = self._point(action["to"])
            return start, end

        viewport = device.viewport()
        if viewport is None:
            raise DeviceError("Cannot swipe without device viewport")
        width, height = viewport
        direction = str(action.get("direction", "")).lower()
        center_x = int(width / 2)
        center_y = int(height / 2)
        if direction in {"up", "scroll_down"}:
            return (center_x, int(height * 0.78)), (center_x, int(height * 0.25))
        if direction in {"down", "scroll_up"}:
            return (center_x, int(height * 0.25)), (center_x, int(height * 0.78))
        if direction == "left":
            return (int(width * 0.8), center_y), (int(width * 0.2), center_y)
        if direction == "right":
            return (int(width * 0.2), center_y), (int(width * 0.8), center_y)
        raise DeviceError("Swipe requires direction or 'from' and 'to' points")

    @staticmethod
    def _point(value: Any) -> tuple[int, int]:
        if not isinstance(value, list) or len(value) != 2:
            raise DeviceError("Swipe points must be [x, y]")
        return int(value[0]), int(value[1])

    @staticmethod
    def _matches(observation: Observation, predicate: dict[str, Any]) -> bool:
        contains = predicate.get("contains")
        role = predicate.get("role")
        value = predicate.get("value")
        for element in observation.elements:
            if contains is not None and str(contains).casefold() not in element.text.casefold():
                continue
            if role is not None and str(role).casefold() != element.role.casefold():
                continue
            if value is not None and str(value).casefold() != str(
                element.value or ""
            ).casefold():
                continue
            return True
        return False
