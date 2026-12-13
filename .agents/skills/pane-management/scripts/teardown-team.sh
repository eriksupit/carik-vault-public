#!/bin/bash
# Close every pane and tab of a peer-brain run spawned by spawn-team.sh — including any
# remaining panes labeled <prefix>-* and tabs labeled <prefix>-team-* — and clear the
# monitor pane name when renamed. Session Briefs, profiles, and the pane map stay.
# Usage: teardown-team.sh <roster.json>      (run from the project root)
# Compatible with macOS /bin/bash 3.2.
set -o pipefail

die() { echo "teardown-team: $*" >&2; exit 1; }
[ $# -eq 1 ] || die "usage: teardown-team.sh <roster.json>"
roster=$1
[ -f "$roster" ] || die "roster not found: $roster"
state_dir=$(jq -r '.state_dir // empty' "$roster" | sed 's:/*$::') || die "cannot read $roster"
prefix=$(jq -r '.prefix // empty' "$roster") || die "cannot read prefix from $roster"
[ -n "$state_dir" ] && [ -n "$prefix" ] || die "roster missing state_dir or prefix: $roster"
map="$state_dir/pane-map.md" run="$state_dir/run.env"

mon=""
mon_renamed=""
tab2=""
if [ -f "$run" ]; then
  tab2=$(sed -n 's/^TAB2=//p' "$run")
  mon=$(sed -n 's/^ANCHOR_PANE=//p' "$run")
  [ -n "$mon" ] || mon=$(sed -n 's/^MONITOR_PANE=//p' "$run")
  mon_renamed=$(sed -n 's/^MONITOR_RENAMED=//p' "$run")
fi

closed_panes=" "
close_pane_once() {
  local p=$1
  [ -n "$p" ] || return 0
  if { [ -n "$mon" ] && [ "$p" = "$mon" ]; } || { [ -n "${HERDR_PANE_ID:-}" ] && [ "$p" = "$HERDR_PANE_ID" ]; }; then
    return 0
  fi
  case "$closed_panes" in *" $p "*) return 0 ;; esac
  closed_panes="${closed_panes}${p} "
  herdr pane close "$p" >/dev/null 2>&1 && echo "closed pane $p" || echo "pane $p already gone"
}

closed_tabs=" "
close_tab_once() {
  local t=$1
  [ -n "$t" ] || return 0
  case "$closed_tabs" in *" $t "*) return 0 ;; esac
  closed_tabs="${closed_tabs}${t} "
  herdr tab close "$t" >/dev/null 2>&1 && echo "closed tab $t" || echo "tab $t already gone"
}

if [ -f "$map" ]; then
  for p in $(awk -F'|' 'NR > 6 && $3 != "" { gsub(/ /, "", $3); print $3 }' "$map"); do
    close_pane_once "$p"
  done
fi

# Sweep ONLY exact roster pane labels (<prefix>-<id>, plus <prefix>-monitor when MONITOR_RENAMED=1)
inc_mon=false
[ "$mon_renamed" = "1" ] && inc_mon=true
expected_labels_json=$(jq -c --arg pre "${prefix}-" --argjson inc_mon "$inc_mon" '
  [(.brains[]?.id | strings | "\($pre)\(.)")] + (if $inc_mon then ["\($pre)monitor"] else [] end)
' "$roster")
while IFS= read -r p; do
  [ -n "$p" ] || continue
  close_pane_once "$p"
done < <(herdr pane list 2>/dev/null | jq -r --argjson allowed "$expected_labels_json" '
  .result.panes[]? | select((.label // "") as $l | ($allowed | index($l)) != null) | .pane_id // empty
')

# Close TAB2 from run.env plus ONLY exact tab label <prefix>-team-2 via herdr tab list
[ -n "$tab2" ] && close_tab_once "$tab2"
while IFS= read -r t; do
  [ -n "$t" ] || continue
  close_tab_once "$t"
done < <(herdr tab list 2>/dev/null | jq -r --arg exact "${prefix}-team-2" '
  .result.tabs[]? | select((.label // .title // "") == $exact) | .tab_id // empty
')

if [ -n "$mon" ] && [ "$mon_renamed" != "0" ]; then
  herdr pane rename "$mon" --clear >/dev/null 2>&1
  herdr agent rename "$mon" --clear >/dev/null 2>&1
  echo "run torn down; monitor pane $mon names cleared"
else
  echo "run torn down for prefix $prefix"
fi
