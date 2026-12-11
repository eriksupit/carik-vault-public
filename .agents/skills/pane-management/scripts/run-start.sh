#!/bin/bash
# Out-of-sandbox launcher for Carik Reference Monitor (M1 Task 2.1).
# Usage: run-start.sh <run_id> <contract.json> [--sweep-stale]
# Must be invoked from an unsandboxed owner shell (never inside a pane sandbox).
set -o pipefail

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
MONITOR_PY="$SCRIPT_DIR/reference-monitor.py"
die() { echo "run-start: $*" >&2; exit 1; }

[ $# -ge 2 ] || die "usage: run-start.sh <run_id> <contract.json> [--sweep-stale]"
run_id=$1
contract=$2
shift 2

case "$run_id" in
  "" | *[!A-Za-z0-9._-]*) die "invalid run_id: $run_id" ;;
esac
[ -f "$contract" ] || die "contract file not found: $contract"

# Refuse execution if already inside a nested sandbox-exec
if [ "$(uname -s)" = "Darwin" ]; then
  sandbox-exec -p '(version 1)(allow default)' /usr/bin/true >/dev/null 2>&1 ||
    die "refusing to start Reference Monitor inside a sandbox (run from owner shell)"
fi

if [ "$1" = "--sweep-stale" ]; then
  cache_root="${HOME}/Library/Caches/carik-runs"
  if [ -d "$cache_root" ]; then
    find "$cache_root" -mindepth 1 -maxdepth 1 -type d ! -name "$run_id" -exec rm -rf {} + 2>/dev/null || true
  fi
fi

cwd=$(pwd -P)
monitor_dir="$cwd/.agents/sessions/runs/$run_id/monitor"
mkdir -p "$monitor_dir" && chmod 700 "$monitor_dir" || die "cannot create $monitor_dir"

exec python3 -B "$MONITOR_PY" --repo-root "$cwd" --run-id "$run_id" --contract "$contract"
