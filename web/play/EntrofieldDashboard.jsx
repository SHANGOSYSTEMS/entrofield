/* Entrofield play dashboard — React component.
 *
 * Serious, clear, full-depth training tool. Not a game and not a joke:
 * the full search-theory model is preserved and shown — POA, POD,
 * POS, the Cooper update, roles, actions, cooldowns and tick logic.
 * Intuitive here means clear navigation, clear labels and clear
 * feedback, so anybody can pick it up and use it.
 *
 * Training only. Not for live incidents, not validated, not operational.
 * The subject's node is never sent to this dashboard. It is revealed
 * only in the debrief, after the exercise has ended.
 *
 * Data comes from the local play server (server.py) over the same
 * origin: /api/topology, /api/state, /api/join, /api/action,
 * /api/step, /api/lifecycle, /api/scenario, /api/autotick, /api/debrief.
 * No external assets, no CDN, no tracking.
 */
import React, { useState, useEffect, useRef, useCallback } from "react";
import { createRoot } from "react-dom/client";

const ZONE_NAMES = {
  Z1: "Urban Centre", Z2: "Commercial District", Z3: "Residential Sector",
  Z4: "Industrial / Chokepoint", Z5: "Transit Spine", Z6: "Peripheral Sector",
  UG: "Subterranean Network",
};
const ZONE_COLOURS = {
  Z1: "#5b7fa6", Z2: "#7a9a5b", Z3: "#a67c5b", Z4: "#8a5ba6",
  Z5: "#5ba6a0", Z6: "#a6a05b", UG: "#6b6b7a",
};
const ROLE_INFO = {
  SEARCHER: { label: "Searcher", desc: "Search team. You move, sweep and cordon." },
  SEARCH_MANAGER: { label: "Search manager", desc: "You direct the search. You sweep and cordon." },
  SUBJECT: { label: "Subject", desc: "The missing person. You shelter and commit to a place." },
  ASSESSOR: { label: "Assessor", desc: "You watch and debrief. You cannot move, sweep or cordon." },
};
const SCAN_RADIUS = 180;

async function api(path, body) {
  const res = await fetch(path, {
    method: body ? "POST" : "GET",
    headers: { "Content-Type": "application/json" },
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `Request failed (${res.status})`);
  return data;
}

/* POA heatmap colour: pale yellow -> amber -> deep red, by share of the
 * highest POA currently on the map. */
function poaColour(p, maxP) {
  if (!maxP || p <= 0) return "#e8e4da";
  const t = Math.min(1, p / maxP);
  const r = Math.round(232 + (178 - 232) * t);
  const g = Math.round(228 + (34 - 228) * t);
  const b = Math.round(218 + (34 - 218) * t);
  return `rgb(${r},${g},${b})`;
}

export function EntrofieldDashboard() {
  const [topology, setTopology] = useState(null);
  const [state, setState] = useState(null);
  const [error, setError] = useState("");
  const [name, setName] = useState("");
  const [role, setRole] = useState("");
  const [playerId, setPlayerId] = useState(() => sessionStorage.getItem("entrofield_player_id") || "");
  const [myNode, setMyNode] = useState(() => sessionStorage.getItem("entrofield_node_id") || "");
  const [selected, setSelected] = useState(null);
  const [tab, setTab] = useState("map");
  const [layer, setLayer] = useState("ALL");
  const [showHeat, setShowHeat] = useState(true);
  const [showEdges, setShowEdges] = useState(true);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [debrief, setDebrief] = useState(null);
  const [scenario, setScenario] = useState({ seed: 42, subject_profile: "stationary", pod: 0.5 });
  const [showReset, setShowReset] = useState(false);
  const canvasRef = useRef(null);
  const wrapRef = useRef(null);
  // The 800ms poll interval captures the first refresh() in its
  // closure, so the joined player id is read through a ref here —
  // otherwise a stale closure would never notice a reset.
  const playerIdRef = useRef(playerId);
  useEffect(() => { playerIdRef.current = playerId; }, [playerId]);

  const me = state ? state.players.find((p) => p.player_id === playerId) : null;

  const refresh = useCallback(async () => {
    try {
      const s = await api("/api/state");
      setState(s);
      setError("");
      // A scenario reset clears every player server-side. If our
      // player id is gone, we are no longer joined: drop the stale
      // session and send the user back to the join screen instead
      // of leaving every action failing as "not registered".
      const mine = playerIdRef.current;
      if (mine && !s.players.some((p) => p.player_id === mine)) {
        setPlayerId("");
        setMyNode("");
        sessionStorage.removeItem("entrofield_player_id");
        sessionStorage.removeItem("entrofield_node_id");
        setSelected(null);
        setNotice("Exercise was reset. Join again.");
      }
      if (s.phase === "ENDED" && !debrief) {
        api("/api/debrief").then(setDebrief).catch(() => {});
      }
      if (s.phase !== "ENDED") setDebrief(null);
    } catch (e) {
      setError("Cannot reach the play server. Is it still running?");
    }
  }, [debrief]);

  useEffect(() => {
    api("/api/topology").then(setTopology).catch(() => setError("Cannot load the map."));
    refresh();
    const id = setInterval(refresh, 800);
    return () => clearInterval(id);
  }, []);

  useEffect(() => { refresh(); }, [refresh]);

  /* --- map drawing ------------------------------------------------ */
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas || !topology || !state) return;
    const ctx = canvas.getContext("2d");
    const dpr = window.devicePixelRatio || 1;
    const w = wrapRef.current ? wrapRef.current.clientWidth : 900;
    const h = Math.max(420, Math.min(640, Math.round(w * 0.58)));
    canvas.width = w * dpr; canvas.height = h * dpr;
    canvas.style.width = w + "px"; canvas.style.height = h + "px";
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);
    ctx.fillStyle = "#f7f5ef"; ctx.fillRect(0, 0, w, h);
    const sx = (x) => 20 + ((x - 60) / (1940 - 60)) * (w - 40);
    const sy = (y) => 16 + ((y - 80) / (1140 - 80)) * (h - 32);
    const nodes = topology.nodes.filter((n) => layer === "ALL" || n.layer === layer);
    const shown = new Set(nodes.map((n) => n.id));
    const maxP = Math.max(0.0001, ...Object.values(state.poa || {}));
    const locked = new Set((state.locked || []).map((l) => l.id));
    if (showEdges) {
      ctx.strokeStyle = "rgba(90, 90, 90, 0.25)";
      ctx.lineWidth = 1;
      for (const n of nodes) {
        for (const a of n.adjacency) {
          if (!shown.has(a) || n.id >= a) continue;
          const m = topology.nodes.find((x) => x.id === a);
          if (!m) continue;
          ctx.beginPath(); ctx.moveTo(sx(n.x), sy(n.y)); ctx.lineTo(sx(m.x), sy(m.y)); ctx.stroke();
        }
      }
    }
    for (const n of nodes) {
      const p = (state.poa || {})[n.id] || 0;
      ctx.beginPath();
      ctx.arc(sx(n.x), sy(n.y), showHeat ? 3 + Math.min(7, (p / maxP) * 7) : 4, 0, Math.PI * 2);
      ctx.fillStyle = showHeat ? poaColour(p, maxP) : ZONE_COLOURS[n.zone];
      ctx.fill();
      if (locked.has(n.id)) {
        ctx.lineWidth = 2; ctx.strokeStyle = "#111"; ctx.stroke();
      }
      if (selected === n.id) {
        ctx.lineWidth = 3; ctx.strokeStyle = "#0b5fff"; ctx.stroke();
      }
    }
    // Players: you are a blue ring, others are dark dots.
    for (const p of state.players || []) {
      const n = topology.nodes.find((x) => x.id === p.node_id);
      if (!n || !shown.has(n.id)) continue;
      ctx.beginPath(); ctx.arc(sx(n.x), sy(n.y), 10, 0, Math.PI * 2);
      ctx.lineWidth = 3;
      ctx.strokeStyle = p.player_id === playerId ? "#0b5fff" : "#222";
      ctx.stroke();
      ctx.fillStyle = p.player_id === playerId ? "#0b5fff" : "#222";
      ctx.font = "bold 9px sans-serif"; ctx.textAlign = "center"; ctx.textBaseline = "middle";
      ctx.fillText(p.role === "SUBJECT" ? "?" : p.role.slice(0, 1), sx(n.x), sy(n.y) - 16);
    }
    // Zone labels.
    ctx.fillStyle = "rgba(40,40,40,0.75)"; ctx.font = "12px sans-serif"; ctx.textAlign = "left";
    const labels = { Z1: [520, 600], Z2: [300, 290], Z3: [380, 900], Z4: [820, 330], Z5: [740, 630], Z6: [890, 940] };
    for (const [z, [x, y]] of Object.entries(labels)) {
      if (layer === "UNDERGROUND") continue;
      ctx.fillText(`${z} · ${ZONE_NAMES[z]}`, sx(x) - 30, sy(y) - 24);
    }
    if (layer !== "SURFACE") {
      ctx.fillText("UG · Subterranean Network", sx(1575) - 60, sy(610) - 60);
    }
  }, [topology, state, selected, layer, showHeat, showEdges, playerId]);

  const onCanvasClick = (e) => {
    if (!topology || !canvasRef.current) return;
    const rect = canvasRef.current.getBoundingClientRect();
    const mx = e.clientX - rect.left, my = e.clientY - rect.top;
    const w = rect.width, h = rect.height;
    const sx = (x) => 20 + ((x - 60) / (1940 - 60)) * (w - 40);
    const sy = (y) => 16 + ((y - 80) / (1140 - 80)) * (h - 32);
    let best = null, bestD = 22;
    for (const n of topology.nodes) {
      if (layer !== "ALL" && n.layer !== layer) continue;
      const d = Math.hypot(sx(n.x) - mx, sy(n.y) - my);
      if (d < bestD) { bestD = d; best = n.id; }
    }
    if (best) setSelected(best);
  };

  const doAction = async (action, target) => {
    if (!playerId) { setNotice("Join first: pick a name and a role."); return; }
    setBusy(true);
    try {
      const payload = {};
      if (target) payload.target_node_id = target;
      if (action === "CORDON") payload.ttl_ticks = 10;
      const res = await api("/api/action", { player_id: playerId, action, payload });
      setNotice(res.message);
      await refresh();
    } catch (e) {
      setNotice(e.message);
    } finally { setBusy(false); }
  };

  const LIFECYCLE_PAST = { start: "started", pause: "paused", resume: "resumed", end: "ended" };
  const doLifecycle = async (action, reason) => {
    setBusy(true);
    try {
      const res = await api("/api/lifecycle", { action, reason });
      setNotice(res.ok ? `Exercise ${LIFECYCLE_PAST[action] || action}.` : res.error);
      await refresh();
    } catch (e) { setNotice(e.message); } finally { setBusy(false); }
  };

  const join = async () => {
    if (!name.trim() || !role) { setNotice("Pick a name and a role first."); return; }
    setBusy(true);
    try {
      const res = await api("/api/join", { name: name.trim(), role });
      setPlayerId(res.player_id);
      setMyNode(res.node_id);
      sessionStorage.setItem("entrofield_player_id", res.player_id);
      sessionStorage.setItem("entrofield_node_id", res.node_id);
      setSelected(res.node_id);
      setNotice(res.message);
      await refresh();
    } catch (e) { setNotice(e.message); } finally { setBusy(false); }
  };

  const leave = async () => {
    if (playerId) await api("/api/leave", { player_id: playerId }).catch(() => {});
    setPlayerId(""); setMyNode("");
    sessionStorage.removeItem("entrofield_player_id");
    sessionStorage.removeItem("entrofield_node_id");
    setNotice("You left the exercise.");
    await refresh();
  };

  const resetScenario = async () => {
    setBusy(true);
    try {
      await api("/api/scenario", scenario);
      // A reset clears every player server-side, including us.
      // Drop the stale session now so the join screen returns
      // instead of the next action failing as "not registered".
      setPlayerId(""); setMyNode("");
      sessionStorage.removeItem("entrofield_player_id");
      sessionStorage.removeItem("entrofield_node_id");
      setDebrief(null); setSelected(null);
      setNotice(`New exercise: seed ${scenario.seed}, subject ${scenario.subject_profile}, POD ${scenario.pod}. Press Start, then join again.`);
      await refresh();
    } catch (e) { setNotice(e.message); } finally { setBusy(false); setShowReset(false); }
  };

  const selectedNode = selected && topology ? topology.nodes.find((n) => n.id === selected) : null;
  const myCooldowns = me ? me.cooldowns || {} : {};
  const isAdjacent = selectedNode && me && topology
    ? (topology.nodes.find((n) => n.id === me.node_id) || { adjacency: [] }).adjacency.includes(selected)
    : false;
  const canSweep = me && ["SEARCHER", "SEARCH_MANAGER"].includes(me.role);
  const canMove = me && ["SEARCHER", "SEARCH_MANAGER", "SUBJECT"].includes(me.role);
  const poaOf = (id) => (state && state.poa ? state.poa[id] || 0 : 0);

  return (
    <div style={{ fontFamily: "system-ui, -apple-system, sans-serif", maxWidth: 1020, margin: "0 auto", padding: 12, color: "#1a1a1a", background: "#fff" }}>
      <div style={{ background: "#7a1f1f", color: "#fff", padding: "10px 14px", borderRadius: 8, fontWeight: 700 }}>
        TRAINING ONLY — not for live incidents · not validated · not operational
      </div>
      <h1 style={{ margin: "12px 0 2px" }}>Entrofield — play dashboard</h1>
      <p style={{ margin: "0 0 12px", color: "#444" }}>
        Search-theory training on a 320-node map. Find the missing person by searching where the
        probability is highest. The subject's location is never shown — only the probability field.
      </p>
      {error && <p style={{ background: "#fde8e8", padding: 10, borderRadius: 6 }}>{error}</p>}

      {!playerId ? (
        <section style={{ border: "1px solid #ccc", borderRadius: 8, padding: 16 }}>
          <h2 style={{ marginTop: 0 }}>Join the exercise</h2>
          <label>Your name<br />
            <input value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. Alex"
              style={{ fontSize: 16, padding: 10, width: "100%", maxWidth: 320, marginTop: 4 }} />
          </label>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))", gap: 10, marginTop: 14 }}>
            {Object.entries(ROLE_INFO).map(([key, info]) => (
              <button key={key} onClick={() => setRole(key)}
                style={{ textAlign: "left", padding: 12, minHeight: 88, fontSize: 15,
                  border: role === key ? "3px solid #0b5fff" : "1px solid #999",
                  background: role === key ? "#e8f0ff" : "#fff", borderRadius: 8, cursor: "pointer" }}>
                <strong>{info.label}</strong><br />{info.desc}
              </button>
            ))}
          </div>
          <button onClick={join} disabled={busy}
            style={{ marginTop: 14, fontSize: 17, padding: "12px 22px", background: "#0b5fff", color: "#fff", border: "none", borderRadius: 8, cursor: "pointer" }}>
            Join
          </button>
          {notice && <p>{notice}</p>}
        </section>
      ) : (
        <>
          <div style={{ display: "flex", flexWrap: "wrap", gap: 8, alignItems: "center", marginBottom: 10 }}>
            <strong>You: {name} · {ROLE_INFO[me?.role]?.label || role}</strong>
            <span>at {me?.node_id || myNode}</span>
            <button onClick={leave} style={{ padding: "8px 12px" }}>Leave</button>
            <span style={{ marginLeft: "auto" }}>
              Tick <strong>{state?.tick ?? "—"}</strong> · {state?.phase} · Entropy {state?.entropy ?? "—"} bits
              {state?.found ? " · FOUND" : ""}
            </span>
          </div>

          <div style={{ display: "flex", flexWrap: "wrap", gap: 8, marginBottom: 12 }}>
            <button onClick={() => doLifecycle("start")} disabled={busy || state?.phase === "RUNNING"}
              style={{ fontSize: 16, padding: "12px 18px", background: "#1e7a34", color: "#fff", border: "none", borderRadius: 8 }}>▶ Start</button>
            <button onClick={() => doLifecycle("pause")} disabled={busy || state?.phase !== "RUNNING"}
              style={{ fontSize: 16, padding: "12px 18px", borderRadius: 8 }}>⏸ Pause</button>
            <button onClick={() => doLifecycle("resume")} disabled={busy || state?.phase !== "PAUSED"}
              style={{ fontSize: 16, padding: "12px 18px", borderRadius: 8 }}>▶ Resume</button>
            <button onClick={() => api("/api/step", { ticks: 1 }).then(refresh).catch((e) => setNotice(e.message))}
              disabled={busy || state?.phase === "ENDED" || state?.phase === "SETUP"}
              style={{ fontSize: 16, padding: "12px 18px", borderRadius: 8 }}>+1 tick</button>
            <button onClick={() => doLifecycle("end", "ended by instructor")} disabled={busy || state?.phase === "ENDED"}
              style={{ fontSize: 16, padding: "12px 18px", background: "#7a1f1f", color: "#fff", border: "none", borderRadius: 8 }}>■ End</button>
            <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 15 }}>
              <input type="checkbox" checked={!!state?.auto_tick}
                onChange={(e) => api("/api/autotick", { enabled: e.target.checked }).then(refresh).catch((err) => setNotice(err.message))} />
              Auto-tick (1 per second)
            </label>
            <button onClick={() => setShowReset(!showReset)} style={{ fontSize: 15, padding: "12px 14px", borderRadius: 8 }}>
              New exercise…
            </button>
          </div>

          {showReset && (
            <div style={{ border: "1px solid #999", borderRadius: 8, padding: 12, marginBottom: 12 }}>
              <strong>New exercise (scenario)</strong>
              <div style={{ display: "flex", flexWrap: "wrap", gap: 14, marginTop: 8 }}>
                <label>Seed <input type="number" value={scenario.seed}
                  onChange={(e) => setScenario({ ...scenario, seed: parseInt(e.target.value || "42", 10) })}
                  style={{ width: 90, fontSize: 15, padding: 6 }} /></label>
                <label>Subject behaviour{" "}
                  <select value={scenario.subject_profile}
                    onChange={(e) => setScenario({ ...scenario, subject_profile: e.target.value })}
                    style={{ fontSize: 15, padding: 6 }}>
                    <option value="stationary">Stationary — stays where found</option>
                    <option value="sheltering">Sheltering — moves to cover, then stays</option>
                    <option value="wandering">Wandering — moves at random</option>
                    <option value="evasive">Evasive — moves away from searchers (training stressor)</option>
                  </select></label>
                <label>POD (detection chance){" "}
                  <input type="number" min="0.05" max="1" step="0.05" value={scenario.pod}
                    onChange={(e) => setScenario({ ...scenario, pod: parseFloat(e.target.value) })}
                    style={{ width: 80, fontSize: 15, padding: 6 }} />
                  <span style={{ color: "#555" }}> training default 0.50, not a validated figure</span></label>
              </div>
              <button onClick={resetScenario} disabled={busy}
                style={{ marginTop: 10, fontSize: 15, padding: "10px 16px", background: "#0b5fff", color: "#fff", border: "none", borderRadius: 8 }}>
                Reset with this scenario
              </button>
            </div>
          )}

          {state?.found && (
            <div style={{ background: "#e6f4ea", border: "2px solid #1e7a34", borderRadius: 8, padding: 12, marginBottom: 12 }}>
              <strong>Found.</strong> The subject was found at tick {state.tick}. The exercise has ended.
              {debrief && <span> Debrief: {debrief.sweeps} sweeps, {debrief.relocations} moves, {debrief.cordons} cordons. Subject was at {debrief.subject_node}.</span>}
            </div>
          )}

          <div style={{ display: "flex", gap: 6, marginBottom: 10 }} role="tablist">
            {[["map", "Map"], ["search", "Search — POA · POD · POS"], ["guide", "How this works"]].map(([id, label]) => (
              <button key={id} role="tab" onClick={() => setTab(id)}
                style={{ fontSize: 15, padding: "10px 14px", borderRadius: 8,
                  background: tab === id ? "#1a1a1a" : "#eee", color: tab === id ? "#fff" : "#1a1a1a",
                  border: "none", cursor: "pointer" }}>{label}</button>
            ))}
          </div>

          {tab === "map" && (
            <section>
              <div style={{ display: "flex", flexWrap: "wrap", gap: 14, alignItems: "center", marginBottom: 8, fontSize: 15 }}>
                <span>Layer:{" "}
                  <select value={layer} onChange={(e) => setLayer(e.target.value)} style={{ fontSize: 15, padding: 6 }}>
                    <option value="ALL">All layers</option>
                    <option value="SURFACE">Surface only</option>
                    <option value="UNDERGROUND">Underground only</option>
                  </select></span>
                <label><input type="checkbox" checked={showHeat} onChange={(e) => setShowHeat(e.target.checked)} /> Probability heatmap</label>
                <label><input type="checkbox" checked={showEdges} onChange={(e) => setShowEdges(e.target.checked)} /> Show paths</label>
                <span style={{ color: "#555" }}>Tap a dot to select it. Redder = more likely. Black ring = cordoned.</span>
              </div>
              <div ref={wrapRef}><canvas ref={canvasRef} onClick={onCanvasClick}
                style={{ width: "100%", border: "1px solid #bbb", borderRadius: 8, touchAction: "manipulation" }} /></div>

              <div style={{ border: "1px solid #ccc", borderRadius: 8, padding: 12, marginTop: 10 }}>
                {selectedNode ? (
                  <>
                    <strong>{selectedNode.id}</strong> · {ZONE_NAMES[selectedNode.zone]} · {selectedNode.layer.toLowerCase()} ·{" "}
                    POA {(poaOf(selected) * 100).toFixed(2)}% · POS {(poaOf(selected) * (state?.pod ?? 0.5) * 100).toFixed(2)}% ·{" "}
                    {(topology.nodes.find((n) => n.id === selected)?.adjacency.length || 0)} neighbouring areas
                    <div style={{ display: "flex", flexWrap: "wrap", gap: 8, marginTop: 10 }}>
                      <button onClick={() => doAction("SWEEP", selected)} disabled={busy || !canSweep || state?.phase !== "RUNNING"}
                        style={{ fontSize: 17, padding: "14px 20px", minHeight: 52, background: "#0b5fff", color: "#fff", border: "none", borderRadius: 8 }}>
                        🔍 Sweep here {myCooldowns.SWEEP ? `(ready in ${myCooldowns.SWEEP} ticks)` : ""}</button>
                      <button onClick={() => doAction("RELOCATE", selected)}
                        disabled={busy || !canMove || !isAdjacent || selected === me?.node_id || state?.phase !== "RUNNING"}
                        style={{ fontSize: 17, padding: "14px 20px", minHeight: 52, borderRadius: 8 }}>
                        🚶 Move here</button>
                      <button onClick={() => doAction("CORDON", selected)} disabled={busy || !canSweep || state?.phase !== "RUNNING"}
                        style={{ fontSize: 17, padding: "14px 20px", minHeight: 52, borderRadius: 8 }}>
                        🚧 Cordon here (10 ticks) {myCooldowns.CORDON ? `(ready in ${myCooldowns.CORDON} ticks)` : ""}</button>
                      {me?.role === "SUBJECT" && (
                        <>
                          <button onClick={() => doAction("SHELTER")} disabled={busy || state?.phase !== "RUNNING"}
                            style={{ fontSize: 17, padding: "14px 20px", minHeight: 52, borderRadius: 8 }}>
                            Shelter here {myCooldowns.SHELTER ? `(ready in ${myCooldowns.SHELTER} ticks)` : ""}</button>
                          <button onClick={() => doAction("COMMIT_LOCATION")} disabled={busy || state?.phase !== "RUNNING"}
                            style={{ fontSize: 17, padding: "14px 20px", minHeight: 52, borderRadius: 8 }}>
                            Commit here {myCooldowns.COMMIT_LOCATION ? `(ready in ${myCooldowns.COMMIT_LOCATION} ticks)` : ""}</button>
                        </>
                      )}
                    </div>
                    <p style={{ color: "#555", margin: "8px 0 0" }}>
                      {!canSweep && me ? "Your role cannot sweep or cordon. " : ""}
                      {me && !isAdjacent && selected !== me.node_id ? "Move here is off: you can only move to an area next to where you are. " : ""}
                      {selected === me?.node_id ? "You are here. " : ""}
                      A sweep searches this area. It does not clear the probability to zero — it reduces it by the Cooper rule, POA × (1 − POD).
                    </p>
                  </>
                ) : <p style={{ margin: 0 }}>Tap a dot on the map to select an area, then sweep, move or cordon it.</p>}
              </div>
            </section>
          )}

          {tab === "search" && state && (
            <section>
              <h2 style={{ marginTop: 0 }}>Where to search next — POS = POA × POD</h2>
              <p>
                POS (probability of success) is POA times POD. Search the highest POS first.
                POD is currently <strong>{state.pod.toFixed(2)}</strong> — a training default, not a
                validated detection figure. After a sweep that finds nothing, POA in that area is
                updated by the Cooper rule: POA<sub>new</sub> = POA<sub>old</sub> × (1 − POD).
              </p>
              <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 15 }}>
                <thead><tr style={{ textAlign: "left", borderBottom: "2px solid #999" }}>
                  <th style={{ padding: 6 }}>Area</th><th>Zone</th><th>POA</th><th>POS</th><th></th>
                </tr></thead>
                <tbody>
                  {state.top_pos.map((row) => (
                    <tr key={row.id} style={{ borderBottom: "1px solid #ddd" }}>
                      <td style={{ padding: 6 }}><button onClick={() => { setSelected(row.id); setTab("map"); }}
                        style={{ fontSize: 14, padding: "6px 10px" }}>{row.id}</button></td>
                      <td>{ZONE_NAMES[row.zone]}</td>
                      <td>{(row.poa * 100).toFixed(2)}%</td>
                      <td><strong>{(row.pos * 100).toFixed(2)}%</strong></td>
                      <td><span style={{ display: "inline-block", height: 10, width: Math.max(4, row.pos * 4000), background: "#c22" }} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <p style={{ color: "#555" }}>
                Tick {state.tick} · Entropy {state.entropy} bits (secondary readout only — task by POS, not by entropy) ·
                Subject profile: {state.subject_profile} · Scan radius {SCAN_RADIUS} · Cordon 10 ticks ·
                Sweep cooldown 4 ticks · Cordon cooldown 8 ticks.
              </p>
              <h3>Players in this exercise</h3>
              <ul>{state.players.map((p) => (
                <li key={p.player_id}>{p.player_id} — {ROLE_INFO[p.role]?.label || p.role}
                  {p.role === "SUBJECT" ? " — location hidden until the debrief" : ` at ${p.node_id}`}
                  {p.hidden ? " (sheltering)" : ""}</li>))}</ul>
            </section>
          )}

          {tab === "guide" && (
            <section style={{ lineHeight: 1.55 }}>
              <h2 style={{ marginTop: 0 }}>How this works</h2>
              <p><strong>The idea.</strong> Somewhere on this map is a missing person. You cannot see them.
                You can see the probability field: POA, the probability the subject is in each area. Search where
                the probability is highest, and the field narrows as you sweep and cordon areas.</p>
              <p><strong>POA</strong> — probability of area. The chance the subject is in a given area. All POA values add to 100%.</p>
              <p><strong>POD</strong> — probability of detection. The chance you find the subject if they are in the area you sweep. Default 0.50. A training default, not a validated figure.</p>
              <p><strong>POS</strong> — probability of success. POS = POA × POD. This is what you task by: search the highest POS first.</p>
              <p><strong>Cooper update.</strong> After a sweep that finds nothing, POA in the swept area becomes POA × (1 − POD). A sweep makes an area less likely; it never proves the subject is not there.</p>
              <p><strong>Finding them.</strong> If a sweep covers the subject's area, there is a POD chance it finds them. Walking onto their exact area also finds them. The exercise ends when they are found.</p>
              <p><strong>Cooldowns.</strong> Sweep: ready again after 4 ticks. Cordon: after 8 ticks. Move: no cooldown, but only to a neighbouring area, and never through a cordon. A cordon lasts 10 ticks.</p>
              <p><strong>The subject.</strong> Stationary stays put. Sheltering moves to cover, then stays. Wandering moves at random. Evasive moves away from searchers — a training stressor, not typical lost-person behaviour.</p>
              <p><strong>Limits, stated plainly.</strong> The map is synthetic, not real terrain. POD 0.50 is a training default. Entropy is a pacing readout, not a tasking method. This is training only — not for live incidents, not validated, not operational.</p>
            </section>
          )}

          <section style={{ marginTop: 14 }}>
            <h3 style={{ marginBottom: 6 }}>What just happened</h3>
            {notice && <p style={{ background: "#e8f0ff", padding: "8px 10px", borderRadius: 6 }}>{notice}</p>}
            <ul style={{ maxHeight: 220, overflowY: "auto", border: "1px solid #ddd", borderRadius: 8, padding: "8px 16px", margin: 0 }}>
              {(state?.messages || []).slice().reverse().map((m, i) => <li key={i} style={{ margin: "4px 0" }}>{m}</li>)}
              {(!state?.messages || state.messages.length === 0) && <li>Nothing yet. Press Start, then sweep an area.</li>}
            </ul>
          </section>
        </>
      )}
      <p style={{ color: "#666", fontSize: 13, marginTop: 16 }}>
        Entrofield 1.1.0 local play prototype · 320 nodes · 650 edges · seed {state?.seed ?? 42} ·
        Python standard library only · No account, no data leaves your network.
      </p>
    </div>
  );
}

if (typeof document !== "undefined") {
  const root = document.getElementById("root");
  if (root) createRoot(root).render(<EntrofieldDashboard />);
}
