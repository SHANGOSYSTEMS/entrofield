# Security — ENTROFIELD

**Publisher:** AVERIIC SYSTEMS (averiicsystemshub)
**Contact for security reports:** averiicsystems@gmail.com

## Deployment model and trust boundary

ENTROFIELD v1.2.0 is a local training simulator, not a hosted service.

- The MCP server runs over **stdio**: a child process of the user's own
  MCP client, on the user's own machine. Per the MCP authorization
  specification, stdio servers do not use the OAuth flow; credentials
  are taken from the environment.
- The play dashboard binds to the local network (same Wi-Fi) only. It
  is not internet-hosted.

## Authentication

Authentication is implemented and detectable in the MCP server code:

- **Operator token (optional):** set the `ENTROFIELD_AUTH_TOKEN`
  environment variable before launching the server. Privileged tools
  then accept an `auth_token` argument, verified in constant time with
  `hmac.compare_digest` against that environment value. Tokens are
  never logged or stored.
- When `ENTROFIELD_AUTH_TOKEN` is not set, privileged tools fall back
  to session authorization (below). Anonymous callers cannot invoke
  privileged tools in either mode.

## Authorization (C2B model)

ENTROFIELD applies the C2B authorization distinction —
connectivity is not authorization — per tool call:
`F = LV ∧ LC ∧ (τ_r > 0) ∧ Q_b`, fail-closed.

- **LV — identity validation:** `entrofield_join` registers a
  participant and issues a server-generated `session_token`
  (`secrets.token_urlsafe`) bound to that `player_id` and role. Later
  `entrofield_execute_action` calls for an MCP-joined player must
  present that player's `session_token`.
- **LC — context validation:** the engine enforces role-per-action
  rules, exercise phase (SETUP / RUNNING / PAUSED / ENDED), cooldowns
  and cordon state at action resolution time. Privileged tools
  (`entrofield_lifecycle`, `entrofield_scenario`) additionally require
  the SEARCH_MANAGER role at the MCP layer.
- **TTL — temporal validity:** node lock leases from
  `entrofield_node_checkin` expire by tick count (1–3600 ticks,
  default 30); expired leases are released automatically.
- **QUELL — continuous enforcement / revocation:** ending the exercise
  or resetting the scenario revokes every issued session token
  immediately; prior tokens cannot be reused afterwards.

## Network surface

The core (`entrofield.py`) imports no socket, HTTP-client, or
URL-opening modules and makes no outbound network calls; a regression
test enforces this. Host strings observed in the dashboard bundle
(`reactjs.org`, `www.w3.org`) are static library strings, not called
endpoints.

## Scope limits

Training only. Not for live incidents, not validated, not operational.
See README.md.
