#!/bin/bash
# Close every pane and tab of a peer-brain run spawned by spawn-team.sh — including any
# remaining panes labeled <prefix>-* and tabs labeled <prefix>-team-* — and clear the
# monitor pane name when renamed. Session Briefs, profiles, and the pane map stay.
# Usage: teardown-team.sh --owner-approved-teardown <roster.json>      (run from the project root)
# Compatible with macOS /bin/bash 3.2.
set -o pipefail

die() { echo "teardown-team: $*" >&2; exit 1; }
approved=0
if [ $# -eq 2 ] && [ "$1" = "--owner-approved-teardown" ]; then
  approved=1
  roster=$2
elif [ $# -eq 1 ]; then
  die "refused (INC-0028): explicit --owner-approved-teardown flag required after owner instruction"
else
  die "usage: teardown-team.sh --owner-approved-teardown <roster.json>"
fi
[ "$approved" -eq 1 ] || die "owner approval flag missing"
[ -f "$roster" ] || die "roster not found: $roster"
state_dir=$(jq -r '.state_dir // empty' "$roster" | sed 's:/*$::') || die "cannot read $roster"
prefix=$(jq -r '.prefix // empty' "$roster") || die "cannot read prefix from $roster"
[ -n "$state_dir" ] && [ -n "$prefix" ] || die "roster missing state_dir or prefix: $roster"
map="$state_dir/pane-map.md" run="$state_dir/run.env"

mon=""
monitor=""
mon_renamed=""
tab2=""
if [ -f "$run" ]; then
  tab2=$(sed -n 's/^TAB2=//p' "$run")
  mon=$(sed -n 's/^ANCHOR_PANE=//p' "$run")
  monitor=$(sed -n 's/^MONITOR_PANE=//p' "$run")
  [ -n "$mon" ] || mon=$monitor
  mon_renamed=$(sed -n 's/^MONITOR_RENAMED=//p' "$run")
fi

closed_panes=" "
close_pane_once() {
  local p=$1
  [ -n "$p" ] || return 0
  if [ "$p" = "$mon" ] || [ "$p" = "$monitor" ] || [ "$p" = "${HERDR_PANE_ID:-}" ]; then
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
  herdr pane list | jq -e --arg tab "$t" --arg anchor "$mon" --arg monitor "$monitor" \
    --arg current "${HERDR_PANE_ID:-}" '
    .result.panes | type == "array" and all(.[];
      (.pane_id != $anchor and .pane_id != $monitor and .pane_id != $current)
      or (.tab_id != null and .tab_id != $tab))' >/dev/null || {
    echo "keeping protected or unverifiable tab $t" >&2
    return 0
  }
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

can_remove_lock() {
  local lock=$1 dir=".agents/sessions/runs/$prefix" ledger panes result rc
  [[ "$prefix" =~ ^[a-z][a-z0-9]*(-[a-z0-9]+)*$ ]] || return 1
  [ "${state_dir#./}" = "$dir/state" ] && [ ! -L .git ] && [ ! -L "$lock" ] || return 1
  [ "$(cd "$dir/monitor" && pwd -P)" = "$(pwd -P)/$dir/monitor" ] || return 1
  ledger="$dir/monitor/closure-ledger.jsonl"
  [ -f "$dir/monitor/terminal.flag" ] && [ ! -L "$dir/monitor/terminal.flag" ] &&
    [ -f "$ledger" ] && [ ! -L "$ledger" ] || return 1
  jq -es --arg run "$prefix" --slurpfile roster "$roster" '
    [.[] | select(.run_id == $run and .event == "terminal")] as $rows |
    [$roster[0].brains[].id | "\($run)-\(.)"] as $expected |
    ($expected | length) > 0 and ($rows | length) > 0 and
    all($rows[]; (.registered_brains | type == "array") and
      (.state == "DONE" or .state == "ABANDONED" or .state == "BLOCKED")) and
    (($expected + [$rows[].registered_brains[]]) - [$rows[].author] | length) == 0
  ' "$ledger" >/dev/null || return 1
  panes=$(herdr pane list) || return 1
  jq -e --argjson labels "$expected_labels_json" --arg ids "$closed_panes" '
    .result.panes | type == "array" and all(.[];
      (.pane_id | type == "string") and (.pane_id as $id | $ids | split(" ") | index($id) == null)
      and (.label as $name | $labels | index($name) == null))' <<<"$panes" >/dev/null || return 1
  result=$(pgrep -x git 2>&1); rc=$?
  [ "$rc" = 1 ] && [ -z "$result" ] || return 1
  command -v lsof >/dev/null || return 1
  result=$(lsof "$lock" 2>&1); rc=$?
  [ "$rc" = 1 ] && [ -z "$result" ]
}

for lock in .git/index.lock .git/HEAD.lock; do
  [ -e "$lock" ] || [ -L "$lock" ] || continue
  # Do not unlink a replacement lock acquired while the ownership checks ran.
  if [ -f "$lock" ] && inode=$(ls -di "$lock" | awk '{print $1}') && [ -n "$inode" ] &&
     can_remove_lock "$lock" && [ "$inode" = "$(ls -di "$lock" | awk '{print $1}')" ] && rm -- "$lock"; then
    echo "removed stale $lock"
  else
    echo "owner-action: after manually verifying closure and lock ownership, run: rm $lock" >&2
  fi
done

if [ -n "$mon" ] && [ "$mon_renamed" != "0" ]; then
  herdr pane rename "$mon" --clear >/dev/null 2>&1
  herdr agent rename "$mon" --clear >/dev/null 2>&1
  echo "run torn down; monitor pane $mon names cleared"
else
  echo "run torn down for prefix $prefix"
fi
