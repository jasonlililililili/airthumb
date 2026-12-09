from __future__ import annotations

import hashlib
import re
from typing import Any
from xml.etree import ElementTree

from .errors import DeviceError
from .models import Element


INTERACTIVE_ROLES = {
    "Button",
    "Cell",
    "CheckBox",
    "ComboBox",
    "Icon",
    "ImageButton",
    "Key",
    "Link",
    "RadioButton",
    "SearchField",
    "SecureTextField",
    "Switch",
    "Tab",
    "TextField",
    "TextView",
}
FRAME_PATTERN = re.compile(
    r"\{\{(-?\d+(?:\.\d+)?),\s*(-?\d+(?:\.\d+)?)\},\s*"
    r"\{(-?\d+(?:\.\d+)?),\s*(-?\d+(?:\.\d+)?)\}\}"
)


def prune_source(
    source: Any,
    platform: str,
    viewport: tuple[int, int] | None,
    max_elements: int = 100,
) -> list[Element]:
    if platform == "ios":
        candidates = _prune_wda_source(source, viewport)
    elif platform == "android":
        candidates = _prune_android_source(source, viewport)
    else:
        raise DeviceError(f"Cannot prune unknown platform: {platform}")

    deduplicated = []
    seen = set()
    for candidate in candidates:
        key = (
            candidate.role,
            candidate.text,
            candidate.value,
            candidate.bounds,
        )
        if key in seen:
            continue
        seen.add(key)
        deduplicated.append(candidate)

    deduplicated.sort(key=lambda element: (element.center[1], element.center[0]))
    return [
        Element(
            index=index,
            role=element.role,
            text=element.text,
            center=element.center,
            bounds=element.bounds,
            value=element.value,
            name=element.name,
            label=element.label,
            resource_id=element.resource_id,
            actionable=element.actionable,
        )
        for index, element in enumerate(deduplicated[:max_elements], start=1)
    ]


def screen_key(app: str, elements: list[Element]) -> str:
    lines = [app]
    for element in elements[:40]:
        lines.append(f"{element.role}:{element.text}:{element.value or ''}")
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()[:12]


def _prune_wda_source(
    source: Any, viewport: tuple[int, int] | None
) -> list[Element]:
    if isinstance(source, str):
        raise DeviceError("WDA source was not JSON")
    root = source.get("value", source)
    if not isinstance(root, dict):
        raise DeviceError("WDA source did not contain a hierarchy object")

    elements: list[Element] = []

    def walk(node: dict[str, Any]) -> None:
        visible = node.get("isVisible") not in (False, 0, "0")
        enabled = node.get("isEnabled") not in (False, 0, "0")
        role = str(node.get("type") or "Other").removeprefix("XCUIElementType")
        bounds = _parse_wda_frame(str(node.get("frame") or ""))
        label = _string_or_none(node.get("label"))
        name = _string_or_none(node.get("name"))
        value = _string_or_none(node.get("value"))
        text = label or name or value
        actionable = role in INTERACTIVE_ROLES and enabled

        if visible and bounds and text and _intersects_viewport(bounds, viewport):
            if actionable or role in {"StaticText"}:
                elements.append(
                    _new_element(
                        role=role,
                        text=text,
                        bounds=bounds,
                        value=value,
                        name=name,
                        label=label,
                        actionable=actionable,
                    )
                )

        for child in node.get("children") or []:
            if isinstance(child, dict):
                walk(child)

    walk(root)
    return elements


def _prune_android_source(
    source: Any, viewport: tuple[int, int] | None
) -> list[Element]:
    if not isinstance(source, str):
        raise DeviceError("ADB source was not XML")
    try:
        root = ElementTree.fromstring(source)
    except ElementTree.ParseError as exc:
        raise DeviceError(f"Could not parse uiautomator XML: {exc}") from exc

    elements: list[Element] = []

    for node in root.iter():
        if node.tag == "hierarchy":
            continue
        visible = (
            node.attrib.get("visible-to-user", "true") == "true"
            and node.attrib.get("displayed", "true") == "true"
        )
        enabled = node.attrib.get("enabled", "false") == "true"
        bounds = _parse_android_bounds(node.attrib.get("bounds", ""))
        text_value = _string_or_none(node.attrib.get("text"))
        content_desc = _string_or_none(node.attrib.get("content-desc"))
        resource_id = _string_or_none(node.attrib.get("resource-id"))
        text = text_value or content_desc or resource_id
        class_name = (
            node.attrib.get("class") or node.tag or "View"
        ).rsplit(".", 1)[-1]
        actionable = any(
            node.attrib.get(attribute, "false") == "true"
            for attribute in ("clickable", "focusable", "scrollable", "checkable")
        )

        if (
            visible
            and enabled
            and bounds
            and text
            and _intersects_viewport(bounds, viewport)
            and (actionable or text_value or content_desc)
        ):
            elements.append(
                _new_element(
                    role=class_name,
                    text=text,
                    bounds=bounds,
                    value=text_value,
                    label=content_desc,
                    resource_id=resource_id,
                    actionable=actionable,
                )
            )

    return elements


def _new_element(
    *,
    role: str,
    text: str,
    bounds: tuple[int, int, int, int],
    value: str | None = None,
    name: str | None = None,
    label: str | None = None,
    resource_id: str | None = None,
    actionable: bool = False,
) -> Element:
    x, y, width, height = bounds
    return Element(
        index=0,
        role=role,
        text=text,
        center=(int(x + width / 2), int(y + height / 2)),
        bounds=bounds,
        value=value,
        name=name,
        label=label,
        resource_id=resource_id,
        actionable=actionable,
    )


def _parse_wda_frame(frame: str) -> tuple[int, int, int, int] | None:
    match = FRAME_PATTERN.fullmatch(frame.strip())
    if not match:
        return None
    x, y, width, height = (float(part) for part in match.groups())
    if width <= 1 or height <= 1:
        return None
    return int(x), int(y), int(width), int(height)


def _parse_android_bounds(bounds: str) -> tuple[int, int, int, int] | None:
    match = re.fullmatch(r"\[(-?\d+),(-?\d+)\]\[(-?\d+),(-?\d+)\]", bounds)
    if not match:
        return None
    left, top, right, bottom = (int(part) for part in match.groups())
    width = right - left
    height = bottom - top
    if width <= 1 or height <= 1:
        return None
    return left, top, width, height


def _intersects_viewport(
    bounds: tuple[int, int, int, int], viewport: tuple[int, int] | None
) -> bool:
    x, y, width, height = bounds
    if viewport is None:
        return True
    viewport_width, viewport_height = viewport
    return x < viewport_width and y < viewport_height and x + width > 0 and y + height > 0


def _string_or_none(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None
