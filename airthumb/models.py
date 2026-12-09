from __future__ import annotations

from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class Element:
    index: int
    role: str
    text: str
    center: tuple[int, int]
    bounds: tuple[int, int, int, int]
    value: str | None = None
    name: str | None = None
    label: str | None = None
    resource_id: str | None = None
    actionable: bool = False

    def to_dict(self) -> dict:
        data = asdict(self)
        data["center"] = list(self.center)
        data["bounds"] = list(self.bounds)
        return data


@dataclass
class Observation:
    device: str
    platform: str
    app: str
    generation: int
    viewport: tuple[int, int] | None
    screen_key: str
    elements: list[Element]
    backend: str | None = None

    def to_dict(self) -> dict:
        data = {
            "device": self.device,
            "platform": self.platform,
            "app": self.app,
            "generation": self.generation,
            "viewport": list(self.viewport) if self.viewport else None,
            "screenKey": self.screen_key,
            "elements": [element.to_dict() for element in self.elements],
        }
        if self.backend is not None:
            data["backend"] = self.backend
        return data
