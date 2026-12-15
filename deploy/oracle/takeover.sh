#!/usr/bin/env bash
# The timer's job: for every job in runner.yaml, take the window over only when `decide` says so. Lease first, then run the SAME command, then push the data and record the window done.
set -uo pipefail
cd "$(dirname "$0")/../.."
set -a; . /etc/contentintel/env; set +a
PY=".venv/bin/python"
git pull --rebase --autostash -q || { echo "backup: git pull failed; waiting"; exit 0; }
echo "backup health: $(date -u +%FT%TZ) alive; free VM; repository at $(git rev-parse --short HEAD)"
for job in $($PY -c "import yaml;print(' '.join((yaml.safe_load(open('runner.yaml')).get('jobs') or {}).keys()))"); do
  $PY -m contentintel.oracle_backup decide "$job"
  [ $? -eq 0 ] || continue
  $PY -m contentintel.oracle_backup lease acquire "$job" || continue
  git add data/_shared/runner_lease.json
  git commit -q -m "backup runner: lease $job" || true
  git push -q || { echo "backup: lost the push race for $job; the other runner has it"; git reset -q --hard origin/main; continue; }
  CMD="$($PY -c "import yaml,sys;print(yaml.safe_load(open('runner.yaml'))['jobs']['$job']['command'])")"
  if eval "$CMD"; then OK=done; else OK=release; fi
  $PY -m contentintel.oracle_backup lease "$OK" "$job"
  git add -A data && git commit -q -m "backup runner: $job ($OK)" || true
  git pull --rebase --autostash -q && git push -q || echo "backup: push of $job failed; the data stays on the VM until the next check"
done
