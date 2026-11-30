#!/bin/sh
# Build the dashboard bundle from the React JSX source.
# Needs Node + npm once (npm install). The built bundle is plain JS,
# so the dashboard then runs with only Python + a browser.
#   ./build.sh
#   python3 ../../server.py --port 8765   (from web/play, or use entrofield.py --serve)
set -e
cd "$(dirname "$0")"
if [ ! -d node_modules ]; then
  npm install --no-audit --no-fund
fi
npx esbuild EntrofieldDashboard.jsx --bundle --minify --jsx=automatic --outfile=dashboard.bundle.js
ls -la dashboard.bundle.js
