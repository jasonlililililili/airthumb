from __future__ import annotations

import json
import os
import shutil
from importlib import resources
from pathlib import Path
from typing import Any


DEFAULT_CONFIG = "airthumb.json"
DEFAULT_CONFIG_SCHEMA = "airthumb.schema.json"


def config_schema_bytes() -> bytes:
    return (
        resources.files("airthumb")
        .joinpath(DEFAULT_CONFIG_SCHEMA)
        .read_bytes()
    )


def load_config_schema() -> dict[str, Any]:
    return json.loads(config_schema_bytes().decode("utf-8"))


class ConfigNotFoundError(FileNotFoundError):
    pass


def user_config_path() -> Path:
    if os.name == "nt":
        root = Path(
            os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming"
        )
        return root / "AirThumb" / DEFAULT_CONFIG
    root = Path(
        os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    )
    return root / "AirThumb" / DEFAULT_CONFIG


def resolve_config_path(explicit_path: str | Path | None = None) -> Path:
    environment_path = os.environ.get("AIRTHUMB_CONFIG")
    if explicit_path is not None:
        candidate = Path(explicit_path).expanduser().resolve()
        if not candidate.is_file():
            raise ConfigNotFoundError(
                f"AirThumb config does not exist: {candidate}"
            )
        return candidate

    if environment_path:
        candidate = Path(environment_path).expanduser().resolve()
        if not candidate.is_file():
            raise ConfigNotFoundError(
                f"AIRTHUMB_CONFIG does not exist: {candidate}"
            )
        return candidate

    candidates = [
        (Path.cwd() / DEFAULT_CONFIG).resolve(),
        user_config_path().resolve(),
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate

    searched = "\n".join(f"- {candidate}" for candidate in candidates)
    raise ConfigNotFoundError(
        "AirThumb config not found. Use --config, set AIRTHUMB_CONFIG, "
        f"or create one with 'airthumb init-config'.\nSearched:\n{searched}"
    )


def load_config(path: str | Path | None = None) -> dict[str, Any]:
    config_path = resolve_config_path(path)
    with config_path.open("r", encoding="utf-8") as config_file:
        config = json.load(config_file)

    if "devices" not in config or not config["devices"]:
        raise ValueError("Configuration must define at least one device")
    if "defaultDevice" not in config:
        raise ValueError("Configuration must define defaultDevice")
    if config["defaultDevice"] not in config["devices"]:
        raise ValueError("defaultDevice must match a configured device")
    recipe_directory = config.get("recipeDirectory")
    if isinstance(recipe_directory, str) and recipe_directory:
        path = Path(recipe_directory).expanduser()
        if not path.is_absolute():
            path = config_path.parent / path
        config["recipeDirectory"] = str(path.resolve())
    return config


def create_user_config(
    source: str | Path | None = None,
    force: bool = False,
) -> Path:
    source_path = (
        Path(source).expanduser().resolve()
        if source is not None
        else (Path.cwd() / DEFAULT_CONFIG).resolve()
    )
    if not source_path.is_file():
        raise ConfigNotFoundError(
            f"Source config does not exist: {source_path}. "
            "Run from the AirThumb directory or pass --source."
        )

    target = user_config_path()
    if target.exists() and not force:
        raise FileExistsError(
            f"User config already exists: {target}. Use --force to replace it."
        )

    target.parent.mkdir(parents=True, exist_ok=True)
    source_config = json.loads(source_path.read_text(encoding="utf-8"))
    recipe_directory = source_config.get("recipeDirectory")
    if isinstance(recipe_directory, str):
        source_recipe_directory = Path(recipe_directory)
        if not source_recipe_directory.is_absolute():
            source_recipe_directory = source_path.parent / source_recipe_directory
        if source_recipe_directory.is_dir():
            destination_recipe_directory = target.parent / Path(recipe_directory).name
            if destination_recipe_directory.exists():
                if not force:
                    raise FileExistsError(
                        f"User recipe directory already exists: "
                        f"{destination_recipe_directory}. Use --force to replace it."
                    )
                shutil.rmtree(destination_recipe_directory)
            shutil.copytree(source_recipe_directory, destination_recipe_directory)
            source_config["recipeDirectory"] = destination_recipe_directory.name

    schema_target = target.parent / DEFAULT_CONFIG_SCHEMA
    schema_target.write_bytes(config_schema_bytes())

    ordered_config: dict[str, Any] = {
        "$schema": f"./{DEFAULT_CONFIG_SCHEMA}",
    }
    for key, value in source_config.items():
        if key == "$schema":
            continue
        ordered_config[key] = value

    target.write_text(
        json.dumps(ordered_config, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return target
