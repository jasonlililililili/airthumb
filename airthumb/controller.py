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
from .visual import Region, VisualState, render_grid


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
        self._visual_states: dict[str, VisualState] = {}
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
            backend = getattr(device, "backend_name", None)
            elements = prune_source(
                source,
                device.platform,
                viewport,
                max_elements=self.max_elements,
            )
            if (
                not elements
                and backend == "uiautomator2"
                and getattr(device, "_backend_mode", None) == "auto"
                and hasattr(device, "adb_source")
            ):
                try:
                    adb_xml = device.adb_source()
                    adb_elements = prune_source(
                        adb_xml,
                        device.platform,
                        viewport,
                        max_elements=self.max_elements,
                    )
                except DeviceError:
                    adb_elements = []
                if adb_elements:
                    elements = adb_elements
                    backend = "adb"
                    if hasattr(device, "record_ua2_compatibility_warning"):
                        device.record_ua2_compatibility_warning(
                            f"UIAutomator2 returned 0 elements while ADB found {len(adb_elements)}"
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
                backend=backend,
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
        uses_element_map = any(
            isinstance(action, dict)
            and (
                "id" in action
                or "selector" in action
                or (
                    str(action.get("op") or "") in {"type", "replace"}
                    and "point" not in action
                )
            )
            for action in actions
        )
        if expected_generation is not None and uses_element_map:
            self._ensure_current_generation(name, int(expected_generation))
        elif uses_element_map and name not in self._observations:
            self.observe(name)

        results = []
        for action in actions:
            if not isinstance(action, dict):
                raise DeviceError("Every action must be an object")
            operation = str(action.get("op") or "")
            if operation == "tap":
                if "point" in action:
                    point = self._device_point(device, action["point"])
                    device.tap(*point)
                    results.append({"op": "tap", "point": list(point)})
                elif "visualCell" in action:
                    point = self.visual_cell_point(
                        name, int(action["visualCell"])
                    )
                    device.tap(*point)
                    results.append(
                        {
                            "op": "tap",
                            "visualCell": int(action["visualCell"]),
                            "point": list(point),
                        }
                    )
                else:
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

        observation = None
        if payload.get("refresh", True):
            operation = str(actions[-1].get("op") or "")
            observation = (
                self._observations.get(name)
                if operation == "wait"
                else self.observe(name)
            )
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

    def screenshot(
        self,
        device_name: str | None = None,
        region: Region | None = None,
        grid: int | None = None,
        max_edge: int | None = None,
    ) -> bytes:
        name = self._resolve_device_name(device_name)
        device = self._devices[name]
        image = device.screenshot()
        if region is None and grid is None and max_edge is None:
            return image
        return render_grid(
            image,
            region=region or (0.0, 0.0, 1.0, 1.0),
            grid=grid,
            max_edge=max_edge or 960,
        )

    def visual_state(self, device_name: str | None = None) -> dict:
        name = self._resolve_device_name(device_name)
        return self._visual(name).to_dict()

    def visual_reset(
        self, device_name: str | None = None, grid: int = 3
    ) -> dict:
        name = self._resolve_device_name(device_name)
        state = self._visual(name)
        state.reset(grid)
        return state.to_dict()

    def visual_zoom(
        self, device_name: str | None, cell: int
    ) -> dict:
        name = self._resolve_device_name(device_name)
        state = self._visual(name)
        state.zoom(cell)
        return state.to_dict()

    def visual_undo(self, device_name: str | None = None) -> dict:
        name = self._resolve_device_name(device_name)
        state = self._visual(name)
        state.undo()
        return state.to_dict()

    def visual_screenshot(
        self,
        device_name: str | None = None,
        max_edge: int = 960,
    ) -> bytes:
        name = self._resolve_device_name(device_name)
        state = self._visual(name)
        device = self._devices[name]
        return render_grid(
            device.screenshot(),
            region=state.region,
            grid=state.grid,
            max_edge=max_edge,
        )

    def visual_cell_point(
        self, device_name: str | None, cell: int
    ) -> tuple[int, int]:
        name = self._resolve_device_name(device_name)
        device = self._devices[name]
        viewport = device.viewport()
        if viewport is None:
            raise DeviceError("Cannot convert visual cell without device viewport")
        return self._visual(name).cell_point(cell, viewport)

    def recipes(self) -> list[str]:
        return list_recipes(self.recipe_directory)

    def run_recipe(self, name: str, payload: dict[str, Any]) -> dict:
        recipe = load_recipe(self.recipe_directory, name)
        device_name = self._resolve_device_name(
            payload.get("device") or recipe.get("device")
        )
        approved = payload.get("approvePayment") is True
        refresh = payload.get("refresh", True) is not False
        results = []
        observation = None
        needs_refresh = False

        for index, step in enumerate(recipe["steps"], start=1):
            if not isinstance(step, dict):
                raise PolicyError(f"Recipe step {index} must be an object")
            enforce_action_policy(step, approved)
            operation = str(step.get("op") or "")
            if operation == "assert":
                observation = self.observe(device_name)
                needs_refresh = False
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
                "refresh": refresh and step.get("refresh", False) is True,
            }
            if self._observations.get(device_name):
                action_payload["generation"] = self._observations[
                    device_name
                ].generation
            result = self.perform_actions(action_payload)
            results.append({"step": index, **result})
            if result.get("observation"):
                observation = self._observations[device_name]
                needs_refresh = False
            elif operation == "wait":
                observation = self._observations.get(device_name)
                needs_refresh = False
            else:
                needs_refresh = True

        if refresh and needs_refresh:
            observation = self.observe(device_name)

        response = {
            "recipe": name,
            "device": device_name,
            "results": results,
        }
        if observation is not None:
            response["observation"] = observation.to_dict()
        return response

    def setup_ua2(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("authorize") is not True:
            raise PolicyError(
                "Installing or starting UIAutomator2 requires explicit authorization "
                "('authorize': true or running 'airthumb setup-ua2')."
            )
        name = self._resolve_device_name(payload.get("device"))
        device = self._devices[name]
        if device.platform != "android":
            raise DeviceError(
                f"setup-ua2 is only supported for Android devices (got {device.platform})"
            )
        from .ua2_setup import setup_ua2_on_device

        with self._lock:
            return setup_ua2_on_device(
                device,
                version=payload.get("version"),
                server_apk=payload.get("serverApk"),
                test_apk=payload.get("testApk"),
                start_only=payload.get("startOnly") is True,
                timeout_sec=float(payload.get("timeoutSec", 20.0)),
            )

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
            raise DeviceError("Points must be [x, y]")
        return int(value[0]), int(value[1])

    def _visual(self, name: str) -> VisualState:
        if name not in self._visual_states:
            self._visual_states[name] = VisualState(device=name)
        return self._visual_states[name]

    def _device_point(
        self, device: DeviceAdapter, value: Any
    ) -> tuple[int, int]:
        point = self._point(value)
        viewport = device.viewport()
        if viewport is None:
            return point
        x, y = point
        width, height = viewport
        if x < 0 or y < 0 or x >= width or y >= height:
            raise DeviceError(
                f"Point {point} is outside viewport {viewport}"
            )
        return point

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
