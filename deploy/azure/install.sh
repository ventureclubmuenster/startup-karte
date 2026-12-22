#!/usr/bin/env bash
# One-time setup of the Startup-Karte pipeline on an Ubuntu/Debian VM (e.g. Azure).
#   sudo bash install.sh
# Run it twice: the first run creates a deploy key and stops; add the key to GitHub, then run it again.
set -euo pipefail

REPO_URL="${REPO_URL:-git@github.com:ventureclubmuenster/startup-karte.git}"
BASE=/opt/startup-karte
USER_NAME=startupkarte
HERE="$(cd "$(dirname "$0")" && pwd)"

[ "$(id -u)" -eq 0 ] || { echo "please run with sudo"; exit 1; }

apt-get update -qq
apt-get install -y -qq git python3 python3-venv util-linux >/dev/null

id "$USER_NAME" >/dev/null 2>&1 || useradd --system --create-home --home-dir "$BASE" --shell /usr/sbin/nologin "$USER_NAME"
as_user() { sudo -u "$USER_NAME" -H "$@"; }

# 1. Deploy key: lets the server push the daily data to GitHub (and nothing else)
KEY="$BASE/.ssh/id_ed25519"
if [ ! -f "$KEY" ]; then
  as_user mkdir -p "$BASE/.ssh"
  as_user ssh-keygen -q -t ed25519 -N "" -C "startup-karte-server" -f "$KEY"
  as_user bash -c "ssh-keyscan -t ed25519 github.com >> '$BASE/.ssh/known_hosts' 2>/dev/null"
  echo
  echo "Add this key on GitHub: repo → Settings → Deploy keys → Add deploy key, tick 'Allow write access':"
  echo
  cat "$KEY.pub"
  echo
  echo "Then run this script again."
  exit 0
fi

# 2. Repository
if [ ! -d "$BASE/repo/.git" ]; then
  as_user git clone --quiet "$REPO_URL" "$BASE/repo"
fi
as_user git -C "$BASE/repo" config user.name "startup-karte-bot"
as_user git -C "$BASE/repo" config user.email "actions@users.noreply.github.com"

# 3. Python environment (standard library + anthropic SDK for the Claude agents)
[ -d "$BASE/venv" ] || as_user python3 -m venv "$BASE/venv"
as_user "$BASE/venv/bin/pip" install --quiet --upgrade pip
as_user "$BASE/venv/bin/pip" install --quiet -r "$BASE/repo/pipeline/requirements-scout.txt"

# 4. Keys and settings
if [ ! -f /etc/startup-karte.env ]; then
  install -m 600 -o root -g root "$HERE/env.example" /etc/startup-karte.env
  echo "Created /etc/startup-karte.env - put the ANTHROPIC_API_KEY in it (sudo nano /etc/startup-karte.env)."
fi

# 5. Daily timer, 07:00 German time
install -m 644 "$HERE/startup-karte.service" /etc/systemd/system/startup-karte.service
install -m 644 "$HERE/startup-karte.timer" /etc/systemd/system/startup-karte.timer
systemctl daemon-reload
systemctl enable --now startup-karte.timer

echo
echo "Done. Next run: $(systemctl show startup-karte.timer -p NextElapseUSecRealtime --value)"
echo "Start one by hand:  sudo systemctl start startup-karte.service"
echo "Watch the log:      journalctl -u startup-karte.service -f"
