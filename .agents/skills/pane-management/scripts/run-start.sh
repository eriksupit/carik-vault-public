#!/bin/bash
# Out-of-sandbox launcher for Carik Reference Monitor (M1 Task 2.1).
# Usage: run-start.sh <run_id> <contract.json> [--sweep-stale] [--render-only] [--approve-sha <sha256>] [--spawn <roster.json>]
# Must be invoked from an unsandboxed owner shell (never inside a pane sandbox).
set -o pipefail

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
MONITOR_PY="$SCRIPT_DIR/reference-monitor.py"
SPAWN_TEAM_SH="$SCRIPT_DIR/spawn-team.sh"
die() { echo "run-start: $*" >&2; exit 1; }

[ $# -ge 2 ] || die "usage: run-start.sh <run_id> <contract.json> [--sweep-stale] [--render-only] [--approve-sha <sha256>] [--spawn <roster.json>]"
run_id=$1
contract=$2
shift 2

case "$run_id" in
  "" | "." | ".." | *[!A-Za-z0-9._-]*) die "invalid run_id: $run_id" ;;
esac
[ -f "$contract" ] || die "contract file not found: $contract"

sweep_stale=0
render_only=0
approve_sha=""
spawn_roster=""
while [ $# -gt 0 ]; do
  case "$1" in
    --sweep-stale) sweep_stale=1; shift ;;
    --render-only) render_only=1; shift ;;
    --approve-sha)
      [ $# -ge 2 ] || die "--approve-sha requires a sha256 hash"
      approve_sha=$2; shift 2 ;;
    --spawn)
      [ $# -ge 2 ] || die "--spawn requires a roster.json path"
      spawn_roster=$2; shift 2 ;;
    *) die "unknown option: $1" ;;
  esac
done
if [ "$render_only" -eq 1 ] && [ -n "$approve_sha" ]; then
  die "--render-only cannot be combined with --approve-sha"
fi
if [ -n "$spawn_roster" ]; then
  [ -f "$spawn_roster" ] || die "roster file not found: $spawn_roster"
  roster_prefix=$(jq -r '.prefix // empty' "$spawn_roster") || die "cannot read prefix from $spawn_roster"
  [ "$run_id" = "$roster_prefix" ] || die "run_id '$run_id' must equal roster prefix '$roster_prefix' (spawn-team.sh reads runs/<prefix>/monitor/ledger.jsonl)"
fi

# Refuse execution if already inside a nested sandbox-exec
if [ "$(uname -s)" = "Darwin" ]; then
  sandbox-exec -p '(version 1)(allow default)' /usr/bin/true >/dev/null 2>&1 ||
    die "refusing to start Reference Monitor inside a sandbox (run from owner shell)"
fi

# Interactive approvals require PM_DENY_HERDR_SOCK=1 so panes cannot forge monitor pane input
if [ "$render_only" -eq 0 ] && [ "${PM_DENY_HERDR_SOCK:-0}" != "1" ]; then
  die "refusing interactive approval loop without PM_DENY_HERDR_SOCK=1 (pass --render-only for preview)"
fi

cwd=$(pwd -P)
vault_slug=$(basename "$cwd")

if [ "$sweep_stale" -eq 1 ]; then
  # Sweep ONLY terminal runs belonging to THIS vault that have an explicit terminal.flag in monitor dir
  cache_root="${HOME}/Library/Caches/carik-runs"
  if [ -d "$cache_root" ]; then
    for old_run_dir in "$cwd/.agents/sessions/runs"/*; do
      [ -d "$old_run_dir" ] || continue
      old_id=$(basename "$old_run_dir")
      [ "$old_id" = "$run_id" ] && continue
      if [ -f "$old_run_dir/monitor/terminal.flag" ]; then
        rm -rf "$cache_root/$old_id" "$cache_root/$vault_slug-$old_id" 2>/dev/null || true
      fi
    done
  fi
fi

monitor_dir="$cwd/.agents/sessions/runs/$run_id/monitor"
mkdir -p "$monitor_dir" && chmod 700 "$monitor_dir" || die "cannot create $monitor_dir"

extra_args=()
[ "$render_only" -eq 1 ] && extra_args+=(--render-only)
[ -n "$approve_sha" ] && extra_args+=(--approve-sha "$approve_sha")
if [ -n "$spawn_roster" ] && [ "$render_only" -eq 0 ]; then
  python3 -B "$MONITOR_PY" --repo-root "$cwd" --run-id "$run_id" --contract "$contract" "${extra_args[@]}" || exit $?
  /bin/bash "$SPAWN_TEAM_SH" --contract "$contract" "$spawn_roster"
  exit $?
fi
exec python3 -B "$MONITOR_PY" --repo-root "$cwd" --run-id "$run_id" --contract "$contract" "${extra_args[@]}"
