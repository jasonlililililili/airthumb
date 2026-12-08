from __future__ import annotations

from dataclasses import dataclass, field
from io import BytesIO
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from .errors import DeviceError


Region = tuple[float, float, float, float]


@dataclass
class VisualState:
    device: str
    grid: int = 3
    region: Region = (0.0, 0.0, 1.0, 1.0)
    depth: int = 0
    history: list[Region] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "device": self.device,
            "grid": self.grid,
            "region": list(self.region),
            "depth": self.depth,
            "historyDepth": len(self.history),
        }

    def reset(self, grid: int) -> None:
        self.grid = _grid_size(grid)
        self.region = (0.0, 0.0, 1.0, 1.0)
        self.depth = 0
        self.history.clear()

    def zoom(self, cell: int) -> Region:
        _cell_number(cell, self.grid)
        self.history.append(self.region)
        self.region = cell_region(self.region, self.grid, cell)
        self.depth += 1
        return self.region

    def undo(self) -> Region:
        if self.history:
            self.region = self.history.pop()
            self.depth = max(0, self.depth - 1)
        return self.region

    def cell_point(
        self,
        cell: int,
        viewport: tuple[int, int],
    ) -> tuple[int, int]:
        region = cell_region(self.region, self.grid, cell)
        x, y, width, height = region
        viewport_width, viewport_height = viewport
        return (
            round((x + width / 2) * viewport_width),
            round((y + height / 2) * viewport_height),
        )


def cell_region(region: Region, grid: int, cell: int) -> Region:
    _grid_size(grid)
    _cell_number(cell, grid)
    x, y, width, height = region
    cell_width = width / grid
    cell_height = height / grid
    zero_based = cell - 1
    column = zero_based % grid
    row = zero_based // grid
    return (
        x + column * cell_width,
        y + row * cell_height,
        cell_width,
        cell_height,
    )


def render_grid(
    source: bytes,
    region: Region = (0.0, 0.0, 1.0, 1.0),
    grid: int | None = 3,
    max_edge: int = 960,
    jpeg_quality: int = 78,
) -> bytes:
    x, y, width, height = _normalized_region(region)
    if grid is not None:
        grid = _grid_size(grid)
    if not isinstance(source, bytes) or not source:
        raise DeviceError("Cannot render an empty screenshot")

    try:
        with Image.open(BytesIO(source)) as opened:
            image = opened.convert("RGB")
    except OSError as exc:
        raise DeviceError(f"Unsupported screenshot image: {exc}") from exc

    image_width, image_height = image.size
    left = min(image_width - 1, round(x * image_width))
    top = min(image_height - 1, round(y * image_height))
    right = min(image_width, max(left + 1, round((x + width) * image_width)))
    bottom = min(image_height, max(top + 1, round((y + height) * image_height)))
    image = image.crop((left, top, right, bottom))

    scale = min(1.0, max_edge / max(image.width, image.height))
    if scale < 1:
        image = image.resize(
            (
                max(1, round(image.width * scale)),
                max(1, round(image.height * scale)),
            ),
            Image.Resampling.LANCZOS,
        )

    if grid is not None:
        draw = ImageDraw.Draw(image, "RGBA")
        line_width = max(2, round(max(image.size) / 350))
        font = ImageFont.load_default(size=max(13, round(max(image.size) / 45)))
        label_padding = max(3, round(max(image.size) / 200))
        cell_number = 1
        for row in range(grid):
            for column in range(grid):
                cell_left = round(column * image.width / grid)
                cell_top = round(row * image.height / grid)
                cell_right = round((column + 1) * image.width / grid)
                cell_bottom = round((row + 1) * image.height / grid)
                draw.rectangle(
                    (cell_left, cell_top, cell_right, cell_bottom),
                    outline=(255, 45, 45, 230),
                    width=line_width,
                )
                label = str(cell_number)
                text_box = draw.textbbox((0, 0), label, font=font)
                label_width = text_box[2] - text_box[0]
                label_height = text_box[3] - text_box[1]
                label_box = (
                    cell_left + line_width,
                    cell_top + line_width,
                    cell_left + line_width + label_width + label_padding * 2,
                    cell_top + line_width + label_height + label_padding * 2,
                )
                draw.rectangle(label_box, fill=(0, 0, 0, 200))
                draw.text(
                    (
                        label_box[0] + label_padding,
                        label_box[1] + label_padding - text_box[1],
                    ),
                    label,
                    fill=(255, 255, 255, 255),
                    font=font,
                )
                cell_number += 1

    output = BytesIO()
    image.save(output, format="JPEG", quality=jpeg_quality, optimize=True)
    return output.getvalue()


def parse_region(value: str | None) -> Region | None:
    if not value:
        return None
    parts = value.split(",")
    if len(parts) != 4:
        raise DeviceError("region must be x,y,width,height")
    try:
        return _normalized_region(tuple(float(part) for part in parts))
    except ValueError as exc:
        raise DeviceError("region values must be numbers") from exc


def _normalized_region(region: Region) -> Region:
    if len(region) != 4:
        raise DeviceError("region must contain four values")
    x, y, width, height = (float(value) for value in region)
    if min(x, y, width, height) < 0:
        raise DeviceError("region values cannot be negative")
    if max(x, y, width, height) > 1:
        raise DeviceError("region uses normalized values between 0 and 1")
    if width <= 0 or height <= 0 or x + width > 1.000001 or y + height > 1.000001:
        raise DeviceError("region must be non-empty and inside the screen")
    return x, y, width, height


def _grid_size(grid: int) -> int:
    if grid < 2 or grid > 5:
        raise DeviceError("grid must be between 2 and 5")
    return int(grid)


def _cell_number(cell: int, grid: int) -> int:
    if cell < 1 or cell > grid * grid:
        raise DeviceError(f"cell must be between 1 and {grid * grid}")
    return int(cell)
