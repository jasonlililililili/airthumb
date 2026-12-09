from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from .config import (
    ConfigNotFoundError,
    create_user_config,
    load_config,
    resolve_config_path,
)
from .completion import (
    completion_candidates,
    install_powershell_completion,
    powershell_completion_script,
    uninstall_powershell_completion,
)


def _add_refresh_options(parser: argparse.ArgumentParser) -> None:
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--refresh",
        dest="refresh",
        action="store_true",
        help="refresh the element map after the action or recipe",
    )
    group.add_argument(
        "--no-refresh",
        dest="refresh",
        action="store_false",
        help="keep the element map cached after the action or recipe",
    )
    parser.set_defaults(refresh=None)


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(prog="airthumb")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--config",
        help=(
            "config path; otherwise AIRTHUMB_CONFIG, current directory, "
            "then the per-user AirThumb config"
        ),
    )
    common.add_argument("--device")
    common.add_argument("--url", default=os.environ.get("AIRTHUMB_URL"))
    common.add_argument("--token", default=os.environ.get("AIRTHUMB_TOKEN"))
    common.add_argument("--json", action="store_true", dest="json_output")
    common.add_argument(
        "--no-auto-start",
        action="store_true",
        help="do not start the local daemon after a connection refusal",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser(
        "serve", help="run the AirThumb daemon", parents=[common]
    )

    for command in (
        "devices",
        "status",
        "observe",
        "recipes",
        "shutdown",
        "start",
        "init-config",
        "openapi",
    ):
        subparsers.add_parser(command, parents=[common])

    completion_parser = subparsers.add_parser(
        "completion",
        parents=[common],
    )
    completion_parser.add_argument(
        "shell",
        choices=["powershell"],
        nargs="?",
        default="powershell",
    )
    completion_parser.add_argument(
        "--install",
        action="store_true",
        help="install completion into a PowerShell profile",
    )
    completion_parser.add_argument(
        "--uninstall",
        action="store_true",
        help="remove completion from a PowerShell profile",
    )
    completion_parser.add_argument(
        "--profile",
        default=os.environ.get("AIRTHUMB_POWERSHELL_PROFILE"),
        help="PowerShell profile path; in PowerShell pass \"$PROFILE\"",
    )

    completion_data_parser = subparsers.add_parser("_completion-data")
    completion_data_parser.add_argument("--line", required=True)
    completion_data_parser.add_argument("--word", default="")
    completion_data_parser.add_argument("--lines", action="store_true")

    api_help_parser = subparsers.add_parser("api-help", parents=[common])
    api_help_parser.add_argument("topic", nargs="?")

    schema_parser = subparsers.add_parser("schema", parents=[common])
    schema_parser.add_argument("name")

    init_parser = subparsers.choices["init-config"]
    init_parser.add_argument(
        "--source",
        help="source JSON config; defaults to ./airthumb.json",
    )
    init_parser.add_argument(
        "--force",
        action="store_true",
        help="replace an existing per-user config",
    )

    for command in ("tap", "replace", "type"):
        command_parser = subparsers.add_parser(command, parents=[common])
        command_parser.add_argument("element", type=int)
        _add_refresh_options(command_parser)
        if command in {"replace", "type"}:
            command_parser.add_argument("text")

    tap_point_parser = subparsers.add_parser("tap-point", parents=[common])
    tap_point_parser.add_argument("x", type=int)
    tap_point_parser.add_argument("y", type=int)
    _add_refresh_options(tap_point_parser)

    tap_cell_parser = subparsers.add_parser("tap-cell", parents=[common])
    tap_cell_parser.add_argument("cell", type=int)
    _add_refresh_options(tap_cell_parser)

    for command in ("visual-state", "visual-undo", "visual-reset"):
        visual_parser = subparsers.add_parser(command, parents=[common])
        if command == "visual-reset":
            visual_parser.add_argument("--grid", type=int, default=3)

    visual_zoom_parser = subparsers.add_parser(
        "visual-zoom", parents=[common]
    )
    visual_zoom_parser.add_argument("cell", type=int)

    screenshot_parser = subparsers.add_parser("screenshot", parents=[common])
    screenshot_parser.add_argument("--out", required=True)
    screenshot_parser.add_argument("--grid", type=int)
    screenshot_parser.add_argument("--region")
    screenshot_parser.add_argument("--max-edge", type=int, default=960)

    visual_image_parser = subparsers.add_parser(
        "visual-screenshot", parents=[common]
    )
    visual_image_parser.add_argument("--out", required=True)
    visual_image_parser.add_argument("--max-edge", type=int, default=960)

    for command in ("home", "back"):
        command_parser = subparsers.add_parser(command, parents=[common])
        _add_refresh_options(command_parser)

    swipe_parser = subparsers.add_parser("swipe", parents=[common])
    swipe_parser.add_argument("direction", choices=["up", "down", "left", "right"])
    _add_refresh_options(swipe_parser)

    wait_parser = subparsers.add_parser("wait", parents=[common])
    wait_parser.add_argument("text")
    wait_parser.add_argument("--timeout-ms", type=int, default=10000)

    launch_parser = subparsers.add_parser("launch", parents=[common])
    launch_parser.add_argument("app")
    _add_refresh_options(launch_parser)

    recipe_parser = subparsers.add_parser("recipe", parents=[common])
    recipe_parser.add_argument("name")
    recipe_parser.add_argument("--approve-payment", action="store_true")
    _add_refresh_options(recipe_parser)

    setup_ua2_parser = subparsers.add_parser(
        "setup-ua2",
        help="explicitly install and start UIAutomator2 server on an Android device",
        parents=[common],
    )
    setup_ua2_parser.add_argument(
        "--version",
        help="UIAutomator2 release tag (e.g. v10.6.6); defaults to latest",
    )
    setup_ua2_parser.add_argument(
        "--server-apk",
        help="local path to appium-uiautomator2-server APK",
    )
    setup_ua2_parser.add_argument(
        "--test-apk",
        help="local path to appium-uiautomator2-server androidTest APK",
    )
    setup_ua2_parser.add_argument(
        "--start-only",
        action="store_true",
        help="skip APK installation and only start an already-installed UA2 server",
    )
    setup_ua2_parser.add_argument(
        "--timeout-sec",
        type=float,
        default=20.0,
        help="seconds to wait for UIAutomator2 handshake readiness",
    )
    arguments = parser.parse_args()

    if arguments.command == "_completion-data":
        candidates = completion_candidates(arguments.line, arguments.word)
        if arguments.lines:
            for candidate in candidates:
                print(json.dumps(candidate, ensure_ascii=False))
        else:
            print(json.dumps(candidates, ensure_ascii=False))
        return

    if arguments.command == "completion":
        if arguments.install and arguments.uninstall:
            print(
                "airthumb: --install and --uninstall are mutually exclusive",
                file=sys.stderr,
            )
            raise SystemExit(1)
        if arguments.install:
            if not arguments.profile:
                print(
                    'airthumb: --profile is required; in PowerShell use '
                    '"--profile $PROFILE"',
                    file=sys.stderr,
                )
                raise SystemExit(1)
            print(
                json.dumps(
                    install_powershell_completion(arguments.profile),
                    ensure_ascii=False,
                )
            )
        elif arguments.uninstall:
            if not arguments.profile:
                print(
                    'airthumb: --profile is required; in PowerShell use '
                    '"--profile $PROFILE"',
                    file=sys.stderr,
                )
                raise SystemExit(1)
            print(
                json.dumps(
                    uninstall_powershell_completion(arguments.profile),
                    ensure_ascii=False,
                )
            )
        else:
            print(powershell_completion_script(), end="")
        return

    if arguments.command == "init-config":
        try:
            target = create_user_config(arguments.source, force=arguments.force)
            print(
                json.dumps(
                    {
                        "state": "created",
                        "path": str(target),
                    },
                    ensure_ascii=False,
                )
            )
        except (ConfigNotFoundError, FileExistsError) as exc:
            print(f"airthumb: {exc}", file=sys.stderr)
            raise SystemExit(1) from exc
        return

    if arguments.url and arguments.command not in {"serve", "start"}:
        config = {
            "daemon": {},
        }
        config_path = None
    else:
        try:
            config_path_object = resolve_config_path(arguments.config)
            config_path = str(config_path_object)
            config = load_config(config_path_object)
        except (ConfigNotFoundError, ValueError, OSError) as exc:
            print(f"airthumb: {exc}", file=sys.stderr)
            raise SystemExit(1) from exc
    if arguments.command == "serve":
        from .controller import Controller
        from .server import serve

        daemon = config.get("daemon", {})
        host = str(daemon.get("host", "127.0.0.1"))
        port = int(daemon.get("port", 18100))
        token = arguments.token or daemon.get("token")
        controller = Controller(config)
        print(f"AirThumb listening on http://{host}:{port}", flush=True)
        serve(controller, host, port, token=token)
        return

    from .daemon import daemon_url

    base_url = arguments.url or daemon_url(config)
    token = arguments.token or config.get("daemon", {}).get("token")
    if arguments.command == "start":
        from .daemon import DaemonStartError, start_daemon

        try:
            if config_path is None:
                raise DaemonStartError("Starting the daemon requires a config file")
            payload = start_daemon(
                config_path,
                config,
                token=token,
            )
            print(json.dumps(payload, ensure_ascii=False))
        except DaemonStartError as exc:
            print(f"airthumb: {exc}", file=sys.stderr)
            raise SystemExit(1) from exc
        return

    try:
        payload = _run_command(base_url, token, arguments)
    except urllib.error.URLError as exc:
        from .daemon import is_connection_refused

        auto_start_allowed = (
            not arguments.no_auto_start
            and arguments.command != "shutdown"
            and arguments.url is None
            and config.get("daemon", {}).get("autoStart", True)
            and is_connection_refused(exc)
        )
        if not auto_start_allowed:
            print(f"airthumb: {exc}", file=sys.stderr)
            raise SystemExit(1) from exc
        try:
            from .daemon import DaemonStartError, start_daemon

            started = start_daemon(config_path, config, token=token)
            payload = _run_command(base_url, token, arguments)
            if isinstance(payload, dict):
                payload["_daemon"] = started
        except (DaemonStartError, urllib.error.URLError, ValueError) as retry_error:
            print(f"airthumb: {retry_error}", file=sys.stderr)
            raise SystemExit(1) from retry_error
    except (urllib.error.HTTPError, ValueError) as exc:
        print(f"airthumb: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
    except TimeoutError as exc:
        print(
            f"airthumb: daemon request timed out; "
            f"check 'python -m airthumb status --no-auto-start': {exc}",
            file=sys.stderr,
        )
        raise SystemExit(1) from exc

    try:
        if arguments.json_output:
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        elif arguments.command == "api-help":
            _print_help(payload)
        elif arguments.command == "observe":
            _print_observation(payload)
        else:
            print(json.dumps(payload, ensure_ascii=False))
    except ValueError as exc:
        print(f"airthumb: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc


def _run_command(
    base_url: str,
    token: str | None,
    arguments: argparse.Namespace,
) -> dict:
    if arguments.command == "devices":
        return _request(base_url, token, "GET", "/v1/devices")
    if arguments.command == "status":
        return _request(base_url, token, "GET", "/v1/status")
    if arguments.command == "openapi":
        return _request(base_url, token, "GET", "/openapi.json")
    if arguments.command == "api-help":
        suffix = f"/{arguments.topic}" if arguments.topic else ""
        return _request(base_url, token, "GET", f"/v1/help{suffix}")
    if arguments.command == "schema":
        return _request(
            base_url,
            token,
            "GET",
            f"/v1/schema/{arguments.name}",
        )
    if arguments.command == "recipes":
        return _request(base_url, token, "GET", "/v1/recipes")
    if arguments.command == "shutdown":
        return _request(base_url, token, "POST", "/v1/shutdown", {})
    if arguments.command == "observe":
        query = f"?device={arguments.device}" if arguments.device else ""
        return _request(base_url, token, "GET", f"/v1/observe{query}")
    if arguments.command == "wait":
        return _request(
            base_url,
            token,
            "POST",
            "/v1/wait",
            {
                "device": arguments.device,
                "contains": arguments.text,
                "timeoutMs": arguments.timeout_ms,
            },
        )
    if arguments.command == "visual-state":
        query = f"?device={arguments.device}" if arguments.device else ""
        return _request(
            base_url,
            token,
            "GET",
            f"/v1/visual/state{query}",
        )
    if arguments.command in {"visual-reset", "visual-zoom", "visual-undo"}:
        operation = arguments.command.removeprefix("visual-")
        payload: dict[str, Any] = {
            "op": operation,
            "device": arguments.device,
        }
        if operation == "reset":
            payload["grid"] = arguments.grid
        elif operation == "zoom":
            payload["cell"] = arguments.cell
        return _request(base_url, token, "POST", "/v1/visual", payload)
    if arguments.command in {"screenshot", "visual-screenshot"}:
        query = [f"maxEdge={arguments.max_edge}"]
        if arguments.device:
            query.append(f"device={arguments.device}")
        path = "/v1/visual/screenshot"
        if arguments.command == "screenshot":
            path = "/v1/screenshot"
            if arguments.grid is not None:
                query.append(f"grid={arguments.grid}")
            if arguments.region:
                query.append(f"region={arguments.region}")
        suffix = f"?{'&'.join(query)}" if query else ""
        content, content_type = _download(
            base_url, token, f"{path}{suffix}"
        )
        output_path = Path(arguments.out).resolve()
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(content)
        return {
            "path": str(output_path),
            "bytes": len(content),
            "contentType": content_type,
        }
    if arguments.command == "setup-ua2":
        payload: dict[str, Any] = {
            "device": arguments.device,
            "authorize": True,
            "startOnly": arguments.start_only,
            "timeoutSec": arguments.timeout_sec,
        }
        if arguments.version:
            payload["version"] = arguments.version
        if arguments.server_apk:
            payload["serverApk"] = arguments.server_apk
        if arguments.test_apk:
            payload["testApk"] = arguments.test_apk
        return _request(
            base_url,
            token,
            "POST",
            "/v1/setup/ua2",
            payload,
            timeout=max(180.0, arguments.timeout_sec + 30.0),
        )
    if arguments.command == "recipe":
        payload = {
            "device": arguments.device,
            "approvePayment": arguments.approve_payment,
        }
        if arguments.refresh is not None:
            payload["refresh"] = arguments.refresh
        return _request(
            base_url,
            token,
            "POST",
            f"/v1/recipes/{arguments.name}",
            payload,
        )

    action: dict[str, Any]
    refresh = arguments.refresh
    if arguments.command in {"tap", "replace", "type"}:
        action = {"op": arguments.command, "id": arguments.element}
        if arguments.command in {"replace", "type"}:
            action["text"] = arguments.text
    elif arguments.command == "tap-point":
        action = {
            "op": "tap",
            "point": [arguments.x, arguments.y],
        }
        if refresh is None:
            refresh = False
    elif arguments.command == "tap-cell":
        action = {"op": "tap", "visualCell": arguments.cell}
        if refresh is None:
            refresh = False
    elif arguments.command in {"home", "back"}:
        action = {"op": arguments.command}
    elif arguments.command == "swipe":
        action = {"op": "swipe", "direction": arguments.direction}
    elif arguments.command == "launch":
        action = {"op": "launch", "app": arguments.app}
    else:
        raise ValueError(f"Unsupported command: {arguments.command}")
    if refresh is None:
        refresh = True

    return _request(
        base_url,
        token,
        "POST",
        "/v1/actions",
        {
            "device": arguments.device,
            "actions": [action],
            "refresh": refresh,
        },
    )


def _request(
    base_url: str,
    token: str | None,
    method: str,
    path: str,
    payload: dict | None = None,
    timeout: float = 30,
) -> dict:
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = urllib.request.Request(
        f"{base_url.rstrip('/')}{path}",
        data=data,
        headers=headers,
        method=method,
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise ValueError(body or str(exc)) from exc


def _download(
    base_url: str,
    token: str | None,
    path: str,
) -> tuple[bytes, str]:
    headers = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(
        f"{base_url.rstrip('/')}{path}",
        headers=headers,
        method="GET",
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return (
            response.read(),
            response.headers.get_content_type(),
        )


def _print_observation(observation: dict) -> None:
    print(
        f"device={observation['device']} "
        f"app={observation.get('app') or '-'} "
        f"generation={observation['generation']} "
        f"screen={observation['screenKey']}"
    )
    for element in observation["elements"]:
        value = f' value="{element["value"]}"' if element.get("value") else ""
        print(
            f'[{element["index"]}] {element["role"]} '
            f'"{element["text"]}"{value}'
        )


def _print_help(help_result: dict) -> None:
    kind = help_result.get("kind")
    if kind == "operation":
        print(f'{help_result["method"]} {help_result["path"]}')
        print(help_result["summary"])
        print(f'safety: {help_result["safety"]}')
        request_type = help_result.get("requestSchema")
        print(f'request type: {request_type or "none"}')
        print(f'response type: {help_result["responseSchema"]}')
        print("example:")
        print(json.dumps(help_result["example"], ensure_ascii=False, indent=2))
        return
    if kind == "type":
        print(f'type: {help_result["name"]}')
        if "example" in help_result:
            print("example:")
            print(json.dumps(help_result["example"], ensure_ascii=False, indent=2))
        print("json schema:")
        print(json.dumps(help_result["schema"], ensure_ascii=False, indent=2))
        return

    print(
        f'{help_result["name"]} '
        f'({help_result["operationCount"]} operations, '
        f'{help_result["schemaCount"]} types)'
    )
    print(f'OpenAPI: {help_result["openapiUrl"]}')
    print("Operations:")
    for operation in help_result["operations"]:
        print(
            f'- {operation["id"]}: {operation["method"]} {operation["path"]} '
            f'-> {operation["responseType"]}'
        )
    print("Types:")
    print(", ".join(help_result["types"]))

if __name__ == "__main__":
    main()
