from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .api_spec import OPERATIONS, SCHEMAS
from .config import load_config, resolve_config_path
from .recipes import list_recipes


COMMAND_HELP: dict[str, str] = {
    "serve": "Run AirThumb in the foreground.",
    "start": "Start a detached local daemon.",
    "status": "Show daemon and device health.",
    "devices": "List configured devices.",
    "observe": "Return the pruned, numbered UI tree.",
    "tap": "Tap an observed element index.",
    "tap-point": "Tap an absolute viewport coordinate.",
    "tap-cell": "Tap the current visual-grid cell.",
    "type": "Append text to an observed text field.",
    "replace": "Replace text in an observed text field.",
    "home": "Press Home.",
    "back": "Press Back or perform a back gesture.",
    "swipe": "Swipe up, down, left, or right.",
    "wait": "Wait for text, role, or value to appear.",
    "launch": "Launch an iOS bundle ID or Android package.",
    "screenshot": "Download the full, cropped, or gridded screenshot.",
    "visual-state": "Show recursive visual-grid state.",
    "visual-reset": "Reset recursive visual grounding to the full screen.",
    "visual-zoom": "Zoom visual grounding into a numbered cell.",
    "visual-undo": "Undo one visual-grid zoom.",
    "visual-screenshot": "Download the current visual-grid screenshot.",
    "recipes": "List installed recipes.",
    "recipe": "Run a named recipe.",
    "setup-ua2": "Explicitly install and start UIAutomator2 server on Android.",
    "api-help": "Query API operation or type help.",
    "schema": "Query one typed JSON schema.",
    "openapi": "Print the OpenAPI 3.1 document.",
    "completion": "Print or install PowerShell completion.",
    "init-config": "Copy config and recipes to the user config directory.",
    "shutdown": "Stop the daemon.",
}

COMMON_OPTIONS = [
    ("--config", "Use an explicit AirThumb config file."),
    ("--device", "Select a configured device."),
    ("--url", "Connect to an explicit daemon URL."),
    ("--token", "Use a daemon bearer token."),
    ("--json", "Emit machine-readable JSON."),
    ("--no-auto-start", "Do not auto-start a missing local daemon."),
]

COMMAND_OPTIONS: dict[str, list[tuple[str, str]]] = {
    "completion": [
        ("--install", "Install the generated script into PowerShell profile."),
        ("--uninstall", "Remove AirThumb from the PowerShell profile."),
        ("--profile", "PowerShell profile file to update."),
    ],
    "init-config": [
        ("--source", "Source config JSON."),
        ("--force", "Replace existing user config and recipes."),
    ],
    "recipe": [
        ("--approve-payment", "Explicitly approve a guarded payment recipe."),
        ("--refresh", "Refresh the element map after the recipe."),
        ("--no-refresh", "Keep the element map cached after the recipe."),
    ],
    "setup-ua2": [
        ("--version", "UIAutomator2 release tag (defaults to latest)."),
        ("--server-apk", "Local path to UIAutomator2 server APK."),
        ("--test-apk", "Local path to UIAutomator2 androidTest APK."),
        ("--start-only", "Start an already-installed UA2 server without reinstalling."),
        ("--timeout-sec", "Seconds to wait for UA2 readiness."),
    ],
    "wait": [("--timeout-ms", "Wait timeout in milliseconds.")],
    "visual-reset": [("--grid", "Grid size from 2 to 5.")],
    "screenshot": [
        ("--out", "Local screenshot output file."),
        ("--grid", "Overlay a 2-5 cell numbered grid."),
        ("--region", "Normalized x,y,width,height crop."),
        ("--max-edge", "Maximum output image edge."),
    ],
    "visual-screenshot": [
        ("--out", "Local screenshot output file."),
        ("--max-edge", "Maximum output image edge."),
    ],
    **{
        command: [
            ("--refresh", "Refresh the element map after the action."),
            ("--no-refresh", "Keep the element map cached after the action."),
        ]
        for command in (
            "tap",
            "tap-point",
            "tap-cell",
            "type",
            "replace",
            "home",
            "back",
            "swipe",
            "launch",
        )
    },
}

VALUE_OPTIONS = {
    "--device": "devices",
    "--grid": "grid",
    "--shell": "shells",
}

POWERSHELL_MARKER_START = "# >>> AirThumb completion >>>"
POWERSHELL_MARKER_END = "# <<< AirThumb completion <<<"


def completion_candidates(
    line: str,
    word_to_complete: str = "",
) -> list[dict[str, str]]:
    words = _tokens(line)
    arguments = _arguments_after_program(words)
    command = next(
        (word for word in arguments if word in COMMAND_HELP),
        None,
    )

    if not command:
        return _matching(
            [
                _candidate(name, help_text)
                for name, help_text in COMMAND_HELP.items()
            ],
            word_to_complete or (arguments[-1] if arguments else ""),
        )

    previous = arguments[-1] if arguments and arguments[-1] != word_to_complete else (
        arguments[-2] if len(arguments) >= 2 else ""
    )
    if previous in VALUE_OPTIONS:
        return _value_candidates(
            VALUE_OPTIONS[previous],
            word_to_complete,
        )

    positionals = [
        word
        for index, word in enumerate(arguments)
        if index == 0 or (
            not word.startswith("-")
            and (index == 0 or not arguments[index - 1].startswith("-"))
        )
    ]
    positional_values = _positional_candidates(command)
    if word_to_complete and not word_to_complete.startswith("-"):
        positional = _matching(positional_values, word_to_complete)
        if positional:
            return positional

    if word_to_complete.startswith("-") or not positionals:
        options = COMMON_OPTIONS + COMMAND_OPTIONS.get(command, [])
        return _matching(
            [_candidate(name, help_text) for name, help_text in options],
            word_to_complete,
        )

    options = COMMON_OPTIONS + COMMAND_OPTIONS.get(command, [])
    if not word_to_complete:
        return (
            positional_values
            + [_candidate(name, help_text) for name, help_text in options]
        )
    return _matching(
        [_candidate(name, help_text) for name, help_text in options],
        word_to_complete,
    )


def powershell_completion_script() -> str:
    return f"""# AirThumb PowerShell tab completion.
Register-ArgumentCompleter -Native -CommandName airthumb, airthumb.exe -ScriptBlock {{
    param($wordToComplete, $commandAst, $cursorPosition)
    $commandName = $commandAst.GetCommandName()
    $line = $commandAst.ToString()
    if ($cursorPosition -lt $line.Length) {{
        $line = $line.Substring(0, $cursorPosition)
    }}
    try {{
        $lines = @(& $commandName _completion-data --line $line --word=$wordToComplete --lines 2>$null)
        foreach ($lineResult in $lines) {{
            $item = $lineResult | ConvertFrom-Json
            [System.Management.Automation.CompletionResult]::new(
                $item.value,
                $item.value,
                [System.Management.Automation.CompletionResultType]::ParameterValue,
                $item.tooltip
            )
        }}
    }} catch {{}}
}}

Register-ArgumentCompleter -Native -CommandName python, python.exe, python3, py -ScriptBlock {{
    param($wordToComplete, $commandAst, $cursorPosition)
    $commandName = $commandAst.GetCommandName()
    $line = $commandAst.ToString()
    if ($cursorPosition -lt $line.Length) {{
        $line = $line.Substring(0, $cursorPosition)
    }}
    if ($line -notmatch '(?i)(^|\\s)-m\\s+airthumb(\\s|$)') {{
        return
    }}
    try {{
        $lines = @(& $commandName -m airthumb _completion-data --line $line --word=$wordToComplete --lines 2>$null)
        foreach ($lineResult in $lines) {{
            $item = $lineResult | ConvertFrom-Json
            [System.Management.Automation.CompletionResult]::new(
                $item.value,
                $item.value,
                [System.Management.Automation.CompletionResultType]::ParameterValue,
                $item.tooltip
            )
        }}
    }} catch {{}}
}}
"""


def install_powershell_completion(
    profile: str | Path,
    _script_path: str | Path | None = None,
) -> dict[str, str]:
    profile_path = Path(profile).expanduser().resolve()
    profile_path.parent.mkdir(parents=True, exist_ok=True)
    existing, profile_encoding = _read_profile(profile_path)
    block = (
        f"{POWERSHELL_MARKER_START}\n"
        f"{powershell_completion_script().rstrip()}\n"
        f"{POWERSHELL_MARKER_END}\n"
    )
    start = existing.find(POWERSHELL_MARKER_START)
    if start != -1:
        end = existing.find(POWERSHELL_MARKER_END, start)
        if end != -1:
            end += len(POWERSHELL_MARKER_END)
            existing = existing[:start] + block.rstrip("\n") + existing[end:]
        else:
            existing += "\n" + block
    elif existing:
        existing = existing.rstrip() + "\n\n" + block
    else:
        existing = block
    _write_profile(profile_path, existing, profile_encoding)
    return {"profile": str(profile_path), "mode": "embedded"}


def uninstall_powershell_completion(profile: str | Path) -> dict[str, str]:
    profile_path = Path(profile).expanduser().resolve()
    if not profile_path.exists():
        return {"profile": str(profile_path), "state": "not-installed"}
    existing, profile_encoding = _read_profile(profile_path)
    pattern = re.compile(
        rf"{re.escape(POWERSHELL_MARKER_START)}.*?"
        rf"{re.escape(POWERSHELL_MARKER_END)}\n?",
        re.DOTALL,
    )
    updated, count = pattern.subn("", existing)
    if count:
        _write_profile(
            profile_path,
            updated.rstrip() + "\n",
            profile_encoding,
        )
    return {
        "profile": str(profile_path),
        "state": "removed" if count else "not-installed",
    }


def _read_profile(profile_path: Path) -> tuple[str, str]:
    if not profile_path.exists():
        return "", "utf-8"
    raw = profile_path.read_bytes()
    if raw.startswith(b"\xff\xfe"):
        return raw[2:].decode("utf-16-le"), "utf-16-le"
    if raw.startswith(b"\xfe\xff"):
        return raw[2:].decode("utf-16-be"), "utf-16-be"
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw.decode("utf-8-sig"), "utf-8-sig"
    return raw.decode("utf-8"), "utf-8"


def _write_profile(
    profile_path: Path,
    content: str,
    encoding: str,
) -> None:
    if encoding == "utf-16-le":
        encoded = b"\xff\xfe" + content.encode("utf-16-le")
    elif encoding == "utf-16-be":
        encoded = b"\xfe\xff" + content.encode("utf-16-be")
    elif encoding == "utf-8-sig":
        encoded = b"\xef\xbb\xbf" + content.encode("utf-8")
    else:
        encoded = content.encode("utf-8")
    profile_path.write_bytes(encoded)


def _completion_context() -> dict[str, Any]:
    try:
        config_path = resolve_config_path()
        config = load_config(config_path)
    except (OSError, ValueError):
        return {"devices": [], "recipes": []}

    recipe_directory = Path(config.get("recipeDirectory", "recipes"))
    return {
        "devices": sorted(config["devices"]),
        "recipes": list_recipes(recipe_directory),
    }


def _positional_candidates(command: str) -> list[dict[str, str]]:
    if command == "completion":
        return [_candidate("powershell", "PowerShell native completion script.")]
    if command == "api-help":
        return [
            _candidate(operation["id"], operation["summary"])
            for operation in OPERATIONS
        ] + [
            _candidate(name, f"JSON schema {name}.")
            for name in sorted(SCHEMAS)
        ]
    if command == "schema":
        return [
            _candidate(name, f"JSON schema {name}.")
            for name in sorted(SCHEMAS)
        ]
    if command == "recipe":
        return [
            _candidate(name, "Local AirThumb recipe.")
            for name in _completion_context()["recipes"]
        ]
    if command == "swipe":
        return [_candidate(value, f"Swipe {value}.") for value in ("up", "down", "left", "right")]
    if command in {"tap-cell", "visual-zoom"}:
        return [_candidate(str(value), f"Visual cell {value}.") for value in range(1, 10)]
    if command == "visual-reset":
        return [_candidate(str(value), f"{value} by {value} visual grid.") for value in range(2, 6)]
    return []


def _value_candidates(kind: str, prefix: str) -> list[dict[str, str]]:
    if kind == "devices":
        values = _completion_context()["devices"]
        return _matching(
            [_candidate(value, f"Configured {value} device.") for value in values],
            prefix,
        )
    if kind == "grid":
        return _matching(
            [_candidate(str(value), f"{value} by {value} grid.") for value in range(2, 6)],
            prefix,
        )
    if kind == "shells":
        return _matching(
            [_candidate("powershell", "PowerShell native completion.")],
            prefix,
        )
    return []


def _tokens(line: str) -> list[str]:
    values = re.findall(
        r'"(?:[^"]|"")*"|\'[^\']*\'|\S+',
        line,
    )
    return [value.strip("\"'") for value in values]


def _arguments_after_program(words: list[str]) -> list[str]:
    lower = [word.casefold() for word in words]
    try:
        module_index = lower.index("-m")
        if module_index + 1 < len(words) and lower[module_index + 1] == "airthumb":
            return words[module_index + 2 :]
    except ValueError:
        pass
    for index, word in enumerate(words):
        name = Path(word).name.casefold()
        if name in {"airthumb", "airthumb.exe"}:
            return words[index + 1 :]
    return words[1:]


def _matching(
    candidates: list[dict[str, str]], prefix: str
) -> list[dict[str, str]]:
    normalized = prefix.casefold()
    return [
        candidate
        for candidate in candidates
        if candidate["value"].casefold().startswith(normalized)
    ]


def _candidate(value: str, tooltip: str) -> dict[str, str]:
    return {"value": value, "tooltip": tooltip}
