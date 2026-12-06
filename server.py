"""ENTROFIELD local play server (stdlib only).

Serves the React dashboard (web/play/) and a small JSON API over one
shared EntrofieldCoreEngine instance, so every player on the same
Wi-Fi joins the same incident. No third-party dependencies, no
internet needed at run time, no publishing.

Run:
    python3 entrofield.py --serve [--port 8765] [--seed 42]
        [--subject-profile stationary] [--pod 0.50]
or:
    python3 server.py [--port 8765]

Then open http://localhost:8765/ on this computer, or
http://<this-computer's-LAN-address>:8765/ on a phone on the same Wi-Fi.

The subject's node is never sent to the dashboard. It is revealed
only in the debrief, after the exercise has ended.
"""
import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from entrofield import EntrofieldCoreEngine, ZONE_PROFILES

BASE = Path(__file__).resolve().parent
PLAY_DIR = BASE / "web" / "play"

ROLE_DESCRIPTIONS = {
    "SEARCHER": "Search team. You move, sweep and cordon.",
    "SEARCH_MANAGER": "Search manager. You direct the search: sweep and cordon.",
    "SUBJECT": "The missing person. You shelter and commit to a place.",
    "ASSESSOR": "Assessor. You watch and debrief. You cannot move, sweep or cordon.",
}

ACTION_DESCRIPTIONS = {
    "RELOCATE": "Move to a nearby area.",
    "SWEEP": "Search an area. Probability there is reduced by the Cooper rule.",
    "CORDON": "Close off an area for 10 ticks. Nothing moves through it.",
    "SHELTER": "Mark yourself as sheltering where you are.",
    "TIME_MARK": "Record a time marker on the incident clock.",
    "COMMIT_LOCATION": "Stop sheltering and commit to where you are.",
}

STATUS_PLAIN = {
    "QUEUED": "Queued. It will happen on the next tick.",
    "INVALID_ACTION": "That is not a known action.",
    "INVALID_PLAYER_ID": "That player is not registered. Join first.",
    "INVALID_PAYLOAD": "The action details were not in the right form.",
    "INVALID_TTL": "A cordon lasts 1 to 3600 ticks. Pick a number in that range.",
    "INVALID_LABEL": "A label must be text.",
    "INVALID_TARGET_NODE": "That area does not exist on the map.",
    "UNREGISTERED_PLAYER": "That player is not registered. Join first.",
    "NON_ADJACENT_RELOCATE": "You can only move to an area next to where you are.",
    "PATH_CORDONED": "The way is cordoned off. Pick another route.",
    "UNAUTHORIZED_ROLE_FOR_ABILITY": "Your role cannot do that. Check what your role is for.",
    "RATE_LIMIT_EXCEEDED": "Too fast. Wait a moment and try again.",
    "EXERCISE_PAUSED": "The exercise is paused. Resume it first.",
    "EXERCISE_ENDED": "The exercise has ended. Reset it to start again.",
}


def plain_status(status: str) -> str:
    if status.startswith("ACTION_ON_COOLDOWN:"):
        n = status.split(":", 1)[1]
        return f"Still cooling down. Ready in {n} tick(s)."
    if status.startswith("INVALID_ACTION:"):
        return "That is not a known action."
    return STATUS_PLAIN.get(status, status)


def describe_event(event, subject_ids=()):
    """One plain-English sentence for an engine event. Never reveals
    the subject's node. `subject_ids` are the player ids that have
    ever joined as SUBJECT: a PARTICIPANT_RELOCATED message for one
    of them names no destination."""
    t = event.get("type")
    tick = event.get("tick", "?")
    if t == "SWEEP_EXECUTED":
        pod = event.get("pod", 0.5)
        if event.get("found"):
            return (f"Tick {tick}: Found! A sweep covered the subject's area "
                    f"and the search found them (POD {pod:.2f}). Exercise over.")
        if event.get("subject_in_radius"):
            return (f"Tick {tick}: Swept {event.get('nodes_cleared')} areas around "
                    f"{event.get('origin')}. The subject was in that area, but this "
                    f"sweep did not find them (POD {pod:.2f}). Probability there is now lower.")
        return (f"Tick {tick}: Swept {event.get('nodes_cleared')} areas around "
                f"{event.get('origin')}. Probability in that area is now lower "
                f"(Cooper update, POD {pod:.2f}). No sign of the subject in that sweep.")
    if t == "PARTICIPANT_RELOCATED":
        if event.get("player_id") in subject_ids:
            return f"Tick {tick}: {event.get('player_id')} moved."
        return f"Tick {tick}: {event.get('player_id')} moved to {event.get('node_id')}."
    if t == "SUBJECT_FOUND":
        return f"Tick {tick}: The subject was found ({event.get('how')})."
    if t == "SUBJECT_MOVED":
        return f"Tick {tick}: The subject moved ({event.get('profile')} behaviour)."
    if t == "SUBJECT_SHELTERED":
        return f"Tick {tick}: The subject is sheltering."
    if t == "CORDON_ENGAGED":
        return (f"Tick {tick}: {event.get('node_id')} cordoned off for "
                f"{event.get('ttl')} ticks.")
    if t == "CORDON_CONFLICT":
        return f"Tick {tick}: Cordon refused — that area is already cordoned by someone else."
    if t == "CORDON_EXPIRED":
        return f"Tick {tick}: The cordon on {event.get('node_id')} expired."
    if t == "RELOCATE_REJECTED":
        return (f"Tick {tick}: Move refused — {event.get('reason')}. "
                "You can only move to an area next to where you are.")
    if t == "CLOCK_MARKER":
        label = event.get("label") or ""
        return f"Tick {tick}: Time marker recorded {label}."
    if t == "COMMITTED":
        return f"Tick {tick}: {event.get('player_id')} committed to their current area."
    if t == "EXERCISE_STARTED":
        return (f"Tick {tick}: Exercise started. Subject profile: "
                f"{event.get('subject_profile')}. POD {event.get('pod'):.2f}.")
    if t == "EXERCISE_PAUSED":
        return f"Tick {tick}: Exercise paused."
    if t == "EXERCISE_RESUMED":
        return f"Tick {tick}: Exercise resumed."
    if t == "EXERCISE_ENDED":
        return f"Tick {tick}: Exercise ended ({event.get('reason')})."
    if t == "ACTION_FAILED":
        return (f"Tick {tick}: An action by {event.get('player_id')} failed "
                f"({event.get('error')}).")
    return None


class PlayServer:
    def __init__(self, engine: EntrofieldCoreEngine):
        self.engine = engine
        self.lock = threading.Lock()
        self.auto_tick = True
        self.messages = []  # plain-English feedback log, newest last
        self._seen_events = 0
        # Player ids that have ever joined as SUBJECT. Kept after a
        # subject leaves, so their old events stay hidden too.
        self._subject_ids = set()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._auto_tick_loop, daemon=True)
        self._thread.start()

    def _auto_tick_loop(self):
        while not self._stop.is_set():
            time.sleep(1.0)
            with self.lock:
                if self.auto_tick and self.engine.phase == "RUNNING" and not self.engine.found:
                    self.engine.step()
                    self._drain_events()

    def _subject_ids_now(self):
        """Every player id that is, or ever was, a SUBJECT in this
        exercise. Current players cover the AIP/MCP join path; the
        remembered set covers a subject who has since left."""
        return self._subject_ids | {
            pid for pid, p in self.engine.players.items()
            if p.role == "SUBJECT"}

    @staticmethod
    def _sanitise_events(events, subject_ids):
        """Copy of `events` with the subject's node removed. Events
        for a SUBJECT player (shelter, relocate, time mark, commit)
        record that player's node; the live dashboard must never
        receive it — only the debrief, after the exercise ends, may
        reveal it. Subject-only event types are stripped regardless
        of whether the player is still registered."""
        out = []
        for event in events:
            ev = dict(event)
            if (ev.get("player_id") in subject_ids
                    or ev.get("type") in {"SUBJECT_SHELTERED", "SUBJECT_MOVED"}):
                ev.pop("node_id", None)
            out.append(ev)
        return out

    def _drain_events(self):
        """Translate new engine events into the plain-English log."""
        history = self.engine.event_history
        subject_ids = self._subject_ids_now()
        for event in history[self._seen_events:]:
            text = describe_event(event, subject_ids)
            if text:
                self.messages.append(text)
        self._seen_events = len(history)
        if len(self.messages) > 200:
            del self.messages[: len(self.messages) - 200]

    def state(self):
        e = self.engine
        self._drain_events()
        players = []
        for p in e.players.values():
            # The subject's node is never sent to the dashboard. It is
            # revealed only in the debrief, after the exercise ends.
            players.append({
                "player_id": p.player_id, "role": p.role,
                "node_id": p.node_id if p.role != "SUBJECT" else None,
                "hidden": p.hidden,
                "cooldowns": dict(p.cooldowns),
            })
        return {
            "tick": e.tick, "phase": e.phase, "entropy": round(e.calculate_entropy(), 4),
            "pod": e.pod, "subject_profile": e.subject_profile,
            "found": e.found, "end_reason": e.end_reason,
            "seed": e.seed, "auto_tick": self.auto_tick,
            "players": players,
            "poa": {nid: round(n.probability, 5) for nid, n in e.nodes.items()},
            "top_poa": e.top_poa(15), "top_pos": e.top_pos(15),
            "locked": [{"id": n.id, "ttl_ticks": n.lock_ttl}
                       for n in e.nodes.values() if n.locked],
            # Raw history would leak the subject's node through
            # SUBJECT_SHELTERED / PARTICIPANT_RELOCATED / CLOCK_MARKER
            # / COMMITTED events. Sanitise before sending.
            "events": self._sanitise_events(
                e.event_history[-50:], self._subject_ids_now()),
            "messages": list(self.messages[-30:]),
            "roles": ROLE_DESCRIPTIONS,
            "zones": {z: {"name": p["name"], "count": p["count"]}
                      for z, p in ZONE_PROFILES.items()},
        }

    def topology(self):
        e = self.engine
        return {"nodes": [
            {"id": n.id, "x": round(n.x, 1), "y": round(n.y, 1),
             "zone": n.zone, "layer": n.layer, "alpha": n.visibility,
             "adjacency": list(n.adjacency)}
            for n in e.nodes.values()],
            "edges": len({tuple(sorted((n.id, a))) for n in e.nodes.values()
                          for a in n.adjacency}),
            "seed": e.seed}


def make_handler(server: PlayServer):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            pass

        def _send_json(self, obj, status=200):
            body = json.dumps(obj).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _send_file(self, path: Path, content_type: str):
            body = path.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _read_json(self):
            length = int(self.headers.get("Content-Length") or 0)
            if not length:
                return {}
            return json.loads(self.rfile.read(length) or b"{}")

        def do_GET(self):
            if self.path in ("/", "/index.html"):
                self._send_file(PLAY_DIR / "index.html", "text/html; charset=utf-8")
            elif self.path == "/dashboard.bundle.js":
                self._send_file(PLAY_DIR / "dashboard.bundle.js",
                                "text/javascript; charset=utf-8")
            elif self.path == "/api/topology":
                with server.lock:
                    self._send_json(server.topology())
            elif self.path == "/api/state":
                with server.lock:
                    self._send_json(server.state())
            elif self.path == "/api/debrief":
                with server.lock:
                    self._send_json(server.engine.debrief())
            else:
                self._send_json({"error": "not found"}, status=404)

        def do_POST(self):
            try:
                body = self._read_json()
            except Exception:
                self._send_json({"ok": False, "error": "body must be JSON"}, status=400)
                return
            with server.lock:
                e = server.engine
                if self.path == "/api/join":
                    name = (body.get("name") or "").strip()
                    role = body.get("role")
                    if not name:
                        self._send_json({"ok": False, "error": "Pick a name first."}, status=400)
                        return
                    if not isinstance(role, str) or not role.strip():
                        self._send_json({"ok": False, "error": "Pick a role first."}, status=400)
                        return
                    if e.phase == "ENDED":
                        self._send_json({"ok": False, "error": "Exercise has ended. Reset it to start again."}, status=400)
                        return
                    player_id = re.sub(r"[^A-Za-z0-9_-]", "", name.replace(" ", "_")) or "player"
                    player_id = f"{player_id}-{int(time.time()) % 100000}"
                    try:
                        player = e.register_player(player_id, role,
                                                   spawn_zone=body.get("spawn_zone"))
                    except (ValueError, TypeError) as exc:
                        self._send_json({"ok": False, "error": str(exc)}, status=400)
                        return
                    if player.role == "SUBJECT":
                        server._subject_ids.add(player_id)
                    zone = ZONE_PROFILES[e.nodes[player.node_id].zone]["name"]
                    self._send_json({"ok": True, "player_id": player_id,
                                     "role": player.role, "node_id": player.node_id,
                                     "zone": zone,
                                     "message": f"Welcome, {name}. You are a {player.role.lower().replace('_', ' ')} starting in {zone}."})
                elif self.path == "/api/leave":
                    ok = e.remove_player(body.get("player_id") or "")
                    self._send_json({"ok": ok})
                elif self.path == "/api/action":
                    accepted, status = e.queue_action({
                        "player_id": body.get("player_id"),
                        "action": body.get("action"),
                        "payload": body.get("payload") or {},
                    })
                    action = body.get("action") or ""
                    if accepted:
                        msg = (f"{ACTION_DESCRIPTIONS.get(action, action)} "
                               f"{plain_status(status)}")
                    else:
                        msg = plain_status(status)
                    self._send_json({"ok": accepted, "status": status,
                                     "message": msg})
                elif self.path == "/api/step":
                    # Manual ticks must not start the exercise: in SETUP
                    # the clock only moves via Start, and in ENDED it
                    # does not move at all. (Engine step() still advances
                    # from SETUP for the MCP / operating-sim path, which
                    # drives the clock itself — that path is untouched.)
                    if e.phase == "SETUP":
                        self._send_json({"ok": False, "error": "Press Start first — the exercise is still in setup."}, status=400)
                        return
                    if e.phase == "ENDED":
                        self._send_json({"ok": False, "error": "Exercise has ended. Reset it to start again."}, status=400)
                        return
                    ticks = body.get("ticks", 1)
                    if isinstance(ticks, bool) or not isinstance(ticks, int) or ticks < 1 or ticks > 100:
                        self._send_json({"ok": False, "error": "ticks must be 1-100"}, status=400)
                        return
                    last = {}
                    for _ in range(ticks):
                        last = e.step()
                    server._drain_events()
                    self._send_json({"ok": True, "tick": e.tick,
                                     "entropy": last.get("entropy"),
                                     "events": last.get("delta", {}).get("events", [])})
                elif self.path == "/api/lifecycle":
                    action = body.get("action")
                    fn = {"start": e.start, "pause": e.pause,
                          "resume": e.resume}.get(action)
                    if action == "end":
                        result = e.end(body.get("reason") or "ended by instructor")
                    elif fn is None:
                        self._send_json({"ok": False, "error": "action must be start, pause, resume or end"}, status=400)
                        return
                    else:
                        result = fn()
                    server._drain_events()
                    self._send_json({**result, "tick": e.tick, "phase": e.phase})
                elif self.path == "/api/scenario":
                    try:
                        result = e.reset(seed=body.get("seed"),
                                         subject_profile=body.get("subject_profile"),
                                         pod=body.get("pod"))
                    except (ValueError, TypeError) as exc:
                        self._send_json({"ok": False, "error": str(exc)}, status=400)
                        return
                    server.messages = []
                    server._seen_events = 0
                    self._send_json({**result, "tick": e.tick})
                elif self.path == "/api/autotick":
                    server.auto_tick = bool(body.get("enabled", True))
                    self._send_json({"ok": True, "auto_tick": server.auto_tick})
                else:
                    self._send_json({"error": "not found"}, status=404)

    return Handler


def run_server(engine: EntrofieldCoreEngine, host: str = "0.0.0.0", port: int = 8765):
    play = PlayServer(engine)
    httpd = ThreadingHTTPServer((host, port), make_handler(play))
    import socket
    try:
        lan = socket.gethostbyname(socket.gethostname())
    except Exception:
        lan = "your-computer"
    print(f"[ENTROFIELD-PLAY] Dashboard at http://localhost:{port}/")
    print(f"[ENTROFIELD-PLAY] Phones on the same Wi-Fi: http://{lan}:{port}/")
    print("[ENTROFIELD-PLAY] Training only — not for live incidents.")
    print("[ENTROFIELD-PLAY] Press Ctrl-C to stop.")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n[ENTROFIELD-PLAY] Stopped.")
        play._stop.set()


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="ENTROFIELD local play dashboard server.")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--subject-profile", default="stationary",
                        choices=["stationary", "sheltering", "wandering", "evasive"])
    parser.add_argument("--pod", type=float, default=0.50)
    args = parser.parse_args()
    engine = EntrofieldCoreEngine(seed=args.seed, subject_profile=args.subject_profile,
                                  pod=args.pod)
    run_server(engine, host=args.host, port=args.port)
