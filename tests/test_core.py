"""Tests for the Entrofield core engine, AIP gateway, and MCP server.

SAR role/action names are canonical; pre-SAR aliases are covered in
TestLegacyAliases. Standard library unittest only. No third-party
dependencies.
"""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from entrofield import (
    EntrofieldCoreEngine,
    AIPGateway,
    MCPServer,
    ZONE_PROFILES,
)


def fresh_engine():
    return EntrofieldCoreEngine(seed=42)


def fresh_aip():
    engine = fresh_engine()
    return engine, AIPGateway(engine)


def reset_rate_limit(engine, player_id):
    engine.players[player_id].last_action_ts = 0.0


class TestGraph(unittest.TestCase):
    def test_320_nodes_built(self):
        engine = fresh_engine()
        self.assertEqual(len(engine.nodes), 320)

    def test_zone_counts_match_profiles(self):
        engine = fresh_engine()
        for zone, profile in ZONE_PROFILES.items():
            count = sum(1 for n in engine.nodes.values() if n.zone == zone)
            self.assertEqual(count, profile["count"], f"zone {zone}")
        self.assertEqual(sum(p["count"] for p in ZONE_PROFILES.values()), 320)

    def test_edges_exist(self):
        engine = fresh_engine()
        total = sum(len(n.adjacency) for n in engine.nodes.values())
        self.assertGreater(total, 0)
        # Undirected: each edge counted twice.
        self.assertEqual(total % 2, 0)

    def test_entropy_in_range(self):
        engine = fresh_engine()
        entropy = engine.calculate_entropy()
        # Seeded in Z3 Residential Sector (60 nodes): H = log2(60) ~= 5.91 at t=0.
        self.assertGreater(entropy, 0.0)
        self.assertLessEqual(entropy, 8.32)  # log2(320)
        self.assertAlmostEqual(entropy, 5.9069, places=3)

    def test_phase_setup_then_running(self):
        engine = fresh_engine()
        self.assertEqual(engine.phase, "SETUP")
        engine.step()
        self.assertEqual(engine.phase, "RUNNING")


class TestAIP(unittest.TestCase):
    def test_join_relocate_sweep_cordon(self):
        engine, aip = fresh_aip()

        join = json.loads(aip.handle_packet(json.dumps(
            {"op": "JOIN", "player_id": "searcher_01", "role": "SEARCHER"})))
        self.assertEqual(join["op"], "WELCOME")
        self.assertEqual(join["node_count"], 320)
        spawn = join["player"]["node_id"]

        # SWEEP at spawn node.
        ack = json.loads(aip.handle_packet(json.dumps(
            {"op": "ACTION", "seq": 1, "player_id": "searcher_01",
             "action": "SWEEP", "payload": {"target_node_id": spawn}})))
        self.assertTrue(ack["accepted"], ack)
        self.assertEqual(ack["status"], "QUEUED")

        engine.step()
        reset_rate_limit(engine, "searcher_01")

        # RELOCATE to an adjacent node.
        neighbour = engine.nodes[spawn].adjacency[0]
        ack = json.loads(aip.handle_packet(json.dumps(
            {"op": "ACTION", "seq": 2, "player_id": "searcher_01",
             "action": "RELOCATE", "payload": {"target_node_id": neighbour}})))
        self.assertTrue(ack["accepted"], ack)
        engine.step()
        self.assertEqual(engine.players["searcher_01"].node_id, neighbour)

        reset_rate_limit(engine, "searcher_01")
        # CORDON the node the searcher now stands on.
        ack = json.loads(aip.handle_packet(json.dumps(
            {"op": "ACTION", "seq": 3, "player_id": "searcher_01",
             "action": "CORDON", "payload": {"target_node_id": neighbour, "ttl_seconds": 10}})))
        self.assertTrue(ack["accepted"], ack)
        engine.step()
        self.assertTrue(engine.nodes[neighbour].locked)

    def test_non_adjacent_relocate_rejected(self):
        engine, aip = fresh_aip()
        aip.handle_packet(json.dumps(
            {"op": "JOIN", "player_id": "searcher_01", "role": "SEARCHER"}))
        spawn = engine.players["searcher_01"].node_id
        far = next(nid for nid, n in engine.nodes.items()
                   if nid != spawn and nid not in engine.nodes[spawn].adjacency)
        ack = json.loads(aip.handle_packet(json.dumps(
            {"op": "ACTION", "seq": 1, "player_id": "searcher_01",
             "action": "RELOCATE", "payload": {"target_node_id": far}})))
        self.assertFalse(ack["accepted"])
        self.assertEqual(ack["status"], "NON_ADJACENT_RELOCATE")

    def test_shelter_time_mark_commit_location_do_not_error(self):
        engine, aip = fresh_aip()
        aip.handle_packet(json.dumps(
            {"op": "JOIN", "player_id": "subject_01", "role": "SUBJECT"}))

        for action in ("SHELTER", "TIME_MARK", "COMMIT_LOCATION"):
            reset_rate_limit(engine, "subject_01")
            ack = json.loads(aip.handle_packet(json.dumps(
                {"op": "ACTION", "seq": 1, "player_id": "subject_01",
                 "action": action, "payload": {}})))
            self.assertTrue(ack["accepted"], (action, ack))
            engine.step()

        self.assertFalse(engine.players["subject_01"].hidden)
        types = [e["type"] for e in engine.tick_events]
        # The last step's events include COMMITTED.
        self.assertIn("COMMITTED", types)

    def test_cooldowns_decrement(self):
        engine, aip = fresh_aip()
        aip.handle_packet(json.dumps(
            {"op": "JOIN", "player_id": "searcher_01", "role": "SEARCHER"}))
        spawn = engine.players["searcher_01"].node_id
        aip.handle_packet(json.dumps(
            {"op": "ACTION", "seq": 1, "player_id": "searcher_01",
             "action": "SWEEP", "payload": {"target_node_id": spawn}}))
        engine.step()
        self.assertEqual(engine.players["searcher_01"].cooldowns["SWEEP"], 4)
        for expected in (3, 2, 1, 0):
            engine.step()
            self.assertEqual(engine.players["searcher_01"].cooldowns["SWEEP"], expected)


class TestMCP(unittest.TestCase):
    def test_initialize_and_tools_list(self):
        engine = fresh_engine()
        mcp = MCPServer(engine)
        init = mcp.handle_rpc({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        self.assertEqual(init["result"]["serverInfo"]["name"], "entrofield-mcp-server")
        tools = mcp.handle_rpc({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        names = [t["name"] for t in tools["result"]["tools"]]
        self.assertIn("entrofield_simulate_step", names)
        self.assertIn("entrofield_execute_action", names)
        self.assertIn("entrofield_query_subgraph", names)
        self.assertIn("entrofield_node_checkin", names)

    def test_simulate_5_ticks(self):
        engine = fresh_engine()
        mcp = MCPServer(engine)
        resp = mcp.handle_rpc({
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "entrofield_simulate_step", "arguments": {"ticks": 5}},
        })
        result = json.loads(resp["result"]["content"][0]["text"])
        self.assertEqual(result["ticks_advanced"], 5)
        self.assertEqual(result["current_tick"], 5)
        self.assertEqual(engine.tick, 5)
        self.assertIsNotNone(result["entropy"])

    def test_resources_read(self):
        engine = fresh_engine()
        mcp = MCPServer(engine)
        resp = mcp.handle_rpc({
            "jsonrpc": "2.0", "id": 1, "method": "resources/read",
            "params": {"uri": "entrofield://incident/state/summary"},
        })
        payload = json.loads(resp["result"]["contents"][0]["text"])
        self.assertEqual(payload["total_nodes"], 320)
        self.assertEqual(payload["phase"], "SETUP")

    def test_tools_list_declares_annotations(self):
        mcp = MCPServer(fresh_engine())
        tools = mcp.handle_rpc({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})
        hints = {"readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint"}
        by_name = {t["name"]: t for t in tools["result"]["tools"]}
        self.assertEqual(len(by_name), 8)
        for name, tool in by_name.items():
            self.assertIn("annotations", tool, name)
            self.assertEqual(set(tool["annotations"]), hints, name)
            self.assertFalse(tool["annotations"]["openWorldHint"], name)
        self.assertTrue(by_name["entrofield_query_subgraph"]["annotations"]["readOnlyHint"])
        self.assertTrue(by_name["entrofield_scenario"]["annotations"]["destructiveHint"])

    def test_lifecycle_tool_via_mcp(self):
        engine = fresh_engine()
        mcp = MCPServer(engine)
        join = mcp.handle_rpc({
            "jsonrpc": "2.0", "id": 0, "method": "tools/call",
            "params": {"name": "entrofield_join",
                       "arguments": {"player_id": "mgr", "role": "SEARCH_MANAGER"}},
        })
        token = json.loads(join["result"]["content"][0]["text"])["session_token"]

        def call(action, **extra):
            resp = mcp.handle_rpc({
                "jsonrpc": "2.0", "id": 1, "method": "tools/call",
                "params": {"name": "entrofield_lifecycle",
                           "arguments": {"action": action, "session_token": token, **extra}},
            })
            return resp

        result = json.loads(call("start")["result"]["content"][0]["text"])
        self.assertTrue(result["ok"])
        self.assertEqual(result["phase"], "RUNNING")
        self.assertEqual(engine.phase, "RUNNING")

        result = json.loads(call("pause")["result"]["content"][0]["text"])
        self.assertTrue(result["ok"])
        self.assertEqual(engine.phase, "PAUSED")

        result = json.loads(call("resume")["result"]["content"][0]["text"])
        self.assertTrue(result["ok"])
        self.assertEqual(engine.phase, "RUNNING")

        result = json.loads(call("end", reason="test complete")["result"]["content"][0]["text"])
        self.assertTrue(result["ok"])
        self.assertEqual(result["phase"], "ENDED")
        self.assertEqual(engine.phase, "ENDED")
        self.assertEqual(engine.end_reason, "test complete")

        resp = call("explode")
        self.assertIn("error", resp)
        self.assertEqual(resp["error"]["code"], -32602)

    def test_scenario_tool_via_mcp(self):
        engine = fresh_engine()
        mcp = MCPServer(engine)
        mcp.handle_rpc({
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "entrofield_join",
                       "arguments": {"player_id": "s1", "role": "SEARCHER"}},
        })
        mcp.handle_rpc({
            "jsonrpc": "2.0", "id": 2, "method": "tools/call",
            "params": {"name": "entrofield_simulate_step", "arguments": {"ticks": 3}},
        })
        self.assertEqual(engine.tick, 3)
        self.assertIn("s1", engine.players)
        mgr = mcp.handle_rpc({
            "jsonrpc": "2.0", "id": 9, "method": "tools/call",
            "params": {"name": "entrofield_join",
                       "arguments": {"player_id": "mgr", "role": "SEARCH_MANAGER"}},
        })
        mgr_token = json.loads(mgr["result"]["content"][0]["text"])["session_token"]

        resp = mcp.handle_rpc({
            "jsonrpc": "2.0", "id": 3, "method": "tools/call",
            "params": {"name": "entrofield_scenario",
                       "arguments": {"seed": 7, "subject_profile": "wandering", "pod": 0.5,
                                     "session_token": mgr_token}},
        })
        result = json.loads(resp["result"]["content"][0]["text"])
        self.assertTrue(result["ok"])
        self.assertEqual(result["seed"], 7)
        self.assertEqual(result["subject_profile"], "wandering")
        # The reset wiped the running exercise: no players, clock back to 0.
        self.assertEqual(engine.tick, 0)
        self.assertEqual(engine.players, {})
        self.assertEqual(engine.phase, "SETUP")
        self.assertEqual(engine.subject_profile, "wandering")


class TestDegreeCaps(unittest.TestCase):
    def test_no_node_exceeds_zone_cap(self):
        from entrofield import ZONE_PROFILES
        engine = fresh_engine()
        for zone, profile in ZONE_PROFILES.items():
            cap = 2 if zone == "Z4" else profile["max_deg"]
            for n in engine.nodes.values():
                if n.zone == zone:
                    self.assertLessEqual(len(n.adjacency), cap, f"{n.id} zone {zone}")
        # Measured maxima after the final cap pass.
        measured = {}
        for zone in ZONE_PROFILES:
            measured[zone] = max(len(n.adjacency) for n in engine.nodes.values() if n.zone == zone)
        self.assertEqual(measured, {"Z1": 6, "Z2": 4, "Z3": 5, "Z4": 2, "Z5": 4, "Z6": 3, "UG": 3})

    def test_edge_count_and_shafts_and_connected(self):
        engine = fresh_engine()
        total = sum(len(n.adjacency) for n in engine.nodes.values()) // 2
        self.assertEqual(total, 650)
        cross = sum(1 for n in engine.nodes.values() for a in n.adjacency
                    if engine.nodes[a].layer != n.layer) // 2
        self.assertEqual(cross, 12)
        # Connected: BFS from an arbitrary node reaches all 320.
        start = next(iter(engine.nodes))
        seen = {start}
        stack = [start]
        while stack:
            cur = stack.pop()
            for nb in engine.nodes[cur].adjacency:
                if nb not in seen:
                    seen.add(nb)
                    stack.append(nb)
        self.assertEqual(len(seen), 320)


class TestValidation(unittest.TestCase):
    def test_aip_malformed_packets_do_not_raise(self):
        _, aip = fresh_aip()
        for raw in ("[]", "123", "null", '"hi"', "{not json", "42"):
            resp = json.loads(aip.handle_packet(raw))
            self.assertEqual(resp["op"], "ERROR", raw)

    def test_aip_join_bad_types_do_not_raise(self):
        _, aip = fresh_aip()
        for pkt in ({"op": "JOIN", "player_id": "x", "role": 123},
                    {"op": "JOIN", "player_id": ["x"], "role": "SEARCHER"},
                    {"op": "JOIN", "player_id": "x", "role": "SEARCHER", "spawn_zone": 123},
                    {"op": "JOIN", "player_id": "x", "role": "SEARCHER", "spawn_zone": "NOPE"}):
            resp = json.loads(aip.handle_packet(json.dumps(pkt)))
            self.assertEqual(resp["op"], "ERROR", pkt)

    def test_aip_action_bad_payload_and_ttl(self):
        engine, aip = fresh_aip()
        aip.handle_packet(json.dumps({"op": "JOIN", "player_id": "s1", "role": "SEARCHER"}))
        for payload in (None, [], 123):
            ack = json.loads(aip.handle_packet(json.dumps(
                {"op": "ACTION", "player_id": "s1", "action": "SHELTER", "payload": payload})))
            # Either an ERROR packet or an ACK with accepted=False.
            self.assertTrue(ack["op"] == "ERROR" or not ack["accepted"], payload)
        for ttl in ("abc", None, 0, -5, 99999):
            ack = json.loads(aip.handle_packet(json.dumps(
                {"op": "ACTION", "player_id": "s1", "action": "CORDON",
                 "payload": {"target_node_id": "Z1_S_01", "ttl_seconds": ttl}})))
            self.assertFalse(ack["accepted"], ttl)
            self.assertEqual(ack["status"], "INVALID_TTL", ttl)

    def test_aip_checkin_bad_ttl_and_missing_device(self):
        _, aip = fresh_aip()
        for pkt in ({"op": "CHECK_IN", "node_id": "Z1_S_01", "device_id": "d1", "ttl_seconds": "abc"},
                    {"op": "CHECK_IN", "node_id": "Z1_S_01", "device_id": "d1", "ttl_seconds": 0},
                    {"op": "CHECK_IN", "node_id": "Z1_S_01", "ttl_seconds": 30},
                    {"op": "CHECK_IN", "node_id": 123, "device_id": "d1"}):
            resp = json.loads(aip.handle_packet(json.dumps(pkt)))
            self.assertEqual(resp["op"], "ERROR", pkt)

    def test_zombie_locks_fixed(self):
        engine = fresh_engine()
        node = engine.nodes["Z1_S_01"]
        with self.assertRaises(ValueError):
            node.check_in("d1", ttl_seconds=0)
        with self.assertRaises(ValueError):
            node.check_in("d1", ttl_seconds=99999)
        with self.assertRaises(ValueError):
            node.check_in("d1", ttl_seconds="abc")
        res = node.check_in("d1", ttl_seconds=3.7)
        self.assertEqual(res["status"], "LOCKED")
        self.assertEqual(res["ttl"], 3)
        # Expires after 3 ticks.
        for _ in range(3):
            engine.step()
        self.assertFalse(node.locked)
        # A lock stranded at ttl <= 0 is freed by step(), not stuck.
        node.locked = True
        node.active_device_id = "d1"
        node.lock_ttl = 0
        engine.step()
        self.assertFalse(node.locked)

    def test_move_revalidated_at_resolve_time(self):
        engine, aip = fresh_aip()
        aip.handle_packet(json.dumps({"op": "JOIN", "player_id": "s1", "role": "SEARCHER"}))
        spawn = engine.players["s1"].node_id
        neighbour = engine.nodes[spawn].adjacency[0]
        reset_rate_limit(engine, "s1")
        ack = json.loads(aip.handle_packet(json.dumps(
            {"op": "ACTION", "player_id": "s1", "action": "RELOCATE",
             "payload": {"target_node_id": neighbour}})))
        self.assertTrue(ack["accepted"])
        # Lock the destination after queueing, before the tick.
        engine.nodes[neighbour].check_in("other", ttl_seconds=30)
        engine.step()
        self.assertEqual(engine.players["s1"].node_id, spawn)
        self.assertIn("RELOCATE_REJECTED", [e["type"] for e in engine.tick_events])

    def test_stale_pending_action_does_not_crash_step(self):
        engine = fresh_engine()
        # Deliberately legacy: a stale queued action using the pre-SAR name
        # must be normalised, not crash step().
        engine.pending_actions.append({"player_id": "ghost", "action": "MOVE",
                                       "payload": {"target_node_id": "Z1_S_01"}})
        engine.step()  # must not raise
        self.assertEqual(engine.tick, 1)

    def test_seed_must_be_int(self):
        from entrofield import EntrofieldCoreEngine
        with self.assertRaises(TypeError):
            EntrofieldCoreEngine(seed=None)
        with self.assertRaises(TypeError):
            EntrofieldCoreEngine(seed=[42])


class TestMCPValidation(unittest.TestCase):
    def test_non_dict_requests_do_not_raise(self):
        mcp = MCPServer(fresh_engine())
        for req in (None, "x", [], 123):
            resp = mcp.handle_rpc(req)  # type: ignore[arg-type]
            self.assertIn("error", resp)
            self.assertEqual(resp["error"]["code"], -32602)

    def test_notifications_swallowed_and_ping(self):
        mcp = MCPServer(fresh_engine())
        self.assertIsNone(mcp.handle_rpc(
            {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}}))
        self.assertIsNone(mcp.handle_rpc(
            {"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {}}))
        ping = mcp.handle_rpc({"jsonrpc": "2.0", "id": 1, "method": "ping", "params": {}})
        self.assertEqual(ping["result"], {})

    def test_initialize_negotiates_protocol_version(self):
        mcp = MCPServer(fresh_engine())
        init = mcp.handle_rpc({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                               "params": {"protocolVersion": "2025-03-26"}})
        self.assertEqual(init["result"]["protocolVersion"], "2025-03-26")
        init2 = mcp.handle_rpc({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        self.assertEqual(init2["result"]["protocolVersion"], "2025-06-18")

    def test_simulate_step_rejects_out_of_range_ticks(self):
        mcp = MCPServer(fresh_engine())
        for ticks in (0, -5, 101, 10 ** 9, "abc", True):
            resp = mcp.handle_rpc({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                   "params": {"name": "entrofield_simulate_step",
                                              "arguments": {"ticks": ticks}}})
            self.assertIn("error", resp, ticks)
            self.assertEqual(resp["error"]["code"], -32602, ticks)

    def test_join_tool_then_execute_action_without_target(self):
        engine = fresh_engine()
        mcp = MCPServer(engine)
        join = mcp.handle_rpc({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                               "params": {"name": "entrofield_join",
                                          "arguments": {"player_id": "agent1", "role": "SUBJECT"}}})
        self.assertIn("result", join)
        agent_token = json.loads(join["result"]["content"][0]["text"])["session_token"]
        tools = mcp.handle_rpc({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        names = [t["name"] for t in tools["result"]["tools"]]
        self.assertIn("entrofield_join", names)
        exec_tool = [t for t in tools["result"]["tools"] if t["name"] == "entrofield_execute_action"][0]
        self.assertEqual(exec_tool["inputSchema"]["required"], ["player_id", "action"])
        # SHELTER needs no target_node_id.
        resp = mcp.handle_rpc({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                               "params": {"name": "entrofield_execute_action",
                                          "arguments": {"player_id": "agent1", "action": "SHELTER",
                                                        "session_token": agent_token}}})
        result = json.loads(resp["result"]["content"][0]["text"])
        self.assertTrue(result["accepted"], result)
        engine.step()
        self.assertTrue(engine.players["agent1"].hidden)

    def test_execute_action_forwards_ttl(self):
        engine = fresh_engine()
        mcp = MCPServer(engine)
        join = mcp.handle_rpc({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                        "params": {"name": "entrofield_join",
                                   "arguments": {"player_id": "s1", "role": "SEARCHER"}}})
        s1_token = json.loads(join["result"]["content"][0]["text"])["session_token"]
        spawn = engine.players["s1"].node_id
        resp = mcp.handle_rpc({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                               "params": {"name": "entrofield_execute_action",
                                          "arguments": {"player_id": "s1", "action": "CORDON",
                                                        "target_node_id": spawn, "ttl_seconds": 7,
                                                        "session_token": s1_token}}})
        result = json.loads(resp["result"]["content"][0]["text"])
        self.assertTrue(result["accepted"], result)
        engine.step()
        self.assertEqual(engine.nodes[spawn].lock_ttl, 6)  # 7, decremented once by the tick


class TestLegacyAliases(unittest.TestCase):
    """Pre-SAR role/action names, the old resource URI, and the
    entrofield_register tool alias keep working after the SAR rename."""

    def test_old_role_names_accepted_and_normalised(self):
        engine, aip = fresh_aip()
        for old, canonical in (("SEEKER", "SEARCHER"), ("HIDER", "SUBJECT"),
                               ("COMMANDER", "SEARCH_MANAGER"), ("OBSERVER", "ASSESSOR")):
            pid = f"legacy_{old.lower()}"
            resp = json.loads(aip.handle_packet(json.dumps(
                {"op": "JOIN", "player_id": pid, "role": old})))
            self.assertEqual(resp["op"], "WELCOME", old)
            self.assertEqual(engine.players[pid].role, canonical, old)

    def test_old_action_names_accepted(self):
        engine, aip = fresh_aip()
        aip.handle_packet(json.dumps(
            {"op": "JOIN", "player_id": "s1", "role": "SEARCHER"}))
        spawn = engine.players["s1"].node_id
        ack = json.loads(aip.handle_packet(json.dumps(
            {"op": "ACTION", "seq": 1, "player_id": "s1",
             "action": "SEE", "payload": {"target_node_id": spawn}})))
        self.assertTrue(ack["accepted"], ack)
        engine.step()
        reset_rate_limit(engine, "s1")
        neighbour = engine.nodes[spawn].adjacency[0]
        ack = json.loads(aip.handle_packet(json.dumps(
            {"op": "ACTION", "seq": 2, "player_id": "s1",
             "action": "MOVE", "payload": {"target_node_id": neighbour}})))
        self.assertTrue(ack["accepted"], ack)
        engine.step()
        self.assertEqual(engine.players["s1"].node_id, neighbour)

    def test_old_resource_uri_alias(self):
        engine = fresh_engine()
        mcp = MCPServer(engine)
        for uri in ("entrofield://incident/state/summary",
                    "entrofield://match/state/summary"):
            resp = mcp.handle_rpc({
                "jsonrpc": "2.0", "id": 1, "method": "resources/read",
                "params": {"uri": uri},
            })
            payload = json.loads(resp["result"]["contents"][0]["text"])
            self.assertEqual(payload["total_nodes"], 320, uri)

    def test_register_tool_alias(self):
        engine = fresh_engine()
        mcp = MCPServer(engine)
        tools = mcp.handle_rpc({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})
        names = [t["name"] for t in tools["result"]["tools"]]
        self.assertIn("entrofield_join", names)
        self.assertIn("entrofield_register", names)
        resp = mcp.handle_rpc({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                               "params": {"name": "entrofield_register",
                                          "arguments": {"player_id": "r1", "role": "ASSESSOR"}}})
        self.assertIn("result", resp)
        self.assertEqual(engine.players["r1"].role, "ASSESSOR")


if __name__ == "__main__":
    unittest.main()
