#!/usr/bin/env bash
set -e
DIR="$(cd "$(dirname "$0")" && pwd)"
PORT=7247

# Kill any existing instance on this port
lsof -ti tcp:$PORT | xargs kill -9 2>/dev/null || true

cd "$DIR"
source .venv/bin/activate

# Start server in background, redirect logs to bridge.log
python server.py > bridge.log 2>&1 &
SERVER_PID=$!

echo "Bridge starting (pid $SERVER_PID)…"

# Wait for server to be ready (up to 5s)
for i in $(seq 1 10); do
  sleep 0.5
  if curl -s http://localhost:$PORT/ > /dev/null 2>&1; then
    break
  fi
done

open "http://localhost:$PORT"
echo "Opened http://localhost:$PORT"
echo "Logs: $DIR/bridge.log"
echo "Stop: kill $SERVER_PID  (or close this terminal)"

# Keep script alive so the process group stays up when run directly
wait $SERVER_PID
