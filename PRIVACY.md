# Privacy Policy — ENTROFIELD

**Publisher:** AVERIIC SYSTEMS (averiicsystemshub)
**Author:** Jonathan M. M. Kayomba
**Contact:** averiicsystems@gmail.com
**Effective:** 6 December 2026 — ENTROFIELD v1.2.1

## Summary

ENTROFIELD collects no personal data. It has no telemetry, no analytics,
no accounts, no advertising, and no third-party data sharing.

## What the software processes

ENTROFIELD is a local search-and-rescue training simulator. It runs in
two local modes:

1. **MCP server over stdio** (`python3 entrofield.py --mcp-stdio`): a
   process launched by the user's own MCP client on the user's own
   machine. It processes only the tool-call arguments the client sends
   (player identifiers chosen by the caller, role names, action names,
   node identifiers) and holds the resulting simulation state in memory
   for the life of the process.
2. **Local play dashboard** (`python3 entrofield.py --serve`): a server
   bound to the local network for the duration of a training session.
   It processes the same caller-chosen player identifiers and actions.
   HTTP request logging is disabled in the server code; client IP
   addresses are not logged or stored.

## What is collected, stored, or transmitted

- **Collected:** nothing. No personal data is collected by the
  publisher, locally or remotely.
- **Stored:** nothing is written to disk by the core simulator.
  Simulation state exists in process memory only and is discarded when
  the process exits.
- **Transmitted:** nothing. The core makes no outbound network calls
  and contacts no external hosts. The dashboard bundle contains static
  strings from the React library (`reactjs.org` in error-message text
  and the `www.w3.org` SVG namespace identifier); these are literal
  strings in a locally served file, not network endpoints, and no
  request is ever made to them.
- **Cookies / tracking:** none.
- **Telemetry:** none. There is no phone-home, crash reporting, or
  usage reporting of any kind.

## Data retention

There is no data retention, because there is no data collection. Any
in-memory session state (including session tokens issued during a
session) ceases to exist when the process ends.

## Children

ENTROFIELD is a training tool for search-and-rescue volunteers and
instructors. It does not target children and collects no data from any
user, of any age.

## Changes

Changes to this policy will be published in this file in the project
repository: https://github.com/averiicsystemshub/ENTROFIELD
