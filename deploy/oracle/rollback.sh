#!/usr/bin/env bash
# Stop the backup runner on this VM. GitHub Actions needs no change: it never stopped being the main runner. Nothing to restore: every window is recorded done once.
set -euo pipefail
sudo systemctl disable --now contentintel-backup.timer || true
echo "backup runner stopped. To switch it off for good everywhere, set enabled: false in runner.yaml."
