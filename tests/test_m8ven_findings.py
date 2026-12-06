"""Regression tests for the M8ven Trust Index findings pass (v1.2.0).

Each test class maps to one M8ven finding:
- Handler isolation coverage
- Network endpoints called
- Privacy policy
- Authentication
- Domain consistency
- Tool description accuracy
"""
import json
import pathlib
import unittest

from entrofield import EntrofieldCoreEngine, MCPServer

ROOT = pathlib.Path(__file__).resolve().parent.parent


def fresh_mcp():
    engine = EntrofieldCoreEngine(seed=42)
    engine.build_320_node_assembly()
    return engine, MCPServer(engine)


def call(mcp, name, arguments, rpc_id=1):
    return mcp.handle_rpc({"jsonrpc": "2.0", "id": rpc_id, "method": "tools/call",
                           "params": {"name": name, "arguments": arguments}})


def join(mcp, pid, role):
    resp = call(mcp, "entrofield_join", {"player_id": pid, "role": role})
    return json.loads(resp["result"]["content"][0]["text"])


class TestHandlerIsolation(unittest.TestCase):
    def test_every_tool_maps_to_a_named_handler_method(self):
        _, mcp = fresh_mcp()
        tools = mcp.handle_rpc({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})
        names = [t["name"] for t in tools["result"]["tools"]]
        self.assertEqual(len(names), 8)
        for name in names:
            self.assertIn(name, MCPServer.TOOL_HANDLER_METHODS)
            handler = getattr(mcp, MCPServer.TOOL_HANDLER_METHODS[name])
            self.assertTrue(callable(handler), name)

    def test_each_handler_is_a_distinct_function_except_register_alias(self):
        funcs = {n: MCPServer.TOOL_HANDLER_METHODS[n] for n in MCPServer.TOOL_HANDLER_METHODS}
        self.assertEqual(len(set(funcs.values())), 8)


class TestNetworkEndpoints(unittest.TestCase):
    def test_core_makes_no_network_calls(self):
        src = (ROOT / "entrofield.py").read_text()
        for forbidden in ("import socket", "import urllib", "import http.client",
                          "import requests", "urlopen"):
            self.assertNotIn(forbidden, src)


class TestPrivacyAndIdentityFiles(unittest.TestCase):
    def test_privacy_policy_exists_and_states_no_collection(self):
        text = (ROOT / "PRIVACY.md").read_text()
        self.assertIn("collects no", text)
        self.assertIn("telemetry", text)

    def test_security_doc_states_auth_model(self):
        text = (ROOT / "SECURITY.md").read_text()
        self.assertIn("ENTROFIELD_AUTH_TOKEN", text)
        self.assertIn("session_token", text)

    def test_publisher_identity_manifests_exist(self):
        pyproject = (ROOT / "pyproject.toml").read_text()
        self.assertIn("github.com/averiicsystemshub/ENTROFIELD", pyproject)
        server = json.loads((ROOT / "server.json").read_text())
        self.assertEqual(server["name"], "io.github.averiicsystemshub/ENTROFIELD")
        self.assertIn("averiicsystemshub/ENTROFIELD", server["repository"]["url"])


class TestAuthentication(unittest.TestCase):
    def test_join_issues_session_token(self):
        _, mcp = fresh_mcp()
        result = join(mcp, "mgr", "SEARCH_MANAGER")
        self.assertTrue(result["session_token"])

    def test_lifecycle_without_token_is_rejected(self):
        _, mcp = fresh_mcp()
        resp = call(mcp, "entrofield_lifecycle", {"action": "start"})
        self.assertIn("error", resp)
        self.assertIn("Unauthorized", resp["error"]["message"])

    def test_lifecycle_with_non_manager_token_is_rejected(self):
        _, mcp = fresh_mcp()
        searcher = join(mcp, "s1", "SEARCHER")
        resp = call(mcp, "entrofield_lifecycle",
                    {"action": "start", "session_token": searcher["session_token"]})
        self.assertIn("error", resp)

    def test_lifecycle_with_manager_token_works(self):
        engine, mcp = fresh_mcp()
        mgr = join(mcp, "mgr", "SEARCH_MANAGER")
        resp = call(mcp, "entrofield_lifecycle",
                    {"action": "start", "session_token": mgr["session_token"]})
        result = json.loads(resp["result"]["content"][0]["text"])
        self.assertTrue(result["ok"])
        self.assertEqual(engine.phase, "RUNNING")

    def test_scenario_requires_manager_and_revokes_sessions(self):
        _, mcp = fresh_mcp()
        mgr = join(mcp, "mgr", "SEARCH_MANAGER")
        resp = call(mcp, "entrofield_scenario",
                    {"seed": 7, "session_token": mgr["session_token"]})
        self.assertIn("result", resp)
        # The reset revoked all sessions: the old token no longer works.
        resp2 = call(mcp, "entrofield_lifecycle",
                     {"action": "start", "session_token": mgr["session_token"]})
        self.assertIn("error", resp2)

    def test_execute_action_rejects_wrong_session_token(self):
        _, mcp = fresh_mcp()
        join(mcp, "s1", "SEARCHER")
        resp = call(mcp, "entrofield_execute_action",
                    {"player_id": "s1", "action": "TIME_MARK", "session_token": "wrong"})
        self.assertIn("error", resp)

    def test_operator_auth_token(self):
        import os
        os.environ["ENTROFIELD_AUTH_TOKEN"] = "test-operator-token"
        try:
            _, mcp = fresh_mcp()
            bad = call(mcp, "entrofield_lifecycle", {"action": "start", "auth_token": "nope"})
            self.assertIn("error", bad)
            good = call(mcp, "entrofield_lifecycle",
                        {"action": "start", "auth_token": "test-operator-token"})
            self.assertIn("result", good)
        finally:
            del os.environ["ENTROFIELD_AUTH_TOKEN"]


class TestToolDescriptionAccuracy(unittest.TestCase):
    def setUp(self):
        _, mcp = fresh_mcp()
        tools = mcp.handle_rpc({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})
        self.by_name = {t["name"]: t for t in tools["result"]["tools"]}

    def test_every_tool_has_title_and_annotations(self):
        for name, tool in self.by_name.items():
            self.assertIn("title", tool, name)
            self.assertIn("annotations", tool, name)

    def test_join_schema_requires_role(self):
        self.assertEqual(self.by_name["entrofield_join"]["inputSchema"]["required"], ["role"])
        self.assertEqual(self.by_name["entrofield_register"]["inputSchema"]["required"], ["role"])

    def test_node_checkin_schema_has_single_ttl_ticks_with_default(self):
        raw = json.dumps(self.by_name["entrofield_node_checkin"]["inputSchema"])
        self.assertEqual(raw.count('"ttl_ticks"'), 1)
        prop = self.by_name["entrofield_node_checkin"]["inputSchema"]["properties"]["ttl_ticks"]
        self.assertEqual(prop["default"], 30)

    def test_node_checkin_description_is_not_cordon(self):
        desc = self.by_name["entrofield_node_checkin"]["description"]
        self.assertIn("check-in", desc.lower())
        self.assertIn("not the CORDON", desc)

    def test_privileged_tools_require_session_token_in_schema(self):
        self.assertIn("session_token",
                      self.by_name["entrofield_lifecycle"]["inputSchema"]["required"])
        self.assertIn("session_token",
                      self.by_name["entrofield_scenario"]["inputSchema"]["required"])


if __name__ == "__main__":
    unittest.main()
