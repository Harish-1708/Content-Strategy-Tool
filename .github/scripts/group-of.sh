# FOLLOW-UP 70 item 13: group_of FILE EVENT -> the workflow's concurrency group ("none" when it has none). ${{ github.event_name }} is filled in with EVENT; any other expression is kept as written.
group_of() {
  [ -z "${1:-}" ] && { echo none; return; }
  g="$(sed -n '/^concurrency:/,/^[a-z]/p' "$1" | grep -m1 -E '^ +group:' | sed -E 's/^ +group: *//; s/["'"'"']//g; s/ *#.*$//')"
  [ -z "$g" ] && g="$(grep -m1 -E '^ +group: ' "$1" | sed -E 's/^ +group: *//; s/["'"'"']//g; s/ *#.*$//')"
  [ -z "$g" ] && { echo none; return; }
  ev="${2:-event}"; printf '%s\n' "${g//\$\{\{ github.event_name \}\}/$ev}"
}
