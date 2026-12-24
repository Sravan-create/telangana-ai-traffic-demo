#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKEND_DIR="$ROOT_DIR/backend"
FRONTEND_DIR="$ROOT_DIR/frontend"
VENV_DIR="$BACKEND_DIR/.venv"

# Locate Python 3.11 (prefer Homebrew Python 3.11 on macOS Apple Silicon)
if [[ -x "/opt/homebrew/bin/python3.11" ]]; then
  PYTHON_BIN="/opt/homebrew/bin/python3.11"
elif command -v python3.11 >/dev/null 2>&1; then
  PYTHON_BIN="$(command -v python3.11)"
else
  PYTHON_BIN="$(command -v python3)"
fi

echo "[ICCC] Using Python: $PYTHON_BIN ($($PYTHON_BIN --version))"

# Create/activate virtual environment & ensure backend dependencies
if [[ ! -d "$VENV_DIR" ]]; then
  echo "[ICCC] Creating backend virtual environment at $VENV_DIR..."
  "$PYTHON_BIN" -m venv "$VENV_DIR"
fi

# shellcheck disable=SC1091
source "$VENV_DIR/bin/activate"

echo "[ICCC] Verifying Python dependencies..."
pip install --upgrade pip >/dev/null 2>&1 || true
pip install -r "$BACKEND_DIR/requirements.txt"

# Export CoreML model for Apple M4 Neural Engine (ANE)
echo "[ICCC] Exporting / verifying CoreML ANE model..."
(cd "$BACKEND_DIR" && python -m app.ml.export_npu)

# Install frontend dependencies if missing
if [[ ! -d "$FRONTEND_DIR/node_modules" ]]; then
  echo "[ICCC] Installing frontend npm dependencies..."
  (cd "$FRONTEND_DIR" && npm install)
fi

BACKEND_PID=""
FRONTEND_PID=""

cleanup() {
  echo ""
  echo "[ICCC] Shutting down Telangana AI Traffic Command Center..."
  if [[ -n "$FRONTEND_PID" ]] && kill -0 "$FRONTEND_PID" 2>/dev/null; then
    kill "$FRONTEND_PID" 2>/dev/null || true
    wait "$FRONTEND_PID" 2>/dev/null || true
  fi
  if [[ -n "$BACKEND_PID" ]] && kill -0 "$BACKEND_PID" 2>/dev/null; then
    kill "$BACKEND_PID" 2>/dev/null || true
    wait "$BACKEND_PID" 2>/dev/null || true
  fi
}

trap cleanup EXIT INT TERM

is_port_listening() {
  local port="$1"
  if command -v lsof >/dev/null 2>&1; then
    lsof -nP -iTCP:"$port" -sTCP:LISTEN >/dev/null 2>&1
  else
    "$VENV_DIR/bin/python" -c "import socket,sys; s=socket.socket(); rc=s.connect_ex(('127.0.0.1', int(sys.argv[1]))); s.close(); sys.exit(0 if rc==0 else 1)" "$port"
  fi
}

pick_free_port() {
  for port in "$@"; do
    if ! is_port_listening "$port"; then
      echo "$port"
      return 0
    fi
  done
  return 1
}

BACKEND_PORT="$(pick_free_port 8000 8010 8011 8012 8013 8014 8015 8016 8017 8018 8019 8020)" || {
  echo "[ICCC] ERROR: No free backend port found (checked 8000, 8010-8020)." >&2
  exit 1
}

FRONTEND_PORT="$(pick_free_port 5173 5174 5175 5176 5177 5178)" || {
  echo "[ICCC] ERROR: No free frontend port found (checked 5173-5178)." >&2
  exit 1
}

export VITE_API_TARGET="http://127.0.0.1:$BACKEND_PORT"
export VITE_WS_TARGET="ws://127.0.0.1:$BACKEND_PORT"

echo "[ICCC] Starting FastAPI backend on http://127.0.0.1:$BACKEND_PORT ..."
(cd "$BACKEND_DIR" && "$VENV_DIR/bin/uvicorn" app.main:app --host 127.0.0.1 --port "$BACKEND_PORT") &
BACKEND_PID=$!

echo "[ICCC] Starting Vite frontend on http://localhost:$FRONTEND_PORT (proxy -> $VITE_API_TARGET) ..."
(cd "$FRONTEND_DIR" && npm run dev -- --port "$FRONTEND_PORT" --strictPort) &
FRONTEND_PID=$!

# Wait for both servers to become responsive before opening browser
for _ in $(seq 1 60); do
  if curl -fsS "http://127.0.0.1:$BACKEND_PORT/api/health" >/dev/null 2>&1 && curl -fsS "http://localhost:$FRONTEND_PORT" >/dev/null 2>&1; then
    break
  fi
  sleep 0.5
done

if command -v open >/dev/null 2>&1; then
  open "http://localhost:$FRONTEND_PORT" >/dev/null 2>&1 || true
fi

echo "[ICCC] Telangana AI Traffic Signal Command Center running at http://localhost:$FRONTEND_PORT (backend: http://127.0.0.1:$BACKEND_PORT)"
wait "$BACKEND_PID" "$FRONTEND_PID"
