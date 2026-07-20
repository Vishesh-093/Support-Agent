from __future__ import annotations

import argparse
import json
import os
import urllib.request

from .endpoint import ControlClient, EndpointSettings, execute_task, run_poll_loop


def register_device(server_url: str, device_id: str, display_name: str, bootstrap_token: str,
                    config_path: str | None, allow_http: bool) -> None:
    payload = json.dumps({"device_id": device_id, "display_name": display_name}).encode()
    request = urllib.request.Request(
        f"{server_url.rstrip('/')}/v1/devices/register", data=payload, method="POST",
        headers={"Content-Type": "application/json", "X-Bootstrap-Token": bootstrap_token},
    )
    with urllib.request.urlopen(request, timeout=15) as response:
        result = json.loads(response.read())
    settings = EndpointSettings(server_url=server_url, device_id=result["device_id"],
                                device_secret=result["device_secret"], allow_http=allow_http)
    saved = settings.save(config_path)
    print(f"Device registered. Secure configuration saved to {saved}")
    print(result["warning"])


def main() -> int:
    parser = argparse.ArgumentParser(description="Run or register a restricted Support-Agent endpoint.")
    parser.add_argument("--config", help="Endpoint configuration path")
    subparsers = parser.add_subparsers(dest="command", required=True)

    register = subparsers.add_parser("register")
    register.add_argument("--server-url", required=True)
    register.add_argument("--device-id", required=True)
    register.add_argument("--display-name", required=True)
    register.add_argument("--bootstrap-token", default=os.getenv("SUPPORT_BOOTSTRAP_TOKEN"))
    register.add_argument("--allow-http", action="store_true", help="Local development only")

    subparsers.add_parser("status")
    once = subparsers.add_parser("once")
    once.add_argument("--interactive", action="store_true")
    poll = subparsers.add_parser("poll")
    poll.add_argument("--interactive", action="store_true")

    args = parser.parse_args()
    if args.command == "register":
        if not args.bootstrap_token:
            parser.error("--bootstrap-token or SUPPORT_BOOTSTRAP_TOKEN is required")
        register_device(args.server_url, args.device_id, args.display_name, args.bootstrap_token, args.config, args.allow_http)
        return 0

    settings = EndpointSettings.load(args.config)
    if args.command == "status":
        print(settings.model_dump_json(indent=2, exclude={"device_secret"}))
        return 0
    if args.command == "once":
        client = ControlClient(settings)
        task = client.poll_task()
        if task is None:
            print("No queued task.")
            return 0
        result = execute_task(task, settings, interactive=args.interactive)
        client.submit_result(task.task_id, result)
        print(result.model_dump_json(indent=2))
        return 0
    run_poll_loop(settings, interactive=args.interactive)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
