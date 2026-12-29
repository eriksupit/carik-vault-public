#!/bin/bash
# Attribute every file change made since the team was spawned to a roster owner.
# Usage: audit-writes.sh <roster.json>      (run from the project root = git toplevel)
#
# Peer brains run in sandboxes that can only write their own leased paths, so a change
# outside every brain boundary and outside the monitor's state_dir can only
# come from an unsandboxed principal or a human: that is reported as a VIOLATION.
# Covered: working-tree changes (tracked, untracked, deleted, renamed) and files
# changed by commits since spawn. Pre-existing dirty files are ignored unless
# their content changed after spawn (baseline = state_dir/baseline.tsv).
# Exit 0 = no violation; 5 = violation(s); 1 = usage/IO error.
set -o pipefail

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
GIT_CHILDREN_SH="$SCRIPT_DIR/git-children.sh"
BRIEF_SCHEMA_PY="$SCRIPT_DIR/brief-schema.py"
GIT_BIN="/usr/bin/git"

die() { echo "audit-writes: $*" >&2; exit 1; }
[ $# -eq 1 ] || die "usage: audit-writes.sh <roster.json>"
roster=$1
[ -f "$roster" ] || die "roster not found: $roster"
state_dir=$(jq -r '.state_dir' "$roster" | sed 's:/*$::')
run="$state_dir/run.env" baseline="$state_dir/baseline.tsv"
[ -f "$run" ] && [ -f "$baseline" ] || die "missing $run or $baseline (written by spawn-team.sh)"
CWD=$(sed -n 's/^CWD=//p' "$run") BASE_HEAD=$(sed -n 's/^BASE_HEAD=//p' "$run")
[ "$(pwd -P)" = "$CWD" ] || die "run from the project root $CWD"
top=$("$GIT_BIN" -c core.fsmonitor= -c core.hooksPath=/dev/null rev-parse --show-toplevel 2>/dev/null || true)
if [ -n "$top" ]; then
  [ "$(cd "$top" && pwd -P)" = "$CWD" ] || die "project root must be the git toplevel"
elif [ -n "$BASE_HEAD" ]; then
  die "run.env records BASE_HEAD=$BASE_HEAD but $CWD is not a git repository"
fi

norm() { local p=${1#./}; echo "${p%/}"; }
owners=() areas=() cache_areas=()
# Each brain's sandbox also owns its own run dir (posts/requests/scratch, written by
# spawn-team.sh's profile) and the monitor owns the run's monitor/ ledger dir.
while IFS=$'\t' read -r o p; do owners+=("$o"); areas+=("$(norm "$p")"); done < <(jq -r '
  .prefix as $px | ".agents/sessions/runs/\($px)" as $runs |
  (.monitor.write[] | "monitor\t\(.)"), ("monitor\t\(.state_dir)"), ("monitor\t\($runs)/monitor"),
  (.brains[] | .id as $o | "\($o)\t\($runs)/\($px)-\($o)"),
  (.brains[] | .id as $o | .write[] | select(. != ".git/" and . != ".git") | "\($o)\t\(.)")' "$roster")
while IFS= read -r cp; do
  [ -n "$cp" ] && cache_areas+=("$(norm "$cp")")
done < <(jq -r '.brains[]?.cache_write[]? // empty' "$roster")

is_cache_path() {
  local f=$1 i ca
  for ((i = 0; i < ${#cache_areas[@]}; i++)); do
    ca=${cache_areas[$i]}
    if [ "$f" = "$ca" ] || [ "${f#"$ca"/}" != "$f" ]; then
      return 0
    fi
  done
  return 1
}

owner_of() { # owner_of <relative path> -> brain id / monitor, or empty
  local f=$1 i a best="" bestlen=0
  for ((i = 0; i < ${#areas[@]}; i++)); do
    a=${areas[$i]}
    if [ "$f" = "$a" ] || [ "${f#"$a"/}" != "$f" ]; then
      [ ${#a} -gt $bestlen ] && { best=${owners[$i]}; bestlen=${#a}; }
    fi
  done
  echo "$best"
}
content_id() {
  if [ ! -e "$1" ]; then echo DELETED; return 0; fi
  local cid
  cid=$(/bin/bash "$GIT_CHILDREN_SH" hash-object "$CWD" "$1") || die "git-children hash-object failed for $1"
  echo "$cid"
}

if [ -z "$top" ]; then
  [ -f "$BRIEF_SCHEMA_PY" ] || die "missing brief-schema.py for non-git audit: $BRIEF_SCHEMA_PY"
  live_tmp=$(mktemp "${TMPDIR:-/tmp}/pm-audit-live.XXXXXX") || die "cannot create temp file"
  trap 'rm -f "$live_tmp"' EXIT
  python3 -B "$BRIEF_SCHEMA_PY" --snapshot-non-git "$roster" --cwd "$CWD" >"$live_tmp" || die "non-git vault snapshot failed"

  changed=$(python3 -B -c '
import pathlib, sys
def load(p):
    out = {}
    for line in pathlib.Path(p).read_text(encoding="utf-8").splitlines():
        if not line or "\t" not in line:
            continue
        rel, h = line.split("\t", 1)
        out[rel] = h
    return out
base = load(sys.argv[1])
live = load(sys.argv[2])
for k in sorted(set(base) | set(live)):
    if base.get(k) != live.get(k):
        print(k)
' "$baseline" "$live_tmp") || die "non-git baseline diff failed"

  violations=0 checked=0
  while IFS= read -r f; do
    [ -n "$f" ] || continue
    f=$(norm "$f")
    checked=$((checked + 1))
    o=$(owner_of "$f")
    if [ -z "$o" ]; then
      echo "VIOLATION $f (outside every brain boundary and monitor state_dir)"
      violations=$((violations + 1))
    else
      echo "OK $f -> $o"
    fi
  done <<<"$changed"

  echo "AUDIT checked=$checked violations=$violations"
  [ $violations -eq 0 ] || exit 5
  exit 0
fi

status_tmp=$(mktemp "${TMPDIR:-/tmp}/pm-audit-status.XXXXXX") || die "cannot create temp file"
trap 'rm -f "$status_tmp"' EXIT
/bin/bash "$GIT_CHILDREN_SH" status "$CWD" --porcelain=v1 -z --untracked-files=all >"$status_tmp" || die "git-children status failed"

diff_out=""
head=$("$GIT_BIN" -c core.fsmonitor= -c core.hooksPath=/dev/null rev-parse HEAD 2>/dev/null) || die "git rev-parse HEAD failed"
if [ -n "$BASE_HEAD" ] && [ -n "$head" ] && [ "$head" != "$BASE_HEAD" ]; then
  diff_out=$(/bin/bash "$GIT_CHILDREN_SH" diff-names "$CWD" "$BASE_HEAD" "$head") || die "git-children diff-names failed"
fi

changed=$(
  {
    while IFS= read -r -d '' e; do
      echo "${e:3}"
      if [ "${e:0:1}" = R ] || [ "${e:0:1}" = C ]; then IFS= read -r -d '' old && echo "$old"; fi
    done
  } <"$status_tmp"
  if [ -n "$diff_out" ]; then printf '%s\n' "$diff_out"; fi
)

violations=0 checked=0
while IFS= read -r f; do
  [ -n "$f" ] || continue
  f=$(norm "$f")
  base=$(awk -F'\t' -v p="$f" '$1 == p { print $2 }' "$baseline")
  if [ -n "$base" ] && [ "$base" = "$(content_id "$f")" ]; then continue; fi
  if is_cache_path "$f" && ! "$GIT_BIN" -c core.fsmonitor= -c core.hooksPath=/dev/null ls-files --error-unmatch -- "$f" >/dev/null 2>&1; then
    echo "CACHE_IGNORED $f"
    continue
  fi
  checked=$((checked + 1))
  o=$(owner_of "$f")
  if [ -z "$o" ]; then
    echo "VIOLATION $f (outside every brain boundary and monitor state_dir)"
    violations=$((violations + 1))
  else
    echo "OK $f -> $o"
  fi
done < <(sort -u <<<"$changed")

# CG-3 / H1: Inspect staged index and every pending commit in BASE_HEAD..HEAD for private-path leaks
is_private_rel() {
  local low
  low=$(printf '%s' "$(norm "$1")" | tr '[:upper:]' '[:lower:]')
  case "$low" in
    .agents/incidents/.gitkeep) return 1 ;;
    .agents/harness|.agents/harness/*|*/.agents/harness|*/.agents/harness/*) return 0 ;;
    .agents/incidents.md|.agents/incidents|.agents/incidents/*|.obsidian/appearance.json) return 0 ;;
    *) return 1 ;;
  esac
}

while IFS=$'\t' read -r st p1 p2; do
  [ -n "$st" ] || continue
  for p in "$p1" "$p2"; do
    [ -n "$p" ] || continue
    if is_private_rel "$p"; then
      low=$(printf '%s' "$(norm "$p")" | tr '[:upper:]' '[:lower:]')
      if [ "$st" = "D" ] && [ "$low" = ".agents/incidents.md" ]; then
        continue
      fi
      echo "VIOLATION staged private path $p (status $st)"
      violations=$((violations + 1))
    fi
  done
done < <("$GIT_BIN" -c core.fsmonitor= -c core.hooksPath=/dev/null diff --cached --name-status 2>/dev/null)

if [ -n "$BASE_HEAD" ] && [ -n "$head" ] && [ "$head" != "$BASE_HEAD" ]; then
  while IFS= read -r c; do
    [ -n "$c" ] || continue
    while IFS=$'\t' read -r st p1 p2; do
      [ -n "$st" ] || continue
      for p in "$p1" "$p2"; do
        [ -n "$p" ] || continue
        if is_private_rel "$p"; then
          low=$(printf '%s' "$(norm "$p")" | tr '[:upper:]' '[:lower:]')
          if [ "$st" = "D" ] && [ "$low" = ".agents/incidents.md" ]; then
            continue
          fi
          echo "VIOLATION commit $c private path $p (status $st)"
          violations=$((violations + 1))
        fi
      done
    done < <("$GIT_BIN" -c core.fsmonitor= -c core.hooksPath=/dev/null diff-tree --no-commit-id --name-status -r "$c" 2>/dev/null)
  done < <("$GIT_BIN" -c core.fsmonitor= -c core.hooksPath=/dev/null rev-list "$BASE_HEAD..$head" 2>/dev/null)
fi

echo "AUDIT checked=$checked violations=$violations"
[ $violations -eq 0 ] || exit 5
exit 0
