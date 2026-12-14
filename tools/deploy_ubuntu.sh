#!/usr/bin/env bash
# HIS STT — one-shot setup for a raw Ubuntu 22.04/24.04 x86_64 server (Xeon CPU).
#
# From inside a copy of this project:
#   sudo bash tools/deploy_ubuntu.sh --client-name his-prod
# Or standalone on a bare server (clones the project first):
#   sudo bash deploy_ubuntu.sh --repo-url https://github.com/MasoudAzima/Dictation.git \
#       --app-dir /opt/Dictation --client-name his-prod
# Optional: --host 0.0.0.0 --port 8000 --with-gpu-wheels
#
# Idempotent: safe to re-run. It installs system packages, creates the
# service user + venv, downloads the model once, writes server/.env,
# installs the systemd unit, starts the service and checks /v1/health.
# The model download needs internet once; afterwards the service runs offline
# (HF_HUB_OFFLINE=1 with a local model path). CPU-only by default: no CUDA
# packages are installed unless --with-gpu-wheels is given.
set -euo pipefail

ORIG_ARGS=("$@")
APP_DIR=""
SERVICE_USER="hisstt"
SERVICE_NAME="his-stt"
HOST="0.0.0.0"
PORT="8000"
MODEL="large-v3"
MODEL_CACHE=""
REPO_URL="https://github.com/MasoudAzima/Dictation.git"
REPO_BRANCH=""
SKIP_MODEL_DOWNLOAD=0
SKIP_START=0
WITH_GPU_WHEELS=0
FIREWALL=0
CLIENT_NAME=""

usage() {
  cat <<'EOF'
Usage: sudo bash tools/deploy_ubuntu.sh [options]
  --app-dir DIR        project root (default: this repo, else /opt/Dictation)
  --repo-url URL       git URL to clone when the project is missing
  --repo-branch NAME   branch to clone (default: remote HEAD)
  --service-user USER  systemd user to create/use (default: hisstt)
  --host IP            bind address (default: 0.0.0.0)
  --port N             listen port (default: 8000)
  --model NAME         faster-whisper model (default: large-v3)
  --model-cache DIR    HF cache dir (default: <app>/model-cache)
  --client-name NAME   after install, create an API key for this client (shown once)
  --with-gpu-wheels    also install NVIDIA cuBLAS/cuDNN wheels (needs NVIDIA driver)
  --firewall           ufw allow OpenSSH + the API port
  --skip-model-download  reuse an existing model cache snapshot
  --skip-start         install everything but do not start the service
  -h, --help           this help
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --app-dir) APP_DIR="$2"; shift 2 ;;
    --repo-url) REPO_URL="$2"; shift 2 ;;
    --repo-branch) REPO_BRANCH="$2"; shift 2 ;;
    --service-user) SERVICE_USER="$2"; shift 2 ;;
    --host) HOST="$2"; shift 2 ;;
    --port) PORT="$2"; shift 2 ;;
    --model) MODEL="$2"; shift 2 ;;
    --model-cache) MODEL_CACHE="$2"; shift 2 ;;
    --client-name) CLIENT_NAME="$2"; shift 2 ;;
    --with-gpu-wheels) WITH_GPU_WHEELS=1; shift ;;
    --firewall) FIREWALL=1; shift ;;
    --skip-model-download) SKIP_MODEL_DOWNLOAD=1; shift ;;
    --skip-start) SKIP_START=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "unknown option: $1" >&2; usage >&2; exit 2 ;;
  esac
done

if [[ "$(id -u)" -ne 0 ]]; then
  echo "root required; re-running with sudo..." >&2
  exec sudo -- bash "$0" "${ORIG_ARGS[@]}"
fi

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
if [[ -z "$APP_DIR" ]]; then
  if [[ -f "$(dirname "$SCRIPT_DIR")/server/requirements.txt" ]]; then
    APP_DIR="$(dirname "$SCRIPT_DIR")"
  else
    APP_DIR="/opt/Dictation"
  fi
fi
SERVER_DIR="$APP_DIR/server"
VENV="$SERVER_DIR/.venv"
ENV_FILE="$SERVER_DIR/.env"
MODEL_CACHE="${MODEL_CACHE:-$APP_DIR/model-cache}"
SERVICE_HOME="/var/lib/$SERVICE_USER"

log() { printf '\n==> %s\n' "$*"; }

# --- platform checks --------------------------------------------------------
log "Checking platform"
[[ -f /etc/os-release ]] || { echo "ERROR: /etc/os-release not found (expected Ubuntu)" >&2; exit 1; }
# shellcheck disable=SC1091
source /etc/os-release
if [[ "${ID:-}" != "ubuntu" ]]; then
  echo "ERROR: expected Ubuntu, got ID=${ID:-unknown}. This script targets a raw Ubuntu server." >&2
  exit 1
fi
major="${VERSION_ID%%.*}"
if [[ "$major" =~ ^[0-9]+$ ]] && (( major < 22 )); then
  echo "ERROR: Ubuntu >= 22.04 required (Python 3.10+), got $VERSION_ID" >&2
  exit 1
fi
arch="$(uname -m)"
if [[ "$arch" != "x86_64" ]]; then
  echo "ERROR: only x86_64 is supported (tested wheels), got $arch" >&2
  exit 1
fi
echo "Ubuntu $VERSION_ID on $arch; app dir: $APP_DIR"

# --- system packages ---------------------------------------------------------
log "Installing system packages"
export DEBIAN_FRONTEND=noninteractive
apt-get update -y
apt-get install -y --no-install-recommends \
  python3 python3-venv python3-pip \
  curl ca-certificates git rsync ufw

# --- project (clone when missing) ---------------------------------------------------
log "Acquiring project in $APP_DIR"
if [[ -f "$SERVER_DIR/requirements.txt" ]]; then
  echo "existing project found; using it as-is"
elif [[ -d "$APP_DIR/.git" ]]; then
  GIT_TERMINAL_PROMPT=0 git -c "safe.directory=$APP_DIR" -C "$APP_DIR" pull --ff-only
elif [[ -d "$APP_DIR" && -n "$(find "$APP_DIR" -mindepth 1 -maxdepth 1 -print -quit)" ]]; then
  echo "ERROR: $APP_DIR exists, is not a git checkout, and has no server/requirements.txt." >&2
  echo "Pass --app-dir pointing at an empty directory or an existing checkout." >&2
  exit 1
else
  mkdir -p "$(dirname "$APP_DIR")"
  if [[ -n "$REPO_BRANCH" ]]; then
    GIT_TERMINAL_PROMPT=0 git clone --branch "$REPO_BRANCH" --single-branch "$REPO_URL" "$APP_DIR"
  else
    GIT_TERMINAL_PROMPT=0 git clone "$REPO_URL" "$APP_DIR"
  fi
fi
[[ -f "$SERVER_DIR/requirements.txt" ]] || {
  echo "ERROR: $SERVER_DIR/requirements.txt still missing after clone." >&2
  echo "Is $REPO_URL the right repository and branch? (an empty repo clones no code)" >&2
  exit 1
}

# --- service user --------------------------------------------------------------
log "Preparing service user: $SERVICE_USER"
if ! id -u "$SERVICE_USER" >/dev/null 2>&1; then
  useradd --system --create-home --home-dir "$SERVICE_HOME" \
          --shell /usr/sbin/nologin "$SERVICE_USER"
fi
mkdir -p "$SERVER_DIR" "$MODEL_CACHE" "$APP_DIR/benchmark-results"
chown -R "$SERVICE_USER:$SERVICE_USER" "$SERVER_DIR" "$MODEL_CACHE" "$SERVICE_HOME"

run_as_service() { runuser -u "$SERVICE_USER" -- env HOME="$SERVICE_HOME" "$@"; }

# --- Python interpreter -------------------------------------------------------------
# Pinned requirements need Python >= 3.11 (Ubuntu 22.04 ships 3.10). Prefer a
# system 3.12/3.11; otherwise install CPython 3.12 with uv for the service user
# (its home stays traversable by the service, unlike /root).
log "Selecting Python >= 3.11 interpreter"
PYTHON_BIN=""
for cand in python3.12 python3.11 python3; do
  if command -v "$cand" >/dev/null 2>&1 && "$cand" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)'; then
    PYTHON_BIN="$(command -v "$cand")"
    break
  fi
done
if [[ -z "$PYTHON_BIN" ]]; then
  log "System Python is older than 3.11; installing CPython 3.12 via uv"
  run_as_service python3 -m pip install --user uv
  UV_BIN="$SERVICE_HOME/.local/bin/uv"
  # Run uv from the service home: it searches cwd ancestors for uv.toml, and
  # the invoking user's home (e.g. /home/<admin>) is not readable by the service.
  (cd "$SERVICE_HOME" && run_as_service "$UV_BIN" python install 3.12)
  PYTHON_BIN="$(cd "$SERVICE_HOME" && run_as_service "$UV_BIN" python find 3.12)"
fi
[[ -n "$PYTHON_BIN" && -x "$PYTHON_BIN" ]] || { echo "ERROR: no Python >= 3.11 interpreter available" >&2; exit 1; }
echo "using $($PYTHON_BIN --version 2>&1) at $PYTHON_BIN"

# --- Python environment ---------------------------------------------------------
log "Creating venv and installing requirements (CPU-only by default)"
if [[ -x "$VENV/bin/python" ]]; then
  venv_ver="$("$VENV/bin/python" -c 'import sys; print(f"{sys.version_info[0]}.{sys.version_info[1]}")' 2>/dev/null || echo "0.0")"
  want_ver="$("$PYTHON_BIN" -c 'import sys; print(f"{sys.version_info[0]}.{sys.version_info[1]}")')"
  if [[ "$venv_ver" != "$want_ver" ]]; then
    log "Existing venv uses Python $venv_ver, need $want_ver; recreating venv"
    rm -rf "$VENV"
  fi
fi
if [[ ! -x "$VENV/bin/python" ]]; then
  run_as_service "$PYTHON_BIN" -m venv "$VENV"
fi
run_as_service "$VENV/bin/python" -m pip install --upgrade pip
run_as_service "$VENV/bin/python" -m pip install -r "$SERVER_DIR/requirements.txt"
if [[ "$WITH_GPU_WHEELS" -eq 1 ]]; then
  log "Installing optional NVIDIA GPU wheels (driver still required)"
  run_as_service "$VENV/bin/python" -m pip install \
    nvidia-cublas-cu12==12.9.2.10 nvidia-cudnn-cu12==9.29.0.40 nvidia-cuda-nvrtc-cu12==12.9.86
fi

# --- model -----------------------------------------------------------------------
log "Preparing model ($MODEL)"
MODEL_PATH=""
if [[ "$SKIP_MODEL_DOWNLOAD" -eq 0 ]]; then
  model_out="$(cd "$APP_DIR" && run_as_service "$VENV/bin/python" tools/fetch_model.py \
                --model "$MODEL" --cache "$MODEL_CACHE")"
  echo "$model_out"
  MODEL_PATH="$(printf '%s\n' "$model_out" | sed -n 's/^model ready: //p' | tail -n 1)"
fi
if [[ -z "${MODEL_PATH:-}" || ! -f "$MODEL_PATH/model.bin" ]]; then
  found="$(find "$MODEL_CACHE" -name model.bin -print -quit 2>/dev/null || true)"
  [[ -n "$found" ]] && MODEL_PATH="$(dirname "$found")"
fi
if [[ -z "${MODEL_PATH:-}" || ! -f "$MODEL_PATH/model.bin" || ! -f "$MODEL_PATH/config.json" ]]; then
  echo "ERROR: model files not found under $MODEL_CACHE." >&2
  echo "Re-run without --skip-model-download (needs internet once), or copy a model cache snapshot there." >&2
  exit 1
fi
echo "model ready: $MODEL_PATH"

# --- .env -------------------------------------------------------------------------
log "Writing $ENV_FILE"
if [[ ! -f "$ENV_FILE" ]]; then
  cp "$SERVER_DIR/.env.example" "$ENV_FILE"
fi
set_env() {
  local key="$1" value="$2" tmp
  tmp="$(mktemp)"
  awk -v k="$key" -v v="$value" '
    BEGIN { done = 0 }
    !done && index($0, k "=") == 1 { print k "=" v; done = 1; next }
    { print }
    END { if (!done) print k "=" v }
  ' "$ENV_FILE" > "$tmp"
  cat "$tmp" > "$ENV_FILE"
  rm -f "$tmp"
}
set_env WHISPER_MODEL "$MODEL_PATH"
set_env WHISPER_DEVICE "auto"
set_env WHISPER_COMPUTE ""
set_env WHISPER_CPU_COMPUTE "int8"
set_env WHISPER_GPU_COMPUTE "float16"
set_env WHISPER_CPU_THREADS "0"
set_env WHISPER_CPU_WORKERS "1"
set_env WHISPER_GPU_DEVICE_INDEX "0"
set_env DB_PATH "$SERVER_DIR/stt.db"
set_env TERMS_FILE "$SERVER_DIR/terms.txt"
set_env PRELOAD_MODEL "1"
set_env HF_HOME "$MODEL_CACHE"
set_env HF_HUB_OFFLINE "1"
set_env HF_HUB_DISABLE_TELEMETRY "1"
set_env DO_NOT_TRACK "1"
chown "$SERVICE_USER:$SERVICE_USER" "$ENV_FILE"
chmod 640 "$ENV_FILE"
chown -R "$SERVICE_USER:$SERVICE_USER" "$MODEL_CACHE" "$APP_DIR/benchmark-results"

# --- systemd unit -------------------------------------------------------------------
log "Installing systemd unit: $SERVICE_NAME"
UNIT_PATH="/etc/systemd/system/$SERVICE_NAME.service"
cat > "$UNIT_PATH" <<EOF
[Unit]
Description=HIS Speech-to-Text API (faster-whisper, single worker)
After=network.target

[Service]
Type=simple
User=$SERVICE_USER
WorkingDirectory=$SERVER_DIR
Environment=PYTHONUNBUFFERED=1
ExecStart=$VENV/bin/python -m uvicorn app.main:app --host $HOST --port $PORT
Restart=always
RestartSec=5
UMask=0027
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=full
ReadWritePaths=$SERVER_DIR

[Install]
WantedBy=multi-user.target
EOF

if [[ "$FIREWALL" -eq 1 ]]; then
  log "Configuring ufw (OpenSSH + $PORT)"
  ufw allow OpenSSH
  ufw allow "$PORT/tcp"
  ufw --force enable
fi

if [[ -n "$CLIENT_NAME" ]]; then
  log "Creating API key for client: $CLIENT_NAME (shown once)"
  (cd "$SERVER_DIR" && run_as_service "$VENV/bin/python" manage.py create-key --name "$CLIENT_NAME")
fi

systemctl daemon-reload
systemctl enable "$SERVICE_NAME" >/dev/null

if [[ "$SKIP_START" -eq 1 ]]; then
  log "Installed. Service not started (--skip-start). Start with: systemctl start $SERVICE_NAME"
  exit 0
fi

log "Starting $SERVICE_NAME"
systemctl restart "$SERVICE_NAME"

log "Waiting for /v1/health"
health_ok=0
for _ in $(seq 1 60); do
  if curl -fsS "http://127.0.0.1:$PORT/v1/health" >/dev/null 2>&1; then
    health_ok=1
    break
  fi
  sleep 2
done
if [[ "$health_ok" -ne 1 ]]; then
  echo "ERROR: service did not become healthy. Recent log:" >&2
  systemctl status "$SERVICE_NAME" --no-pager -l >&2 || true
  journalctl -u "$SERVICE_NAME" -n 50 --no-pager >&2 || true
  exit 1
fi

log "Done"
curl -fsS "http://127.0.0.1:$PORT/v1/health"
echo
echo "Service:  systemctl status $SERVICE_NAME"
echo "Logs:     journalctl -u $SERVICE_NAME -f"
echo "Status:   cd $APP_DIR && server/.venv/bin/python server/manage.py status"
echo "Benchmark (stop the service first for clean timings):"
echo "  systemctl stop $SERVICE_NAME"
echo "  cd $APP_DIR && server/.venv/bin/python tools/benchmark.py --matrix focused --out benchmark-results/xeon-phase2.json"
echo "  systemctl start $SERVICE_NAME"
echo "Note: port $PORT is plain HTTP here; put TLS in front (reverse proxy) before exposing beyond your LAN."
