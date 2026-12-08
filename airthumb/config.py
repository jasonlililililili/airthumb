from __future__ import annotations

import json
from pathlib import Path
from typing import Any


DEFAULT_CONFIG = "airthumb.json"


def load_config(path: str | Path = DEFAULT_CONFIG) -> dict[str, Any]:
    config_path = Path(path)
    with config_path.open("r", encoding="utf-8") as config_file:
        config = json.load(config_file)

    if "devices" not in config or not config["devices"]:
        raise ValueError("Configuration must define at least one device")
    if "defaultDevice" not in config:
        raise ValueError("Configuration must define defaultDevice")
    if config["defaultDevice"] not in config["devices"]:
        raise ValueError("defaultDevice must match a configured device")
    return config
