# FOLLOW-UP 70 item 13 / FOLLOW-UP 71 item 13: group_of FILE EVENT [BRANCH] -> the workflow's concurrency group as it is for THAT run ("none" when it has none).
# Resolved per run: event_name (EVENT), github.ref (refs/heads/BRANCH, default main), github.workflow (the workflow's name). The Tests group also holds a sabotage/plain
# part that decides which runs queue against each other but is NOT visible through the runs API; it is shown as <sabotage-or-plain> and group_exact says whether a group still has such a part.
group_of() {
  [ -z "${1:-}" ] && { echo none; return; }
  local g ev br wn
  g="$(sed -n '/^concurrency:/,/^[a-z]/p' "$1" | grep -m1 -E '^ +group:' | sed -E 's/^ +group: *//; s/["'"'"']//g; s/ *#.*$//')"
  [ -z "$g" ] && g="$(grep -m1 -E '^ +group: ' "$1" | sed -E 's/^ +group: *//; s/["'"'"']//g; s/ *#.*$//')"
  [ -z "$g" ] && { echo none; return; }
  ev="${2:-event}"; br="${3:-main}"; wn="$(grep -m1 '^name: ' "$1" | sed 's/^name: *//')"
  g="$(printf '%s' "$g" | sed -E "s/\\$\\{\\{ *\\(([^}]*)\\) *&& *sabotage *\\|\\| *plain *\\}\\}/<sabotage-or-plain>/; s/\\$\\{\\{ *\\(([^}]*)\\) *&& *'sabotage' *\\|\\| *'plain' *\\}\\}/<sabotage-or-plain>/")"
  g="${g//\$\{\{ github.event_name \}\}/$ev}"
  g="${g//\$\{\{ github.ref \}\}/refs/heads/$br}"
  g="${g//\$\{\{ github.workflow \}\}/$wn}"
  printf '%s\n' "$g"
}
# group_exact GROUP: "yes" when every part of the group is known, "no" when a part (sabotage/plain, or an expression this script cannot resolve) is not visible through the API.
group_exact() { case "$1" in *"<"*">"*|*'${{'*) echo no ;; *) echo yes ;; esac; }
