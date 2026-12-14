#!/usr/bin/env bash
# HIS Dictation — check everything and start what is needed (Ubuntu server).
#
# Ensures: API service his-stt (:8000) and the web studio his-stt-studio
# (:8765, HTTPS with a self-signed cert when available/generated) are running,
# then verifies health of both, the studio page itself, API keys present,
# .env device settings and certificate validity. Prints PASS/FAIL lines and
# exits non-zero only if the API health check fails.
#
# Note: studio + API are two processes, so the model loads twice. Fine for
# testing/demo on a 16GB host; for production prefer the API service alone
# and reach the studio through an SSH tunnel.
#
# Usage: sudo bash tools/check_and_start.sh [--pull] [--restart] [--skip-start]
#        [--server-ip IP] [--no-generate-cert]
set -uo pipefail

APP_DIR="/opt/Dictation"
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
if [[ -f "$(dirname "$SCRIPT_DIR")/server/requirements.txt" ]]; then
  APP_DIR="$(dirname "$SCRIPT_DIR")"
fi
SERVICE_USER="hisstt"
SERVICE_HOME="/var/lib/$SERVICE_USER"
API_UNIT="his-stt"
STUDIO_UNIT="his-stt-studio"
API_PORT="8000"
STUDIO_PORT="8765"
PULL=0
RESTART=0
SKIP_START=0
GENERATE_CERT=1
SERVER_IP=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --app-dir) APP_DIR="$2"; shift 2 ;;
    --server-ip) SERVER_IP="$2"; shift 2 ;;
    --pull) PULL=1; shift ;;
    --restart) RESTART=1; shift ;;
    --skip-start) SKIP_START=1; shift ;;
    --no-generate-cert) GENERATE_CERT=0; shift ;;
    -h|--help) grep '^#' "$0" | sed 's/^# //'; exit 0 ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
done

if [[ "$(id -u)" -ne 0 ]]; then
  echo "root required; re-running with sudo..." >&2
  exec sudo -- bash "$0" "$@"
fi

# systemd-run needs an absolute WorkingDirectory.
case "$APP_DIR" in
  /*) ;;
  *) APP_DIR="$PWD/$APP_DIR" ;;
esac

SERVER_DIR="$APP_DIR/server"
VENV_PY="$SERVER_DIR/.venv/bin/python"
CERT_FILE="$SERVER_DIR/studio.crt"
KEY_FILE="$SERVER_DIR/studio.key"
if [[ -z "$SERVER_IP" ]]; then
  SERVER_IP="$(hostname -I | awk '{print $1}')"
fi
# Trust every local IPv4 the server answers on, not just the primary one,
# so the studio page also loads via a second NIC/IP from another segment.
ALLOWED_HOSTS=""
for _ip in $SERVER_IP $(hostname -I 2>/dev/null); do
  case ",$ALLOWED_HOSTS," in
    *",$_ip,"*) ;;
    *) ALLOWED_HOSTS="${ALLOWED_HOSTS:+$ALLOWED_HOSTS,}$_ip" ;;
  esac
done
ALLOWED_HOSTS="${ALLOWED_HOSTS:-127.0.0.1}"

PASS=0; FAIL=0
ok()   { echo "PASS  $*"; PASS=$((PASS + 1)); }
bad()  { echo "FAIL  $*"; FAIL=$((FAIL + 1)); }
info() { echo "INFO  $*"; }
run_service() { runuser -u "$SERVICE_USER" -- env HOME="$SERVICE_HOME" "$@"; }

echo "=== HIS Dictation check & start (app: $APP_DIR, server IP: ${SERVER_IP:-unknown}) ==="

# --- update ---------------------------------------------------------------------
if [[ "$PULL" -eq 1 && -d "$APP_DIR/.git" ]]; then
  echo "--- git pull ---"
  git -c "safe.directory=$APP_DIR" -C "$APP_DIR" pull --ff-only || bad "git pull failed"
fi

# --- certificate (generate when missing) -----------------------------------------
USE_HTTPS=0
if [[ -f "$CERT_FILE" && -f "$KEY_FILE" ]]; then
  USE_HTTPS=1
  ok "TLS certificate present: $CERT_FILE"
  openssl x509 -in "$CERT_FILE" -noout -dates -ext subjectAltName 2>/dev/null \
    | sed 's/^/INFO  cert /' || true
elif [[ "$GENERATE_CERT" -eq 1 && -n "$SERVER_IP" ]]; then
  echo "--- generating self-signed certificate for $SERVER_IP ---"
  if openssl req -x509 -newkey rsa:2048 -nodes \
       -keyout "$KEY_FILE" -out "$CERT_FILE" -days 365 \
       -subj "/CN=$SERVER_IP" \
       -addext "subjectAltName=IP:$SERVER_IP,IP:127.0.0.1,DNS:localhost" 2>/dev/null; then
    chown "$SERVICE_USER:$SERVICE_USER" "$KEY_FILE" "$CERT_FILE"
    chmod 600 "$KEY_FILE"; chmod 644 "$CERT_FILE"
    USE_HTTPS=1
    ok "TLS certificate generated for $SERVER_IP (browser will warn once)"
  else
    bad "certificate generation failed; studio will start over HTTP (mic needs tunnel/localhost)"
  fi
else
  info "no TLS certificate; studio will start over HTTP (mic needs tunnel/localhost)"
fi

# --- start services ----------------------------------------------------------------
start_studio() {
  local args=(--host 0.0.0.0 --port "$STUDIO_PORT" --allowed-hosts "$ALLOWED_HOSTS")
  if [[ "$USE_HTTPS" -eq 1 ]]; then
    args+=(--certfile "$CERT_FILE" --keyfile "$KEY_FILE")
  fi
  systemd-run --unit="$STUDIO_UNIT" \
    --property=User="$SERVICE_USER" \
    --property=WorkingDirectory="$APP_DIR" \
    --setenv=HOME="$SERVICE_HOME" \
    --setenv=DB_PATH="$SERVER_DIR/stt.db" \
    "$VENV_PY" "$APP_DIR/tools/serve_test.py" "${args[@]}" >/dev/null \
    && echo "started $STUDIO_UNIT" || echo "could not start $STUDIO_UNIT (see journalctl -u $STUDIO_UNIT)"
}

if [[ "$SKIP_START" -eq 0 ]]; then
  echo "--- ensuring services are running ---"
  if [[ "$RESTART" -eq 1 ]]; then
    systemctl restart "$API_UNIT" 2>/dev/null || systemctl start "$API_UNIT"
    systemctl stop "$STUDIO_UNIT" 2>/dev/null || true
    systemctl reset-failed "$STUDIO_UNIT" 2>/dev/null || true
    start_studio
  else
    systemctl is-active --quiet "$API_UNIT" || systemctl start "$API_UNIT"
    if systemctl is-active --quiet "$STUDIO_UNIT"; then
      info "$STUDIO_UNIT already running (use --restart to change scheme/settings)"
    else
      systemctl reset-failed "$STUDIO_UNIT" 2>/dev/null || true
      start_studio
    fi
  fi
fi

# --- checks --------------------------------------------------------------------------
echo "--- service state ---"
for unit in "$API_UNIT" "$STUDIO_UNIT"; do
  state="$(systemctl is-active "$unit" 2>/dev/null || echo missing)"
  if [[ "$state" == "active" ]]; then ok "$unit active"; else bad "$unit not active ($state)"; fi
done

echo "--- listening ports ---"
ss -ltnp 2>/dev/null | grep -E ":($API_PORT|$STUDIO_PORT)\\b" | sed 's/^/INFO  /' || info "no listener found on $API_PORT/$STUDIO_PORT"

echo "--- API health (http://127.0.0.1:$API_PORT/v1/health) ---"
# The model loads during startup (~6-30s); poll instead of failing instantly.
api_health=""
for _ in $(seq 1 30); do
  api_health="$(curl -fsS "http://127.0.0.1:$API_PORT/v1/health" 2>/dev/null || true)"
  [[ -n "$api_health" ]] && break
  sleep 1
done
if [[ -n "$api_health" ]]; then
  echo "$api_health"
  ok "API health responds"
else
  bad "API health did not respond"
  journalctl -u "$API_UNIT" -n 20 --no-pager 2>/dev/null | sed 's/^/INFO  /' || true
fi

echo "--- web studio page ---"
if [[ "$USE_HTTPS" -eq 1 ]]; then
  studio_url="https://${SERVER_IP:-127.0.0.1}:$STUDIO_PORT/"
  curl_args=(-k)
else
  studio_url="http://${SERVER_IP:-127.0.0.1}:$STUDIO_PORT/"
  curl_args=()
fi
page_html=""
for _ in $(seq 1 30); do
  page_html="$(curl "${curl_args[@]}" -fsS "$studio_url" 2>/dev/null || true)"
  grep -q 'lang="fa"' <<<"$page_html" && break
  sleep 1
done
if grep -q 'lang="fa"' <<<"$page_html"; then
  ok "studio page served at $studio_url"
else
  bad "studio page not served at $studio_url (got: ${page_html:0:120})"
  journalctl -u "$STUDIO_UNIT" -n 20 --no-pager 2>/dev/null | sed 's/^/INFO  /' || true
fi

echo "--- env device settings ---"
grep -E '^(WHISPER_DEVICE|WHISPER_MODEL|WHISPER_CPU_COMPUTE|WHISPER_CPU_THREADS|WHISPER_CPU_WORKERS)=' \
  "$SERVER_DIR/.env" 2>/dev/null | sed 's/^/INFO  /' || info "no .env found (defaults apply)"

echo "--- API keys present (prefixes only) ---"
keys_out="$(cd "$SERVER_DIR" && run_service "$VENV_PY" manage.py list-keys 2>&1)" || keys_out=""
if [[ -n "$keys_out" ]]; then
  echo "$keys_out" | sed 's/^/INFO  /'
else
  info "could not list keys"
fi

echo "--- endpoints for clients ---"
echo "INFO  Desktop/Windows form (production API): http://${SERVER_IP}:$API_PORT/"
echo "INFO  Web studio:                            $studio_url"
echo "INFO  (on the LAN, HTTP API needs the form's 'allow HTTP' tick; studio mic needs the HTTPS URL above)"

echo "=== SUMMARY: PASS=$PASS FAIL=$FAIL ==="
[[ "$FAIL" -eq 0 ]] || true
# Non-zero only when the API itself is down.
[[ -n "$api_health" ]]
