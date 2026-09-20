from __future__ import annotations

import argparse
import json
import os
import urllib.parse
import urllib.request

from support_agent.server_health import HealthRegistry


def request_json(server_url: str, token: str, method: str, path: str, payload: dict | None = None):
    body = json.dumps(payload).encode() if payload is not None else None
    headers = {"Authorization": f"Bearer {token}"}
    if body is not None:
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(server_url.rstrip("/") + path, data=body, headers=headers, method=method)
    with urllib.request.urlopen(request, timeout=15) as response:
        data = response.read()
        return None if not data else json.loads(data)


def main() -> int:
    parser = argparse.ArgumentParser(description="Administer the Support-Agent control server.")
    parser.add_argument("--server-url", default=os.getenv("SUPPORT_SERVER_URL", "http://127.0.0.1:8765"))
    parser.add_argument("--token", default=os.getenv("SUPPORT_ADMIN_TOKEN"))
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("list-devices")
    tasks = sub.add_parser("list-tasks")
    tasks.add_argument("--device-id")
    create = sub.add_parser("create-task")
    create.add_argument("--device-id", required=True)
    create.add_argument("--action", required=True, choices=["network_snapshot", "ping_host", "dns_lookup", "flush_dns"])
    create.add_argument("--target")
    create.add_argument("--domain")
    create.add_argument("--internet-target")
    create.add_argument("--ttl", type=int, default=300)
    get_task = sub.add_parser("task")
    get_task.add_argument("task_id")

    tickets = sub.add_parser("list-tickets")
    tickets.add_argument("--device-id")
    tickets.add_argument("--status", choices=["open", "forwarded", "acknowledged", "resolved", "closed"])
    get_ticket = sub.add_parser("ticket")
    get_ticket.add_argument("ticket_id")
    ticket_status = sub.add_parser("ticket-status")
    ticket_status.add_argument("ticket_id")
    ticket_status.add_argument("status", choices=["open", "forwarded", "acknowledged", "resolved", "closed"])
    forward = sub.add_parser("forward-ticket")
    forward.add_argument("ticket_id")

    rotate = sub.add_parser("rotate-secret")
    rotate.add_argument("device_id")
    revoke = sub.add_parser("revoke")
    revoke.add_argument("device_id")
    activate = sub.add_parser("activate")
    activate.add_argument("device_id")
    health = sub.add_parser("check-server")
    health.add_argument("--registry", required=True)
    health.add_argument("server_id")

    args = parser.parse_args()
    if args.command == "check-server":
        print(HealthRegistry(args.registry).check(args.server_id).model_dump_json(indent=2))
        return 0
    if not args.token:
        parser.error("--token or SUPPORT_ADMIN_TOKEN is required")

    if args.command == "list-devices":
        result = request_json(args.server_url, args.token, "GET", "/v1/admin/devices")
    elif args.command == "list-tasks":
        query = "" if not args.device_id else "?" + urllib.parse.urlencode({"device_id": args.device_id})
        result = request_json(args.server_url, args.token, "GET", "/v1/admin/tasks" + query)
    elif args.command == "create-task":
        parameters = {}
        if args.target:
            parameters["target"] = args.target
        if args.domain:
            parameters["domain"] = args.domain
        if args.internet_target:
            parameters["internet_target"] = args.internet_target
        result = request_json(
            args.server_url,
            args.token,
            "POST",
            "/v1/admin/tasks",
            {
                "device_id": args.device_id,
                "action": args.action,
                "parameters": parameters,
                "ttl_seconds": args.ttl,
            },
        )
    elif args.command == "task":
        result = request_json(args.server_url, args.token, "GET", f"/v1/admin/tasks/{args.task_id}")
    elif args.command == "list-tickets":
        query_args = {}
        if args.device_id:
            query_args["device_id"] = args.device_id
        if args.status:
            query_args["status"] = args.status
        suffix = "?" + urllib.parse.urlencode(query_args) if query_args else ""
        result = request_json(args.server_url, args.token, "GET", "/v1/admin/tickets" + suffix)
    elif args.command == "ticket":
        result = request_json(args.server_url, args.token, "GET", f"/v1/admin/tickets/{args.ticket_id}")
    elif args.command == "ticket-status":
        result = request_json(
            args.server_url,
            args.token,
            "POST",
            f"/v1/admin/tickets/{args.ticket_id}/status/{args.status}",
        )
    elif args.command == "forward-ticket":
        result = request_json(args.server_url, args.token, "POST", f"/v1/admin/tickets/{args.ticket_id}/forward")
    elif args.command == "rotate-secret":
        result = request_json(args.server_url, args.token, "POST", f"/v1/admin/devices/{args.device_id}/rotate")
    elif args.command == "revoke":
        result = request_json(args.server_url, args.token, "POST", f"/v1/admin/devices/{args.device_id}/revoke")
    else:
        result = request_json(args.server_url, args.token, "POST", f"/v1/admin/devices/{args.device_id}/activate")
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
