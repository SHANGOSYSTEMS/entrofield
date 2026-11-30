"""Tests for the 1.1.0 play-prototype behaviour: Cooper POA update,
POS ranking, found condition, exercise lifecycle, subject profiles,
explicit role, role-before-rate-limit, event history, TTL in ticks.
Standard library unittest only.
"""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from entrofield import EntrofieldCoreEngine, AIPGateway, MCPServer


def fresh_engine(**kw):
    kw.setdefault("seed", 42)
    return EntrofieldCoreEngine(**kw)


def reset_rate_limit(engine, player_id):
    engine.players[player_id].last_action_ts = 0.0


class TestCooperAndPos(unittest.TestCase):
    def test_sweep_reduces_poa_does_not_clear_it(self):
        engine = fresh_engine()
        aip = AIPGateway(engine)
        aip.handle_packet(json.dumps(
            {"op": "JOIN", "player_id": "s1", "role": "SEARCHER", "spawn_zone": "Z3"}))
        spawn = engine.players["s1"].node_id
        poa_before = sum(n.probability for n in engine.nodes.values()
                         if n.zone == "Z3")
        self.assertGreater(poa_before, 0.9)
        aip.handle_packet(json.dumps(
            {"op": "ACTION", "player_id": "s1", "action": "SWEEP",
             "payload": {"target_node_id": spawn}}))
        engine.step()
        # Cooper with POD 0.50: POA in the swept radius is halved, not zeroed.
        swept = [n for n in engine.nodes.values() if n.zone == "Z3"]
        self.assertTrue(any(n.probability > 0 for n in swept))
        total = sum(n.probability for n in engine.nodes.values())
        self.assertAlmostEqual(total, 1.0, places=6)

    def test_pos_is_poa_times_pod(self):
        engine = fresh_engine(pod=0.5)
        top = engine.top_pos(5)
        self.assertEqual(len(top), 5)
        for row in top:
            self.assertAlmostEqual(row["pos"], row["poa"] * 0.5, places=5)
            self.assertEqual(row["pod"], 0.5)
        # Top POS ordering matches top POA ordering (same POD everywhere).
        poa = engine.top_poa(5)
        self.assertEqual([r["id"] for r in top], [r["id"] for r in poa])

    def test_sweep_with_pod_one_finds_subject_in_radius(self):
        engine = fresh_engine(pod=1.0)
        aip = AIPGateway(engine)
        aip.handle_packet(json.dumps(
            {"op": "JOIN", "player_id": "subj", "role": "SUBJECT"}))
        subject_node = engine.players["subj"].node_id
        aip.handle_packet(json.dumps(
            {"op": "JOIN", "player_id": "s1", "role": "SEARCHER",
             "spawn_zone": "Z3"}))
        aip.handle_packet(json.dumps(
            {"op": "ACTION", "player_id": "s1", "action": "SWEEP",
             "payload": {"target_node_id": subject_node}}))
        engine.step()
        self.assertTrue(engine.found)
        self.assertEqual(engine.phase, "ENDED")
        self.assertEqual(engine.end_reason, "found")

    def test_relocate_onto_subject_finds_them(self):
        engine = fresh_engine()
        aip = AIPGateway(engine)
        aip.handle_packet(json.dumps(
            {"op": "JOIN", "player_id": "subj", "role": "SUBJECT"}))
        subject_node = engine.players["subj"].node_id
        aip.handle_packet(json.dumps(
            {"op": "JOIN", "player_id": "s1", "role": "SEARCHER",
             "spawn_zone": "Z3"}))
        # Walk the searcher adjacent to the subject, then onto them.
        # Use the engine directly to place the searcher next door: this
        # test checks the found rule, not pathfinding.
        neighbours = engine.nodes[subject_node].adjacency
        self.assertTrue(neighbours)
        engine.players["s1"].node_id = neighbours[0]
        reset_rate_limit(engine, "s1")
        ack = json.loads(aip.handle_packet(json.dumps(
            {"op": "ACTION", "player_id": "s1", "action": "RELOCATE",
             "payload": {"target_node_id": subject_node}})))
        self.assertTrue(ack["accepted"], ack)
        engine.step()
        self.assertTrue(engine.found)
        self.assertEqual(engine.phase, "ENDED")


class TestExplicitRoleAndErrors(unittest.TestCase):
    def test_join_without_role_is_rejected(self):
        _, aip = fresh_engine(), None
        engine = fresh_engine()
        aip = AIPGateway(engine)
        resp = json.loads(aip.handle_packet(json.dumps(
            {"op": "JOIN", "player_id": "anon"})))
        self.assertEqual(resp["op"], "ERROR")
        self.assertEqual(resp["code"], "ROLE_REQUIRED")
        self.assertNotIn("anon", engine.players)

    def test_mcp_join_without_role_is_rejected(self):
        mcp = MCPServer(fresh_engine())
        resp = mcp.handle_rpc({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                               "params": {"name": "entrofield_join",
                                          "arguments": {"player_id": "anon"}}})
        self.assertIn("error", resp)
        self.assertEqual(resp["error"]["code"], -32602)

    def test_assessor_cannot_relocate(self):
        engine = fresh_engine()
        aip = AIPGateway(engine)
        aip.handle_packet(json.dumps(
            {"op": "JOIN", "player_id": "obs", "role": "ASSESSOR"}))
        spawn = engine.players["obs"].node_id
        neighbour = engine.nodes[spawn].adjacency[0]
        ack = json.loads(aip.handle_packet(json.dumps(
            {"op": "ACTION", "player_id": "obs", "action": "RELOCATE",
             "payload": {"target_node_id": neighbour}})))
        self.assertFalse(ack["accepted"])
        self.assertEqual(ack["status"], "UNAUTHORIZED_ROLE_FOR_ABILITY")
        engine.step()
        self.assertEqual(engine.players["obs"].node_id, spawn)

    def test_role_error_is_not_masked_by_rate_limit(self):
        engine = fresh_engine()
        aip = AIPGateway(engine)
        aip.handle_packet(json.dumps(
            {"op": "JOIN", "player_id": "obs", "role": "ASSESSOR"}))
        # An accepted action first, so the rate-limit window is open.
        ack = json.loads(aip.handle_packet(json.dumps(
            {"op": "ACTION", "player_id": "obs", "action": "TIME_MARK",
             "payload": {}})))
        self.assertTrue(ack["accepted"], ack)
        ack = json.loads(aip.handle_packet(json.dumps(
            {"op": "ACTION", "player_id": "obs", "action": "SWEEP",
             "payload": {}})))
        self.assertFalse(ack["accepted"])
        self.assertEqual(ack["status"], "UNAUTHORIZED_ROLE_FOR_ABILITY")

    def test_rejoin_is_rejected(self):
        engine = fresh_engine()
        aip = AIPGateway(engine)
        aip.handle_packet(json.dumps(
            {"op": "JOIN", "player_id": "dup", "role": "SEARCHER"}))
        resp = json.loads(aip.handle_packet(json.dumps(
            {"op": "JOIN", "player_id": "dup", "role": "ASSESSOR"})))
        self.assertEqual(resp["op"], "ERROR")
        self.assertEqual(engine.players["dup"].role, "SEARCHER")

    def test_remove_then_rejoin_works(self):
        engine = fresh_engine()
        aip = AIPGateway(engine)
        aip.handle_packet(json.dumps(
            {"op": "JOIN", "player_id": "dup", "role": "SEARCHER"}))
        self.assertTrue(engine.remove_player("dup"))
        resp = json.loads(aip.handle_packet(json.dumps(
            {"op": "JOIN", "player_id": "dup", "role": "ASSESSOR"})))
        self.assertEqual(resp["op"], "WELCOME")
        self.assertEqual(engine.players["dup"].role, "ASSESSOR")


class TestLifecycleAndHistory(unittest.TestCase):
    def test_pause_blocks_ticks_and_end_blocks_actions(self):
        engine = fresh_engine()
        aip = AIPGateway(engine)
        aip.handle_packet(json.dumps(
            {"op": "JOIN", "player_id": "s1", "role": "SEARCHER"}))
        self.assertTrue(engine.start()["ok"])
        self.assertTrue(engine.pause()["ok"])
        engine.step()
        self.assertEqual(engine.tick, 0)
        ack = json.loads(aip.handle_packet(json.dumps(
            {"op": "ACTION", "player_id": "s1", "action": "TIME_MARK",
             "payload": {}})))
        self.assertFalse(ack["accepted"])
        self.assertEqual(ack["status"], "EXERCISE_PAUSED")
        self.assertTrue(engine.resume()["ok"])
        engine.step()
        self.assertEqual(engine.tick, 1)
        self.assertTrue(engine.end("test end")["ok"])
        ack = json.loads(aip.handle_packet(json.dumps(
            {"op": "ACTION", "player_id": "s1", "action": "TIME_MARK",
             "payload": {}})))
        self.assertEqual(ack["status"], "EXERCISE_ENDED")

    def test_event_history_is_retained(self):
        engine = fresh_engine()
        aip = AIPGateway(engine)
        aip.handle_packet(json.dumps(
            {"op": "JOIN", "player_id": "s1", "role": "SEARCHER"}))
        engine.start()
        # TIME_MARK has a 1-tick cooldown, so it lands every other tick.
        for _ in range(10):
            reset_rate_limit(engine, "s1")
            aip.handle_packet(json.dumps(
                {"op": "ACTION", "player_id": "s1", "action": "TIME_MARK",
                 "payload": {}}))
            engine.step()
        # The last tick has no marker (cooldown); history still keeps all 5.
        self.assertLessEqual(len(engine.tick_events), 1)
        markers = [e for e in engine.event_history if e["type"] == "CLOCK_MARKER"]
        self.assertEqual(len(markers), 5)
        self.assertEqual([e["tick"] for e in markers], [1, 3, 5, 7, 9])

    def test_reset_rebuilds(self):
        engine = fresh_engine()
        aip = AIPGateway(engine)
        aip.handle_packet(json.dumps(
            {"op": "JOIN", "player_id": "s1", "role": "SEARCHER"}))
        engine.start()
        engine.step()
        self.assertEqual(engine.tick, 1)
        engine.reset(seed=7, subject_profile="wandering", pod=0.3)
        self.assertEqual(engine.tick, 0)
        self.assertEqual(engine.phase, "SETUP")
        self.assertEqual(engine.players, {})
        self.assertEqual(engine.event_history, [])
        self.assertEqual(engine.subject_profile, "wandering")
        self.assertEqual(engine.pod, 0.3)
        self.assertEqual(len(engine.nodes), 320)

    def test_debrief_reveals_subject_only_after_end(self):
        engine = fresh_engine()
        aip = AIPGateway(engine)
        aip.handle_packet(json.dumps(
            {"op": "JOIN", "player_id": "subj", "role": "SUBJECT"}))
        node = engine.players["subj"].node_id
        engine.start()
        engine.step()
        # Before the end, the debrief hides the subject's node.
        self.assertIsNone(engine.debrief()["subject_node"])
        self.assertIsNone([p for p in engine.debrief()["players"]
                           if p["role"] == "SUBJECT"][0]["node_id"])
        engine.end("test end")
        self.assertEqual(engine.debrief()["subject_node"], node)

    def test_dashboard_state_never_reveals_subject_node(self):
        import sys as _sys
        _sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        from server import PlayServer
        engine = fresh_engine()
        aip = AIPGateway(engine)
        aip.handle_packet(json.dumps(
            {"op": "JOIN", "player_id": "subj", "role": "SUBJECT"}))
        node = engine.players["subj"].node_id
        server = PlayServer(engine)
        try:
            state = server.state()
            # No player entry may name the subject's node, and there is
            # no subject_node field. (The node id still appears as a key
            # in the POA field, which lists all 320 nodes equally — that
            # does not identify the subject.)
            self.assertNotIn("subject_node", state)
            self.assertTrue(all(p["node_id"] != node for p in state["players"]))
            subject_rows = [p for p in state["players"] if p["role"] == "SUBJECT"]
            self.assertEqual(subject_rows[0]["node_id"], None)
        finally:
            server._stop.set()

    def test_dashboard_state_events_and_messages_never_reveal_subject_node(self):
        # Regression: the players list hid the subject's node, but the
        # raw event history in /api/state gave it away — SUBJECT_SHELTERED,
        # PARTICIPANT_RELOCATED, CLOCK_MARKER and COMMITTED all record
        # node_id, and the relocate message named the destination.
        engine = fresh_engine()
        aip = AIPGateway(engine)
        aip.handle_packet(json.dumps(
            {"op": "JOIN", "player_id": "subj", "role": "SUBJECT"}))
        aip.handle_packet(json.dumps(
            {"op": "JOIN", "player_id": "s1", "role": "SEARCHER"}))
        start_node = engine.players["subj"].node_id
        engine.start()
        for action, payload in [
                ("SHELTER", {}),
                ("TIME_MARK", {}),
                ("RELOCATE", {"target_node_id": engine.nodes[start_node].adjacency[0]}),
                ("COMMIT_LOCATION", {})]:
            reset_rate_limit(engine, "subj")
            aip.handle_packet(json.dumps(
                {"op": "ACTION", "player_id": "subj", "action": action,
                 "payload": payload}))
            engine.step()
        subject_nodes = {start_node, engine.players["subj"].node_id}
        # The raw history does record the nodes; the dashboard must not
        # receive them.
        self.assertTrue(any(e.get("node_id") in subject_nodes
                            for e in engine.event_history))
        import sys as _sys
        _sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        from server import PlayServer
        server = PlayServer(engine)
        server.auto_tick = False
        try:
            state = server.state()
            for event in state["events"]:
                self.assertNotIn(event.get("node_id"), subject_nodes)
            for message in state["messages"]:
                self.assertTrue(all(n not in message for n in subject_nodes))
            # The pre-end debrief hides the node in its events too.
            for event in engine.debrief()["events"]:
                self.assertNotIn(event.get("node_id"), subject_nodes)
            self.assertIsNone(engine.debrief()["subject_node"])
        finally:
            server._stop.set()
        # After the end, the full record is revealed, as intended.
        engine.end("test end")
        self.assertEqual(engine.debrief()["subject_node"],
                         engine.players["subj"].node_id)


class TestSubjectProfiles(unittest.TestCase):
    def test_stationary_subject_does_not_move(self):
        engine = fresh_engine(subject_profile="stationary")
        aip = AIPGateway(engine)
        aip.handle_packet(json.dumps(
            {"op": "JOIN", "player_id": "subj", "role": "SUBJECT"}))
        node = engine.players["subj"].node_id
        for _ in range(20):
            engine.step()
        self.assertEqual(engine.players["subj"].node_id, node)

    def test_wandering_subject_moves(self):
        engine = fresh_engine(subject_profile="wandering")
        aip = AIPGateway(engine)
        aip.handle_packet(json.dumps(
            {"op": "JOIN", "player_id": "subj", "role": "SUBJECT"}))
        node = engine.players["subj"].node_id
        for _ in range(100):
            engine.step()
        self.assertNotEqual(engine.players["subj"].node_id, node)

    def test_sheltering_subject_hides(self):
        engine = fresh_engine(subject_profile="sheltering")
        aip = AIPGateway(engine)
        aip.handle_packet(json.dumps(
            {"op": "JOIN", "player_id": "subj", "role": "SUBJECT"}))
        engine.step()
        self.assertTrue(engine.players["subj"].hidden)


class TestTtlTicks(unittest.TestCase):
    def test_check_in_ttl_ticks(self):
        engine = fresh_engine()
        node = engine.nodes["Z1_S_01"]
        res = node.check_in("d1", ttl_ticks=5)
        self.assertEqual(res["ttl_ticks"], 5)
        self.assertEqual(node.lock_ttl, 5)

    def test_check_in_ttl_seconds_alias_still_works(self):
        engine = fresh_engine()
        node = engine.nodes["Z1_S_01"]
        res = node.check_in("d1", ttl_seconds=5)
        self.assertEqual(res["ttl_ticks"], 5)


if __name__ == "__main__":
    unittest.main()
