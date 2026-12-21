import json
import unittest
from unittest.mock import patch

from core.cli import handle_mcp_message


class McpCliTests(unittest.TestCase):
    def test_initialize_advertises_tool_support(self):
        response = handle_mcp_message({"jsonrpc": "2.0", "id": 1, "method": "initialize"})
        self.assertEqual(response["result"]["protocolVersion"], "2024-11-05")
        self.assertIn("tools", response["result"]["capabilities"])

    def test_tool_list_includes_status_command_and_stop(self):
        response = handle_mcp_message({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        tools = {tool["name"] for tool in response["result"]["tools"]}
        self.assertEqual(tools, {"vekto_status", "vekto_run_command", "vekto_stop"})

    def test_command_tool_forwards_the_user_goal_to_core(self):
        with patch("core.cli.call_core", return_value={"tier": "local_os"}) as call_core:
            response = handle_mcp_message({
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "vekto_run_command", "arguments": {"text": "open YouTube"}},
            })
        call_core.assert_called_once_with(
            "/command", "POST", {"text": "open YouTube", "device": "mcp"}
        )
        content = response["result"]["content"][0]["text"]
        self.assertEqual(json.loads(content), {"tier": "local_os"})

    def test_notifications_never_run_tools(self):
        with patch("core.cli.call_core") as call_core:
            self.assertIsNone(handle_mcp_message({
                "jsonrpc": "2.0",
                "method": "tools/call",
                "params": {"name": "vekto_stop", "arguments": {}},
            }))
        call_core.assert_not_called()

    def test_command_tool_rejects_empty_or_oversized_text(self):
        for text in ("", " " * 4, "x" * 1001):
            with self.subTest(length=len(text)), patch("core.cli.call_core") as call_core:
                response = handle_mcp_message({
                    "jsonrpc": "2.0",
                    "id": 4,
                    "method": "tools/call",
                    "params": {"name": "vekto_run_command", "arguments": {"text": text}},
                })
                self.assertTrue(response["result"]["isError"])
                call_core.assert_not_called()


if __name__ == "__main__":
    unittest.main()
