#!/usr/bin/env bash
# HIS Dictation — one-command bootstrap for a bare Ubuntu 22.04/24.04 x86_64 server.
#
# What it does, in order:
#   1. installs git/curl/openssh prerequisites,
#   2. for an SSH repo URL: creates a root deploy key if missing and, if GitHub
#      does not authenticate yet, prints the PUBLIC key and waits (one Enter)
#      for you to add it as a read-only deploy key in GitHub,
#   3. clones (or fast-forwards) the project to --app-dir (default /opt/Dictation),
#   4. hands off to tools/deploy_ubuntu.sh (venv, model, .env, systemd, health).
#
# Run it as a single command on the server, e.g.:
#   sudo bash bootstrap_ubuntu.sh --client-name his-prod
# If this repository is public, the file itself can be fetched the same way:
#   curl -fsSL https://raw.githubusercontent.com/MasoudAzima/Dictation/main/tools/bootstrap_ubuntu.sh -o /tmp/bootstrap_ubuntu.sh \
#     && sudo bash /tmp/bootstrap_ubuntu.sh --client-name his-prod
# Any other options are passed through to deploy_ubuntu.sh
# (--host, --port, --with-gpu-wheels, --firewall, --skip-model-download, ...).
set -euo pipefail

ORIG_ARGS=("$@")
REPO_URL="git@github.com:MasoudAzima/Dictation.git"
REPO_BRANCH=""
APP_DIR=""
DEPLOY_ARGS=()

usage() {
  cat <<'EOF'
Usage: sudo bash bootstrap_ubuntu.sh [bootstrap options] [deploy options...]
  --repo-url URL       SSH or HTTPS git URL (default: git@github.com:MasoudAzima/Dictation.git)
  --repo-branch NAME   branch to clone (default: remote HEAD)
  --app-dir DIR        clone target (default: this repo if run inside it, else /opt/Dictation)
  -h, --help           this help
All other options are forwarded to tools/deploy_ubuntu.sh (see its --help).
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --repo-url) REPO_URL="$2"; shift 2 ;;
    --repo-branch) REPO_BRANCH="$2"; shift 2 ;;
    --app-dir) APP_DIR="$2"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    --) shift; DEPLOY_ARGS+=("$@"); break ;;
    *) DEPLOY_ARGS+=("$1"); shift ;;
  esac
done

if [[ "$(id -u)" -ne 0 ]]; then
  if [[ "$0" == "bash" || "$0" == "-bash" ]]; then
    echo "ERROR: download this script to a file first, then run: sudo bash <file>" >&2
    exit 2
  fi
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

log() { printf '\n==> %s\n' "$*"; }

log "Installing bootstrap prerequisites"
export DEBIAN_FRONTEND=noninteractive
apt-get update -y
apt-get install -y --no-install-recommends git curl ca-certificates openssh-client rsync

# --- GitHub SSH deploy-key flow (only for SSH URLs) ----------------------------
if [[ "$REPO_URL" == git@* || "$REPO_URL" == ssh://* ]]; then
  export GIT_SSH_COMMAND="ssh -o StrictHostKeyChecking=accept-new -o BatchMode=yes"
  mkdir -p /root/.ssh
  chmod 700 /root/.ssh
  KEY_FILE="/root/.ssh/id_ed25519"
  if [[ ! -f "$KEY_FILE" ]]; then
    log "Generating deploy key at $KEY_FILE"
    ssh-keygen -t ed25519 -f "$KEY_FILE" -N "" -C "dictation-deploy@$(hostname | tr -cd 'A-Za-z0-9._-')"
  fi
  PUB_KEY="$(cat "$KEY_FILE.pub")"

  ssh_auth_ok() {
    ssh -o StrictHostKeyChecking=accept-new -o BatchMode=yes -T git@github.com 2>&1 \
      | grep -q "successfully authenticated"
  }

  if ! ssh_auth_ok; then
    # Derive https://github.com/<owner>/<repo>/settings/keys from the SSH URL.
    repo_path="${REPO_URL#git@github.com:}"
    repo_path="${repo_path%.git}"
    keys_url="https://github.com/${repo_path}/settings/keys"
    log "GitHub deploy key needed (one-time)"
    cat <<EOF

Add this PUBLIC key as a READ-ONLY deploy key:
  $keys_url

$PUB_KEY

(The matching private key stays on this server only.)
EOF
    if [[ -r /dev/tty ]]; then
      read -r -p "Add the key in GitHub, then press Enter to continue... " < /dev/tty
    else
      echo "ERROR: no terminal to confirm key setup. Add the key above, then re-run this command." >&2
      exit 2
    fi
    if ! ssh_auth_ok; then
      echo "ERROR: GitHub SSH authentication still failing." >&2
      echo "Check the deploy key above is added (read-only is fine), then re-run." >&2
      exit 2
    fi
  fi
  echo "GitHub SSH authentication OK"
fi

# --- clone / update ---------------------------------------------------------------
log "Cloning project to $APP_DIR"
if [[ -d "$APP_DIR/.git" ]]; then
  if [[ -n "$REPO_BRANCH" ]]; then
    git -c "safe.directory=$APP_DIR" -C "$APP_DIR" checkout "$REPO_BRANCH"
  fi
  git -c "safe.directory=$APP_DIR" -C "$APP_DIR" pull --ff-only
elif [[ -d "$APP_DIR" && -n "$(find "$APP_DIR" -mindepth 1 -maxdepth 1 -print -quit)" ]]; then
  echo "ERROR: $APP_DIR exists, is not a git checkout, and is not empty." >&2
  echo "Pass --app-dir pointing at an empty directory or an existing checkout." >&2
  exit 1
else
  mkdir -p "$(dirname "$APP_DIR")"
  if [[ -n "$REPO_BRANCH" ]]; then
    git clone --branch "$REPO_BRANCH" --single-branch "$REPO_URL" "$APP_DIR"
  else
    git clone "$REPO_URL" "$APP_DIR"
  fi
fi

[[ -f "$APP_DIR/server/requirements.txt" ]] || {
  echo "ERROR: $APP_DIR/server/requirements.txt missing after clone." >&2
  exit 1
}
[[ -f "$APP_DIR/tools/deploy_ubuntu.sh" ]] || {
  echo "ERROR: $APP_DIR/tools/deploy_ubuntu.sh missing; wrong repository or branch?" >&2
  exit 1
}

# --- deploy -------------------------------------------------------------------------
log "Running deploy_ubuntu.sh"
exec bash "$APP_DIR/tools/deploy_ubuntu.sh" --app-dir "$APP_DIR" "${DEPLOY_ARGS[@]}"
