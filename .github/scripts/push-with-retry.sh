#!/usr/bin/env bash
# Push the commit a save step just made, and do not lose the run's data when another run saved at the same time.
#   1. pull --rebase; when both runs changed the same file the two are MERGED, not chosen between: a json file is merged key by key and list by list (merge-json-conflict.py: the other run's keys and items survive, a value both changed takes
#      THIS run's, the newer one); AUDIT-FIX W14: any other file (yaml, md, txt...) keeps the REPOSITORY's newer copy (an owner upload or another run's save that landed meanwhile is never reverted) and this run's
#      version of that one file is left out of this commit, with a line that names it (the next run regenerates it); then push;
#   2. if that fails, try again (a few tries, with a short wait), because a concurrent save is the usual cause;
#   3. if every try fails, keep the data: write the commit as a patch in unsaved-data/ (the workflow uploads it as an artifact when the run failed) and fail loudly. Data is never dropped silently.
# Environment: SAVE_TRIES (default 5), SAVE_WAIT (seconds, default 6: waits 6, 12, 18 ...).
set -u
# FOLLOW-UP 54 (Observatory #75 was cancelled and a save commit still landed, rewriting large health files): a workflow that sets CANCELLED=true (from a cancelled() check step) saves nothing.
if [ "${CANCELLED:-}" = "true" ]; then
  echo "NOT SAVED: this run was cancelled, so its data is not pushed (a cancelled run must not save). The commit stays local and is discarded with the runner."
  exit 0
fi
tries="${SAVE_TRIES:-5}"
wait_s="${SAVE_WAIT:-6}"
branch="$(git rev-parse --abbrev-ref HEAD)"
here="$(cd "$(dirname "$0")" && pwd)"

resolve_conflicts() {
  local guard=0
  while { [ -d "$(git rev-parse --git-path rebase-merge)" ] || [ -d "$(git rev-parse --git-path rebase-apply)" ]; } && [ "$guard" -lt 20 ]; do
    guard=$((guard + 1))
    for f in $(git diff --name-only --diff-filter=U); do
      case "$f" in
        *.json) python3 "$here/merge-json-conflict.py" "$f" || git checkout --theirs -- "$f" ;;
        *.jsonl) python3 -c 'import sys; p=sys.argv[1]; seen=[]; [seen.append(l) for l in open(p, encoding="utf-8").read().splitlines() if l.strip() and not l.startswith(("<<<<<<<", "=======", ">>>>>>>")) and l not in seen]; open(p, "w", encoding="utf-8").write("\n".join(seen) + "\n")' "$f" ;;          # an append-only history file: BOTH sides' lines are kept, never one chosen
        *)
          # AUDIT-FIX W14: during a rebase "--theirs" is THIS run's commit and "--ours" is the repository's newer state: keep the repository's copy, so a file uploaded meanwhile is not silently put back
          if git checkout --ours -- "$f" 2>/dev/null; then
            echo "NOT SAVED (kept the repository's newer copy): $f was changed in the repository while this run worked (an owner upload or another run's save); this run's version is left out of this commit and the next run regenerates it"
          else
            git rm -q -f -- "$f" >/dev/null 2>&1          # the repository removed it meanwhile: keep that removal
            echo "NOT SAVED (kept the repository's removal): $f was removed in the repository while this run worked; this run's version is left out of this commit"
            continue
          fi ;;
      esac
      git add -f -- "$f"
    done
    if ! GIT_EDITOR=true git rebase --continue >/dev/null 2>&1; then
      [ -z "$(git diff --name-only --diff-filter=U)" ] && git diff --cached --quiet && GIT_EDITOR=true git rebase --skip >/dev/null 2>&1          # AUDIT-FIX W14: a commit left with no change once the repository's copies were kept is skipped, not retried 20 times
    fi
  done
  [ ! -d "$(git rev-parse --git-path rebase-merge)" ] && [ ! -d "$(git rev-parse --git-path rebase-apply)" ]
}

n=1
while [ "$n" -le "$tries" ]; do
  if git pull --rebase --autostash origin "$branch" || resolve_conflicts; then
    if git push origin "HEAD:$branch"; then
      echo "SAVED: pushed $(git rev-parse --short HEAD) (try $n of $tries)"
      # FOLLOW-UP 58: the commit SHA after a rebase is the one on the remote branch, so the summary quotes the REMOTE head (a SHA a person can open in the repository), never a local SHA from before the rebase
      pushed="$(git ls-remote origin "refs/heads/$branch" 2>/dev/null | cut -c1-7)"
      echo "PUSHED SHA (remote head of $branch): ${pushed:-unknown}"
      [ -n "${GITHUB_STEP_SUMMARY:-}" ] && echo "Saved to the repository: PUSHED SHA ${pushed:-unknown} on $branch" >> "$GITHUB_STEP_SUMMARY"
      exit 0
    fi
    echo "push refused on try $n of $tries (another run saved in between?)"
  else
    echo "pull --rebase failed on try $n of $tries"
    git rebase --abort 2>/dev/null || true
  fi
  sleep $((wait_s * n))
  n=$((n + 1))
done
mkdir -p unsaved-data
git format-patch -1 HEAD -o unsaved-data >/dev/null 2>&1 || true
echo "::error title=Save failed::the commit could not be pushed after $tries tries; the data is kept as a patch in the 'unsaved-data' artifact of this run"
exit 1
