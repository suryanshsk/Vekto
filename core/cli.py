from __future__ import annotations

import argparse
import json
import sys
from typing import Any

import httpx

from core.config import load_config
from core.security import get_or_create_session_token

MCP_PROTOCOL_VERSION = "2024-11-05"
MCP_TOOLS = [
    {
        "name": "vekto_status",
        "description": "Read the local Vekto agent status and wake-listener state.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "vekto_run_command",
        "description": "Ask the local Vekto agent to perform a user-requested desktop or browser task.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "text": {
                    "type": "string",
                    "minLength": 1,
                    "maxLength": 1000,
                    "description": "The user's explicit command or task.",
                },
            },
            "required": ["text"],
            "additionalProperties": False,
        },
    },
    {
        "name": "vekto_stop",
        "description": "Stop Vekto's currently executing desktop or browser task.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
]


def _base_url() -> str:
    config = load_config()
    return f"http://{config.server_host}:{config.server_port}"


def call_core(path: str, method: str = "GET", payload: dict[str, Any] | None = None) -> dict[str, Any]:
    headers = {"X-Vekto-Token": get_or_create_session_token()}
    response = httpx.request(
        method,
        f"{_base_url()}{path}",
        headers=headers,
        json=payload,
        timeout=90.0,
    )
    response.raise_for_status()
    result = response.json()
    if not isinstance(result, dict):
        raise RuntimeError("Core Hub returned an unexpected response.")
    return result


def _mcp_result(value: Any, is_error: bool = False) -> dict[str, Any]:
    return {
        "content": [{"type": "text", "text": json.dumps(value, ensure_ascii=False)}],
        "isError": is_error,
    }


def _mcp_tool_call(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(arguments, dict):
        return _mcp_result({"error": "Tool arguments must be a JSON object."}, True)
    if name == "vekto_status":
        if arguments:
            return _mcp_result({"error": "vekto_status takes no arguments."}, True)
        return _mcp_result(call_core("/status"))
    if name == "vekto_stop":
        if arguments:
            return _mcp_result({"error": "vekto_stop takes no arguments."}, True)
        return _mcp_result(call_core("/stop", "POST"))
    if name == "vekto_run_command":
        text = arguments.get("text")
        if not isinstance(text, str) or not text.strip() or len(text) > 1000:
            return _mcp_result({"error": "text must contain 1 to 1000 characters."}, True)
        return _mcp_result(call_core("/command", "POST", {"text": text.strip(), "device": "mcp"}))
    return _mcp_result({"error": f"Unknown Vekto tool: {name}"}, True)


def handle_mcp_message(message: Any) -> dict[str, Any] | None:
    if not isinstance(message, dict):
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid Request"}}
    request_id = message.get("id")
    method = message.get("method")
    params = message.get("params") or {}
    if not isinstance(method, str) or not isinstance(params, dict):
        return {"jsonrpc": "2.0", "id": request_id, "error": {"code": -32600, "message": "Invalid Request"}}

    if method == "notifications/initialized" or method.startswith("notifications/"):
        return None
    if "id" not in message:
        return None
    if method == "initialize":
        result = {
            "protocolVersion": MCP_PROTOCOL_VERSION,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": "vekto", "version": "2.0.0"},
        }
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": MCP_TOOLS}
    elif method == "tools/call":
        name = params.get("name")
        arguments = params.get("arguments", {})
        if not isinstance(name, str):
            return {"jsonrpc": "2.0", "id": request_id, "error": {"code": -32602, "message": "Tool name is required."}}
        try:
            result = _mcp_tool_call(name, arguments)
        except (httpx.HTTPError, RuntimeError, ValueError) as exc:
            result = _mcp_result({"error": str(exc)}, True)
    else:
        return {
            "jsonrpc": "2.0",
            "id": request_id,
            "error": {"code": -32601, "message": f"Method not found: {method}"},
        }

    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def run_mcp_stdio() -> int:
    for line in sys.stdin:
        try:
            message = json.loads(line)
            response = handle_mcp_message(message)
        except json.JSONDecodeError:
            response = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
        except Exception as exc:
            response = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32603, "message": f"Vekto MCP error: {exc}"},
            }
        if response is not None:
            sys.stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
            sys.stdout.flush()
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="vekto", description="Control the local Vekto desktop agent.")
    parser.add_argument("--version", action="version", version="Vekto 2.0.0")
    subparsers = parser.add_subparsers(dest="action", required=True)
    subparsers.add_parser("status", help="Show local Core Hub and wake-listener status.")
    subparsers.add_parser("doctor", help="Check whether the local Core Hub is reachable.")
    subparsers.add_parser("stop", help="Stop the current agent action.")
    subparsers.add_parser("mcp", help="Run the MCP server over standard input/output.")
    command_parser = subparsers.add_parser("command", help="Send a user command to the local agent.")
    command_parser.add_argument("text", help="A desktop or browser task.")
    subparsers.add_parser("serve", help="Run the local Core Hub in this process.")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.action == "mcp":
        return run_mcp_stdio()
    if args.action == "serve":
        import uvicorn

        config = load_config()
        uvicorn.run("core.server:app", host=config.server_host, port=config.server_port)
        return 0

    try:
        if args.action == "status":
            result = call_core("/status")
        elif args.action == "doctor":
            health = httpx.get(f"{_base_url()}/health", timeout=3.0)
            health.raise_for_status()
            result = {"health": health.json(), "authenticated_status": call_core("/status")}
        elif args.action == "stop":
            result = call_core("/stop", "POST")
        else:
            result = call_core("/command", "POST", {"text": args.text, "device": "cli"})
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0
    except (httpx.HTTPError, RuntimeError, ValueError) as exc:
        print(f"Vekto: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
