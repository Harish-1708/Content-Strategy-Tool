#!/usr/bin/env bash
# One-time setup of the backup runner on an Oracle Always Free VM (Ubuntu). Run as the default user from the repository checkout. Installs nothing paid; holds no secret.
set -euo pipefail
REPO_DIR="$(cd "$(dirname "$0")/../.." && pwd)"
sudo apt-get update -y
sudo apt-get install -y python3 python3-pip python3-venv git
python3 -m venv "$REPO_DIR/.venv"
"$REPO_DIR/.venv/bin/pip" install -r "$REPO_DIR/requirements.txt"
sudo mkdir -p /etc/contentintel
if [ ! -f /etc/contentintel/env ]; then
  # one NAME= line per secret; Harish fills the values on the VM only
  grep -v '^#' "$REPO_DIR/deploy/oracle/env.names" | sed 's/$/=/' | sudo tee /etc/contentintel/env >/dev/null
  sudo chmod 600 /etc/contentintel/env
fi
sudo sed "s#__REPO_DIR__#$REPO_DIR#g; s#__USER__#$(whoami)#g" "$REPO_DIR/deploy/oracle/contentintel-backup.service" | sudo tee /etc/systemd/system/contentintel-backup.service >/dev/null
sudo cp "$REPO_DIR/deploy/oracle/contentintel-backup.timer" /etc/systemd/system/contentintel-backup.timer
sudo systemctl daemon-reload
sudo systemctl enable --now contentintel-backup.timer
echo "backup runner installed. Fill /etc/contentintel/env, then run: $REPO_DIR/.venv/bin/python -m contentintel.oracle_backup"
