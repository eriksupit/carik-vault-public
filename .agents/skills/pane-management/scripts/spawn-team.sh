#!/bin/bash
# Spawn an approved Peer-Brains (Session + Skills) team in Herdr from a roster JSON file.
# Usage: spawn-team.sh [--dry-run] [--allow-live] [--contract <contract.json>] [--anchor-pane <id>] [--monitor-pane] <roster.json | ->   (run from the project root)
#
# Validates the roster and scoped skills via brief-schema.py before touching the layout,
# optionally verifies the owner-approved Goal Contract in monitor/ledger.jsonl, renders
# one Session Brief (<state_dir>/briefs/<brain>.md + .json) and one sandbox profile per
# peer brain, launches each brain (omp, pi, or agy) under sandbox-exec, verifies agent
# kind / cwd / status via `herdr pane get`, writes the pane map, and sends the Session
# Brief handshake.
# Must run on macOS /bin/bash 3.2: no mapfile, no `set -u` (empty arrays).
set -o pipefail

SKILL_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)
REPORT_SH="$SKILL_DIR/scripts/report.sh"
SBPL_PROFILE_SH="$SKILL_DIR/scripts/sbpl-profile.sh"
GIT_CHILDREN_SH="$SKILL_DIR/scripts/git-children.sh"
BRIEF_SCHEMA_PY="$SKILL_DIR/scripts/brief-schema.py"
MONITOR_PY="$SKILL_DIR/scripts/reference-monitor.py"
PM_DENY_HERDR_SOCK="${PM_DENY_HERDR_SOCK:-1}"
PM_SBPL_FLOOR="${PM_SBPL_FLOOR:-0}"
# agy (Antigravity CLI): default model for agy brains without "model", and launch flags.
# AGY_FLAGS comes from a live spike: agy's own terminal sandbox nests sandbox-exec, which
# macOS refuses (`sandbox_apply: Operation not permitted`, every command exits 71), so it is
# disabled for the session; the outer sandbox-exec profile still enforces the write boundary.
AGY_DEFAULT_MODEL=gemini-4-hydrogen-medium
AGY_FLAGS=(--mode auto --settings '{"enableTerminalSandbox":false}')

die() { echo "spawn-team: $*" >&2; exit 1; }

case "$PM_DENY_HERDR_SOCK" in 0|1) ;; *) die "PM_DENY_HERDR_SOCK must be 0 or 1" ;; esac
case "$PM_SBPL_FLOOR" in 0|1) ;; *) die "PM_SBPL_FLOOR must be 0 or 1" ;; esac

dry_run=0
allow_live=0
contract_file=""
anchor_pane=""
monitor_pane=0
while [ $# -gt 0 ]; do
  case "$1" in
    --dry-run) dry_run=1; shift ;;
    --allow-live) allow_live=1; shift ;;
    --contract)
      [ $# -ge 2 ] || die "--contract requires a path"
      contract_file=$2; shift 2 ;;
    --anchor-pane)
      [ $# -ge 2 ] || die "--anchor-pane requires a pane id"
      anchor_pane=$2; shift 2 ;;
    --monitor-pane) monitor_pane=1; shift ;;
    -*)
      if [ "$1" = "-" ]; then break; fi
      die "unknown option: $1" ;;
    *) break ;;
  esac
done
[ $# -eq 1 ] || die "usage: spawn-team.sh [--dry-run] [--allow-live] [--contract <contract.json>] [--anchor-pane <id>] [--monitor-pane] <roster.json | ->"
roster=$1 from_stdin=0
if [ "$roster" = - ]; then
  stdin_roster=$(mktemp "${TMPDIR:-/tmp}/pm-roster.XXXXXX") || die "cannot create a temp roster"
  trap 'rm -f "$stdin_roster"' EXIT
  cat >"$stdin_roster"; roster=$stdin_roster from_stdin=1
fi
[ -f "$roster" ] || die "roster not found: $roster"
jq -e . "$roster" >/dev/null 2>&1 || die "roster is not valid JSON: $roster"
if [ -n "$contract_file" ]; then
  [ -f "$contract_file" ] || die "contract not found: $contract_file"
fi
cwd=$(pwd -P)

# ---------- 1a. Schema validation (jq, no side effects) ----------
errors=$(jq -r '
  def pathok: type == "string" and test("^[A-Za-z0-9._@+-][A-Za-z0-9._@+/-]*$")
              and (sub("/+$"; "") | . != "" and . != ".")
              and (split("/") | index("..") == null);
  def strlist: type == "array" and all(.[]; type == "string");
  . as $r
  | [
      (if ($r | has("supervisor")) then "legacy \"supervisor\" key rejected; use \"monitor\"" else empty end),
      (if ($r | has("agents")) then "legacy \"agents\" key rejected; use \"brains\"" else empty end),
      (if ($r.prefix | type) != "string" or ($r.prefix | test("^[a-z][a-z0-9]*(-[a-z0-9]+)*$") | not)
        then "prefix must be lowercase kebab-case" else empty end),
      (if ($r.state_dir | pathok) | not then "state_dir must be a relative path inside the project" else empty end),
      (if ($r.state_dir | type) == "string" and ($r.prefix | type) == "string" then
         ($r.state_dir | ascii_downcase | sub("^\\./"; "") | sub("/+$"; "")) as $sd
         | if ($sd == ".agents/memory" or ($sd | startswith(".agents/memory/"))) then
             "state_dir must not target .agents/memory/ (use .agents/sessions/runs/\($r.prefix)/state)"
           elif ($sd != (".agents/sessions/runs/" + ($r.prefix | ascii_downcase) + "/state")) then
             "state_dir must equal .agents/sessions/runs/\($r.prefix)/state (got \($r.state_dir | tojson))"
           else empty end
       else empty end),
      (if ($r.monitor.write | type) != "array" or ($r.monitor.write | length) == 0
        then "monitor.write must be a non-empty array" else empty end),
      (if ([$r.monitor.write[]? | strings | ascii_downcase | sub("^\\./"; "") | sub("/+$"; "")] | any(. == ".agents/memory" or startswith(".agents/memory/")))
        then "monitor.write must not target .agents/memory/" else empty end),
      (if ($r.brains | type) != "array" or ($r.brains | length) < 1 or ($r.brains | length) > 8
        then "brains must contain 1-8 entries (4 per tab, 2 tabs max)" else empty end),
      (if ([$r.monitor.write[]? | strings | ascii_downcase | sub("^\\./"; "") | sub("/+$"; "")] | any(. == ".git" or startswith(".git/")))
        then "monitor.write must not include .git/" else empty end),
      ($r.brains[]? | . as $b
        | (if ($b | has("role")) then "brain \($b.id // $b.role): legacy \"role\" key rejected; use \"id\" and \"skills\"" else empty end),
          (if ($b.id | type) != "string" or ($b.id | test("^[a-z0-9]+(-[a-z0-9]+)*$") | not)
             then "brain id \($b.id | tojson) must be kebab-case"
           elif ($b.id == "supervisor" or $b.id == "monitor") then "brain id \"\($b.id)\" is reserved"
           else empty end),
          (if ($b.engine | IN("omp", "pi", "agy")) | not
             then "brain \($b.id): engine must be omp, pi, or agy (got \($b.engine | tojson))" else empty end),
          (if (($b.skills | strlist) | not) or (($b.skills | length) == 0)
             then "brain \($b.id): skills must be a non-empty array of skill names" else empty end),
          (if (($b.objective // $b.description) | type) != "string" or (($b.objective // $b.description) == "")
             then "brain \($b.id): objective (or description) is required" else empty end),
          (if ($b.write | strlist) | not
             then "brain \($b.id): write must be an array of strings ([] means read-only)" else empty end),
          (if has("cache_write") and (($b.cache_write | strlist) | not)
             then "brain \($b.id): cache_write must be an array of relative dir paths" else empty end),
          (if has("forbidden") and (($b.forbidden | strlist) | not)
             then "brain \($b.id): forbidden must be an array of strings" else empty end),
          (if has("model") and (($b.model | type) != "string" or $b.model == "")
             then "brain \($b.id): model must be a non-empty string (omit it for the default)" else empty end),
          (if ($b.model | type) == "string" and ($b.model | test("^(antigravity/)?gemini-")) and $b.engine != "agy"
             then "brain \($b.id): Gemini model \($b.model) must run on engine agy (Antigravity CLI), not \($b.engine | tojson); set \"engine\": \"agy\" and a model id from `agy models`" else empty end)),
      (["monitor", ($r.brains[]?.id | strings)] | map("\($r.prefix)-\(.)")[]
        | select(test("^[a-z][a-z0-9_-]{0,31}$") | not)
        | "name \(.) violates herdr agent-name rule ^[a-z][a-z0-9_-]{0,31}$"),
      ([$r.brains[]?.id] | group_by(.) | map(select(length > 1)[0])[] | "duplicate brain id \(.)"),
      (([{o: "monitor", p: ($r.monitor.write[]?)}] + [$r.brains[]? as $b | {o: $b.id, p: ($b.write | arrays | .[])}] + [$r.brains[]? as $b | {o: $b.id, p: ($b.cache_write | arrays | .[])}])[]
        | select((.p | pathok) | not)
        | "\(.o): invalid write path \(.p | tojson) (relative, chars A-Za-z0-9._@+-/, no .., not the project root)")
    ]
  | .[]' "$roster")

# ---------- 1b. Path resolution, escape and overlap checks (on real paths) ----------
pm_resolve() { # pm_resolve <relative path> -> absolute physical path (symlinks followed for existing parts)
  local p="$cwd/${1%/}" rest=""
  while [ ! -e "$p" ]; do rest="/$(basename "$p")$rest"; p=$(dirname "$p"); done
  if [ -d "$p" ]; then echo "$(cd "$p" && pwd -P)$rest"
  else echo "$(cd "$(dirname "$p")" && pwd -P)/$(basename "$p")$rest"; fi
}
if [ -z "$errors" ]; then
  owners=() paths=()
  while IFS=$'\t' read -r o p; do
    r=$(pm_resolve "$p")
    case "$r/" in
      "$cwd"/?*) owners+=("$o"); paths+=("$r") ;;
      *) errors+=$'\n'"$o: write path $p resolves to $r, outside the project $cwd" ;;
    esac
  done < <(jq -r '(.monitor.write[] | "monitor\t\(.)"), (.brains[] | .id as $o | .write[] | "\($o)\t\(.)")' "$roster")
  for ((i = 0; i < ${#paths[@]}; i++)); do
    for ((j = i + 1; j < ${#paths[@]}; j++)); do
      [ "${owners[$i]}" = "${owners[$j]}" ] && continue
      x=${paths[$i]} y=${paths[$j]}
      if [ "$x" = "$y" ] || [ "${y#"$x"/}" != "$y" ] || [ "${x#"$y"/}" != "$x" ]; then
        errors+=$'\n'"write overlap: ${owners[$i]} owns ${x#"$cwd"/} and ${owners[$j]} owns ${y#"$cwd"/}"
      fi
    done
  done
  sd_raw=$(jq -r '.state_dir' "$roster")
  sd_clean=${sd_raw#./}; sd_clean=${sd_clean%/}
  cur_sd="$cwd" sd_sym=0
  IFS='/' read -r -a sd_parts <<<"$sd_clean"
  for part in "${sd_parts[@]}"; do
    cur_sd="$cur_sd/$part"
    if [ -L "$cur_sd" ]; then
      errors+=$'\n'"state_dir contains symlink component: $sd_raw"
      sd_sym=1; break
    fi
  done
  sd=$(pm_resolve "$sd_raw") inside=0
  if [ "$sd_sym" -eq 0 ] && [ "$sd" != "$cwd/$sd_clean" ]; then
    errors+=$'\n'"state_dir resolved path differs from lexical path: $sd_raw"
  fi
  for ((i = 0; i < ${#paths[@]}; i++)); do
    [ "${owners[$i]}" = monitor ] || continue
    { [ "$sd" = "${paths[$i]}" ] || [ "${sd#"${paths[$i]}"/}" != "$sd" ]; } && inside=1
  done
  [ $inside -eq 1 ] || errors+=$'\n'"state_dir must lie inside monitor.write (only the skill scripts write state_dir)"

  # RT-WB-H2: validate every cache_write[] entry for symlink escape, lexical equality, containment, and disjointness
  while IFS=$'\t' read -r o cp; do
    [ -n "$cp" ] || continue
    cp_clean=${cp#./}; cp_clean=${cp_clean%/}
    lex="$cwd/$cp_clean"
    cur_c="$cwd" sym_found=0
    IFS='/' read -r -a cp_parts <<<"$cp_clean"
    for part in "${cp_parts[@]}"; do
      cur_c="$cur_c/$part"
      if [ -L "$cur_c" ]; then
        errors+=$'\n'"$o: cache_write path $cp contains a symlink component ($cur_c)"
        sym_found=1
        break
      fi
    done
    [ $sym_found -eq 1 ] && continue
    rc=$(pm_resolve "$cp")
    case "$rc/" in
      "$cwd"/?*) ;;
      *) errors+=$'\n'"$o: cache_write path $cp resolves to $rc, outside the project $cwd"; continue ;;
    esac
    if [ "$rc" != "$lex" ]; then
      errors+=$'\n'"$o: cache_write path $cp resolves to $rc (differs from lexical path $lex)"
      continue
    fi
    if [ -e "$rc" ] && [ ! -d "$rc" ]; then
      errors+=$'\n'"$o: cache_write path $cp must be a directory, not a regular file"
      continue
    fi
    for ((i = 0; i < ${#paths[@]}; i++)); do
      x=${paths[$i]}
      if [ "$rc" = "$x" ] || [ "${rc#"$x"/}" != "$rc" ] || [ "${x#"$rc"/}" != "$x" ]; then
        errors+=$'\n'"$o: cache_write path $cp overlaps ${owners[$i]} write path ${x#"$cwd"/}"
      fi
    done
  done < <(jq -r '.brains[]? | .id as $o | .cache_write[]? | "\($o)\t\(.)"' "$roster")
fi
case "$cwd" in *'"'* | *'\'*) errors+=$'\n'"project path $cwd contains a quote or backslash; the sandbox profile cannot encode it" ;; esac
model_catalog() { # model_catalog <engine> -> one model id per line ("provider/model" for omp/pi)
  case $1 in
    omp) omp models 2>/dev/null | awk '/^[A-Za-z0-9][A-Za-z0-9 -]* \([0-9]+\)$/ { p = tolower($0); sub(/ \([0-9]+\)$/, "", p); gsub(/ +/, "-", p) } /^│ / { print p "/" $2 }' ;;
    pi)  pi --list-models 2>/dev/null | awk 'NR > 1 && NF >= 2 { print $1 "/" $2 }' ;;
    agy) agy models 2>/dev/null | awk -F'\t' 'NF >= 2 { print $1 }' ;;
  esac
}
catalog_cmd() { case $1 in omp) echo "omp models" ;; pi) echo "pi --list-models" ;; agy) echo "agy models" ;; esac; }
catalog_engine=""
while IFS=$'\t' read -r e m; do
  command -v "$e" >/dev/null || continue
  [ "$e" = "$catalog_engine" ] || { catalog=$(model_catalog "$e"); catalog_engine=$e; } # input is sorted by engine
  case $e in
    agy) grep -qxF "$m" <<<"$catalog" ;; # agy ids carry the effort (gemini-4-argon-high): exact match only
    *) base=${m%%:*}                     # omp/pi: allow a ":<thinking>" suffix
       case $base in
         */*) grep -qxF "$base" <<<"$catalog" ;;
         *)   grep -q "/$(sed 's/[.[\*^$]/\\&/g' <<<"$base")\$" <<<"$catalog" ;;
       esac ;;
  esac || errors+=$'\n'"model $m is not in the $e model catalog (check: $(catalog_cmd "$e"))"
done < <(jq -r --arg d "$AGY_DEFAULT_MODEL" '[.brains[]? | select(.engine | type == "string")
  | {e: .engine, m: (if .engine == "agy" and ((.model // "") == "") then $d else (.model // "") end)}
  | select(.m | type == "string" and . != "")] | sort_by(.e)[] | "\(.e)\t\(.m)"' "$roster" 2>/dev/null)

# ---------- 1c. Environment checks ----------
command -v sandbox-exec >/dev/null ||
  errors+=$'\n'"sandbox-exec not found: write boundaries are enforced with macOS sandbox-exec; this host is unsupported"
integrations=$(herdr integration status 2>/dev/null)
for e in $(jq -r '[.brains[]?.engine | strings] | unique[]' "$roster"); do
  command -v "$e" >/dev/null || errors+=$'\n'"engine $e is not installed (not on PATH)"
  hi=$e; [ "$e" = agy ] && hi=antigravity-cli # Herdr's integration id for the Antigravity CLI
  # Without Herdr's lifecycle integration the agent always reads as idle, which breaks waits and self-heal.
  grep -q "^$hi: current" <<<"$integrations" ||
    errors+=$'\n'"Herdr integration for $e is not current ($(grep "^$hi:" <<<"$integrations" | cut -d' ' -f2-3)); ask the owner to run: herdr integration install $hi"
done
git_top=$(git rev-parse --show-toplevel 2>/dev/null)
if [ -n "$git_top" ]; then
  [ "$(cd "$git_top" && pwd -P)" = "$cwd" ] ||
    errors+=$'\n'"run from the git toplevel $git_top (audit-writes.sh and git-write brains need it)"
  git_dirs=$( { git rev-parse --absolute-git-dir; (cd "$(git rev-parse --git-common-dir)" && pwd -P); } 2>/dev/null | sort -u)
else
  git_dirs=""
  jq -e '[.brains[]?.effects[]?] | index("git")' "$roster" >/dev/null 2>&1 &&
    errors+=$'\n'"roster has a git-write brain but $cwd is not a git repository"
fi

prefix=$(jq -r '.prefix' "$roster")
mon_name="$prefix-monitor"
names=()
while IFS= read -r line; do names+=("$line"); done < <(jq -r --arg p "$prefix" '.brains[]?.id | strings | "\($p)-\(.)"' "$roster")

anchor_id="${anchor_pane:-$HERDR_PANE_ID}"
if [ "$HERDR_ENV" = 1 ]; then
  if [ "$allow_live" -eq 0 ] || [ "$dry_run" -eq 0 ]; then
    live=$(herdr agent list 2>/dev/null | jq -r --arg me "$anchor_id" \
      '.result.agents[] | select(.pane_id != $me) | .name // empty')
    check_names=("${names[@]}")
    [ "$monitor_pane" -eq 1 ] && check_names=("$mon_name" "${names[@]}")
    for n in "${check_names[@]}"; do
      grep -qxF "$n" <<<"$live" && errors+=$'\n'"name $n is already used by another live agent"
    done
  fi
elif [ $dry_run -eq 0 ] && [ -z "$anchor_pane" ]; then
  errors+=$'\n'"not inside a Herdr pane (HERDR_ENV!=1)"
fi

errors=$(sed '/^$/d' <<<"$errors")
if [ -z "$errors" ] && [ -f "$BRIEF_SCHEMA_PY" ]; then
  m1_errs=$(python3 -B "$BRIEF_SCHEMA_PY" --repo-root "$cwd" --validate-roster "$roster" 2>&1) || errors+=$'\n'"$m1_errs"
  errors=$(sed '/^$/d' <<<"$errors")
fi
if [ -z "$errors" ] && [ $dry_run -eq 0 ]; then
  sd_check=$(jq -r '.state_dir' "$roster" | sed 's:^\./::; s:/*$::')
  for stale_art in run.env baseline.tsv pane-map.md; do
    if [ -e "$cwd/$sd_check/$stale_art" ] || [ -L "$cwd/$sd_check/$stale_art" ]; then
      errors+=$'\n'"stale state_dir $sd_check already contains prior run artifact ($stale_art); refuse reuse before contract consumption"
    fi
  done
  if [ -L "$cwd/$sd_check/roster.json" ]; then
    errors+=$'\n'"state_dir/roster.json must not be a symlink: $cwd/$sd_check/roster.json"
  elif [ $from_stdin -eq 1 ] && [ -e "$cwd/$sd_check/roster.json" ]; then
    errors+=$'\n'"stale state_dir $sd_check already contains roster.json; refuse stdin overwrite before contract consumption"
  fi
  for sub_d in briefs sandbox; do
    sub_p="$cwd/$sd_check/$sub_d"
    if [ -L "$sub_p" ]; then
      errors+=$'\n'"state_dir/$sub_d must not be a symlink: $sub_p"
    elif [ -d "$sub_p" ] && find "$sub_p" -type l -print -quit 2>/dev/null | grep -q .; then
      errors+=$'\n'"state_dir/$sub_d contains symlinked descendant: $sub_p"
    fi
  done
  errors=$(sed '/^$/d' <<<"$errors")
fi
if [ -z "$errors" ] && [ -n "$contract_file" ] && [ $dry_run -eq 0 ]; then
  c_errs=$(python3 -B "$MONITOR_PY" --repo-root "$cwd" --run-id "$prefix" --contract "$contract_file" --verify-approved 2>&1) || errors+=$'\n'"$c_errs"
  errors=$(sed '/^$/d' <<<"$errors")
fi
if [ -n "$errors" ]; then
  echo "ROSTER REJECTED — no pane was created:" >&2
  sed 's/^/  - /' <<<"$errors" >&2
  exit 2
fi

n=${#names[@]}
if [ $dry_run -eq 1 ]; then
  agy_git_brains=$(jq -r --arg p "$prefix" '.brains[]? | select(.engine == "agy" and ((.effects // [] | index("git")) != null)) | "\($p)-\(.id)"' "$roster")
  if [ -n "$agy_git_brains" ]; then
    while IFS= read -r ag_name; do
      [ -n "$ag_name" ] || continue
      echo "WARNING: brain $ag_name holds effects:[\"git\"] on engine \"agy\"; recommend \"omp\" or \"pi\" for git-owning brains (agy has no official --no-sandbox flag)." >&2
    done <<<"$agy_git_brains"
  fi
  if [ "$monitor_pane" -eq 1 ]; then
    echo "ROSTER OK (dry-run): $mon_name + $n brain(s): ${names[*]}"
  else
    echo "ROSTER OK (dry-run): $n brain(s): ${names[*]}"
  fi
  exit 0
fi

# Atomic per-prefix spawn lock + full pane/tab abort cleanup (live mode only)
state_dir=$(jq -r '.state_dir' "$roster" | sed 's:/*$::')
mkdir -p "$cwd/$state_dir" || die "cannot create $state_dir"
lock_dir="$cwd/$state_dir/.spawn.lock"
lock_held=0
created=()
created_tabs=()
layout_committed=0
cleaned_up=0

close_created_layout() {
  [ "$cleaned_up" -eq 1 ] && return 0
  cleaned_up=1
  local p t
  for p in "${created[@]}"; do
    [ -n "$p" ] && herdr pane close "$p" >/dev/null 2>&1
  done
  for t in "${created_tabs[@]}"; do
    [ -n "$t" ] && herdr tab close "$t" >/dev/null 2>&1
  done
}

release_spawn_lock() {
  if [ "$lock_held" -eq 1 ]; then
    local cur_pid=""
    [ -f "$lock_dir/pid" ] && cur_pid=$(tr -dc '0-9' <"$lock_dir/pid" 2>/dev/null)
    if [ "$cur_pid" = "$$" ]; then
      rm -rf "$lock_dir" 2>/dev/null || true
    fi
    lock_held=0
  fi
}

on_exit() {
  if [ "$layout_committed" -eq 0 ] && { [ ${#created[@]} -gt 0 ] || [ ${#created_tabs[@]} -gt 0 ]; }; then
    close_created_layout
  fi
  release_spawn_lock
  if [ -n "${stdin_roster:-}" ]; then
    rm -f "$stdin_roster" 2>/dev/null || true
  fi
}

on_signal() {
  local sig=$1
  layout_committed=0
  close_created_layout
  release_spawn_lock
  if [ "$sig" = "INT" ]; then exit 130; else exit 143; fi
}

trap 'on_exit' EXIT
trap 'on_signal INT' INT
trap 'on_signal TERM' TERM

acquire_spawn_lock() {
  if mkdir "$lock_dir" 2>/dev/null; then
    printf '%s\n' "$$" >"$lock_dir/pid"
    lock_held=1
    return 0
  fi
  local old_pid="" moved_dir="$lock_dir.stale.$$" moved_pid=""
  [ -f "$lock_dir/pid" ] && old_pid=$(tr -dc '0-9' <"$lock_dir/pid" 2>/dev/null)
  if [ -n "$old_pid" ] && ! kill -0 "$old_pid" 2>/dev/null; then
    if mv "$lock_dir" "$moved_dir" 2>/dev/null; then
      [ -f "$moved_dir/pid" ] && moved_pid=$(tr -dc '0-9' <"$moved_dir/pid" 2>/dev/null)
      if [ "$moved_pid" = "$old_pid" ] && ! kill -0 "$moved_pid" 2>/dev/null; then
        rm -rf "$moved_dir" 2>/dev/null || true
        if mkdir "$lock_dir" 2>/dev/null; then
          printf '%s\n' "$$" >"$lock_dir/pid"
          lock_held=1
          return 0
        fi
      else
        mv "$moved_dir" "$lock_dir" 2>/dev/null || true
      fi
    fi
  fi
  die "concurrent spawn already in progress for prefix '$prefix' (lock $lock_dir held by PID ${old_pid:-unknown}); no panes created"
}
acquire_spawn_lock

# HIGH 5: Revalidate stale artifacts AND linked descendants INSIDE the spawn lock BEFORE consuming approval
for stale_art in run.env baseline.tsv pane-map.md; do
  if [ -e "$cwd/$state_dir/$stale_art" ] || [ -L "$cwd/$state_dir/$stale_art" ]; then
    die "stale state_dir $state_dir already contains $stale_art; refuse reuse before contract consumption"
  fi
done
if [ -L "$cwd/$state_dir/roster.json" ]; then
  die "state_dir/roster.json must not be a symlink: $cwd/$state_dir/roster.json"
fi
if [ $from_stdin -eq 1 ] && [ -e "$cwd/$state_dir/roster.json" ]; then
  die "stale state_dir $state_dir already contains roster.json; refuse stdin overwrite before contract consumption"
fi
for sub_d in briefs sandbox; do
  sub_p="$cwd/$state_dir/$sub_d"
  if [ -L "$sub_p" ]; then
    die "state_dir/$sub_d must not be a symlink: $sub_p"
  fi
  if [ -d "$sub_p" ]; then
    if find "$sub_p" -type l -print -quit 2>/dev/null | grep -q .; then
      die "state_dir/$sub_d contains symlinked descendant: $sub_p"
    fi
  fi
done

# One-shot contract consumption (P5-APPROVAL): prevent replay of an already-consumed contract on a second launch
if [ -n "$contract_file" ]; then
  python3 -B "$MONITOR_PY" --repo-root "$cwd" --run-id "$prefix" --contract "$contract_file" --consume-approved >/dev/null ||
    die "failed to consume approved Goal Contract for $prefix"
fi

# ---------- 2. Run record, baseline, layout ----------
MON="$anchor_id"
[ -n "$MON" ] || die "no anchor pane id (set HERDR_PANE_ID or pass --anchor-pane <id>)"
mkdir -p "$state_dir/briefs" "$state_dir/sandbox" || die "cannot create $state_dir"
monitor_dir="$cwd/.agents/sessions/runs/$prefix/monitor"
if [ "$PM_DENY_HERDR_SOCK" = "1" ]; then
  mkdir -p "$monitor_dir" && chmod 700 "$monitor_dir" || die "cannot create monitor directory $monitor_dir"
fi
if [ $from_stdin -eq 1 ]; then
  python3 -B -c '
import os, pathlib, secrets, sys
src = pathlib.Path(sys.argv[1]).read_bytes()
dst = pathlib.Path(sys.argv[2])
if dst.is_symlink() or dst.exists():
    raise SystemExit(f"refusing to overwrite existing/linked {dst}")
tmp = dst.parent / f".roster.{os.getpid()}.{secrets.token_hex(6)}.tmp"
flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
fd = os.open(tmp, flags, 0o600)
try:
    with os.fdopen(fd, "wb") as f:
        f.write(src)
        f.flush()
        os.fsync(f.fileno())
    os.link(tmp, dst)
finally:
    try:
        os.unlink(tmp)
    except OSError:
        pass
' "$roster" "$cwd/$state_dir/roster.json" || die "cannot persist the roster no-clobber to $state_dir/roster.json"
  roster="$cwd/$state_dir/roster.json"
fi

# Render canonical Session Briefs (.json + .md) via brief-schema.py
render_args=(--repo-root "$cwd" --render-briefs "$roster" --out-dir "$cwd/$state_dir/briefs" --cwd "$cwd" --deny-herdr-sock "$PM_DENY_HERDR_SOCK")
[ -n "$contract_file" ] && render_args+=(--contract "$contract_file")
python3 -B "$BRIEF_SCHEMA_PY" "${render_args[@]}" || die "brief-schema.py --render-briefs failed"

# run.env + baseline.tsv feed audit-writes.sh, amend-brain.sh, and teardown-team.sh.
{
  echo "ANCHOR_PANE=$MON"
  echo "MONITOR_PANE=$MON"
  echo "MONITOR_RENAMED=$monitor_pane"
  echo "PM_SBPL_FLOOR=$PM_SBPL_FLOOR"
  echo "STARTED=$(date '+%Y-%m-%dT%H:%M:%S')"
  echo "CWD=$cwd"
  echo "BASE_HEAD=$( [ -n "$git_top" ] && git rev-parse HEAD 2>/dev/null)"
} >"$state_dir/run.env" || die "cannot write $state_dir/run.env"
: >"$state_dir/baseline.tsv"
if [ -n "$git_top" ]; then
  base_status_tmp=$(mktemp "${TMPDIR:-/tmp}/pm-base-status.XXXXXX") || die "cannot create temp status file"
  /bin/bash "$GIT_CHILDREN_SH" status "$cwd" --porcelain=v1 -z --untracked-files=all >"$base_status_tmp" || { rm -f "$base_status_tmp"; die "git-children status failed"; }
  while IFS= read -r -d '' e; do
    f=${e:3}
    if [ -e "$f" ]; then
      h=$(/bin/bash "$GIT_CHILDREN_SH" hash-object "$cwd" "$f") || { rm -f "$base_status_tmp"; die "git-children hash-object failed for $f"; }
    else
      h=DELETED
    fi
    printf '%s\t%s\n' "$f" "$h"
    case ${e:0:1} in R | C) IFS= read -r -d '' old && printf '%s\tDELETED\n' "$old" ;; esac
  done <"$base_status_tmp" >"$state_dir/baseline.tsv"
  rm -f "$base_status_tmp"
else
  python3 -B "$BRIEF_SCHEMA_PY" --snapshot-non-git "$roster" --cwd "$cwd" >"$state_dir/baseline.tsv" || die "non-git baseline snapshot failed"
fi

cleanup_layout() {
  close_created_layout
  die "layout failed: $1 (closed the panes and tabs created by this run)"
}
split() { # split <parent> <right|down> <ratio>; sets SPLIT_ID in the caller's shell
  local out
  out=$(herdr pane split --pane "$1" --direction "$2" --ratio "$3" --cwd "$cwd" --no-focus 2>&1) || cleanup_layout "$out"
  SPLIT_ID=$(jq -r '.result.pane.pane_id // empty' <<<"$out")
  [ -n "$SPLIT_ID" ] || cleanup_layout "no pane_id in split response: $out"
  created+=("$SPLIT_ID")
}

if [ "$monitor_pane" -eq 1 ]; then
  herdr pane rename "$MON" "$mon_name" >/dev/null || die "cannot rename monitor pane $MON"
  herdr agent rename "$MON" "$mon_name" >/dev/null 2>&1 ||
    echo "spawn-team: warning: monitor pane agent not renamed (agent not detected in $MON)" >&2
fi

# --ratio is the share kept by the pane being split (measured: 0.333 -> source keeps 1/3).
# Tab 1: monitor/launcher left, brains 1-4 in the right column (1 / 2 stacked / 3 thirds / 2x2).
n1=$n; [ $n1 -gt 4 ] && n1=4
split "$MON" right 0.5; a=$SPLIT_ID
case $n1 in
  1) panes=("$a") ;;
  2) split "$a" down 0.5; panes=("$a" "$SPLIT_ID") ;;
  3) split "$a" down 0.333; b=$SPLIT_ID; split "$b" down 0.5; panes=("$a" "$b" "$SPLIT_ID") ;;
  4) split "$a" right 0.5; b=$SPLIT_ID; split "$a" down 0.5; c=$SPLIT_ID; split "$b" down 0.5
     panes=("$a" "$b" "$c" "$SPLIT_ID") ;;   # top-left, top-right, bottom-left, bottom-right
esac
# Tab 2: agents 5-8 (1 full / 2 side by side / 3 = left + right stacked / 2x2).
n2=$((n - n1))
if [ $n2 -gt 0 ]; then
  out=$(herdr tab create --workspace "$HERDR_WORKSPACE_ID" --cwd "$cwd" --label "$prefix-team-2" --no-focus 2>&1) ||
    cleanup_layout "$out"
  t=$(jq -r '.result.tab.tab_id // empty' <<<"$out") r=$(jq -r '.result.root_pane.pane_id // empty' <<<"$out")
  [ -n "$t" ] && [ -n "$r" ] || cleanup_layout "no tab/root pane id in tab create response: $out"
  created_tabs+=("$t")
  created+=("$r")
  echo "TAB2=$t" >>"$state_dir/run.env"
  case $n2 in
    1) panes+=("$r") ;;
    2) split "$r" right 0.5; panes+=("$r" "$SPLIT_ID") ;;
    3) split "$r" right 0.5; b=$SPLIT_ID; split "$b" down 0.5; panes+=("$r" "$b" "$SPLIT_ID") ;;
    4) split "$r" right 0.5; b=$SPLIT_ID; split "$r" down 0.5; c=$SPLIT_ID; split "$b" down 0.5
       panes+=("$r" "$b" "$c" "$SPLIT_ID") ;;
  esac
fi

# ---------- 3. Session Brief, sandbox profile, launch, verification ----------
# Every brain is started first (launch_start), then all are awaited (launch_await), so engine
# boot and the agy brief turn run concurrently: a full team costs the slowest brain, not the sum.
launch_start() { # launch_start <pane> <engine> <profile> <tmp_dir> <state_dir> <shell-tail> <args...>; prints ok|start_failed:*
  # <shell-tail> is appended verbatim (already shell syntax); <args> are quoted with printf %q,
  # which bash 3.2 cannot apply to non-ASCII text (it emits invalid UTF-8 that herdr rejects).
  local pane=$1 engine=$2 profile=$3 tmp_dir=$4 eng_state=$5 tail=$6 cmd got a_kind a_status i
  shift 6
  if [ "$PM_SBPL_FLOOR" = "1" ]; then
    cmd="env -u SSH_AUTH_SOCK CARIK_PEER_RUN=$(printf %q "$prefix") TMPDIR=$(printf %q "$tmp_dir") PI_CODING_AGENT_DIR=$(printf %q "$eng_state/$engine") XDG_STATE_HOME=$(printf %q "$eng_state/state") XDG_CACHE_HOME=$(printf %q "$eng_state/cache") sandbox-exec -f $(printf %q "$profile") $engine"
  else
    cmd="env -u SSH_AUTH_SOCK CARIK_PEER_RUN=$(printf %q "$prefix") TMPDIR=$(printf %q "$tmp_dir") sandbox-exec -f $(printf %q "$profile") $engine"
  fi
  for a in "$@"; do cmd+=" $(printf %q "$a")"; done
  [ -n "$tail" ] && cmd+=" $tail"
  herdr pane run "$pane" "$cmd" >/dev/null 2>&1 || { echo "start_failed:pane_run"; return; }
  echo ok
}

launch_await() { # launch_await <pane> <engine> [posts_dir]; prints ok|not_ready:*|start_failed:*
  # agy runs its Session Brief as the first turn: only `working`/`done` prove it is signed in.
  # A signed-out or errored agy sits `idle`: echoed prompt text containing 'single word READY'
  # must never satisfy readiness; require a READY post file or a standalone READY reply line.
  local pane=$1 engine=$2 posts_dir=${3:-} max_loops=${PM_LAUNCH_AWAIT_LOOPS:-60} got a_kind a_status i
  for ((i = 0; i < max_loops; i++)); do
    got=$(herdr pane get "$pane" | jq -r '.result.pane | "\(.agent)|\(.agent_status)"')
    a_kind=${got%%|*} a_status=${got#*|}
    if [ "$a_kind" = "$engine" ]; then
      case $engine:$a_status in
        agy:working | agy:done) echo ok; return ;;
        agy:idle)
          if [ -n "$posts_dir" ] && [ -d "$posts_dir" ]; then
            if jq -se 'any(.[]; type == "object" and .status == "READY")' "$posts_dir"/*.json >/dev/null 2>&1; then
              echo ok; return
            fi
          fi
          got=$(herdr pane read "$pane" 2>/dev/null)
          grep -qi 'not signed in' <<<"$got" && { echo "not_ready:agy_not_signed_in"; return; }
          if grep -v 'single word READY' <<<"$got" | grep -Eq '^[[:space:]]*([>│•❯-][[:space:]]*)?READY[[:space:]]*$'; then
            echo ok; return
          fi ;;
        *:idle | *:done) echo ok; return ;;
        *:blocked) echo "not_ready:blocked"; return ;;
      esac
    fi
    sleep 1
  done
  if [ "$engine" = "agy" ] && [ "$a_kind" = "agy" ] && [ "$a_status" = "idle" ]; then
    echo "not_ready:agy_idle_no_ready"
    return
  fi
  echo "start_failed:timeout(agent=$a_kind,status=$a_status)"
}

results=()
l_engine=() l_model=() l_skills=() l_write=() l_start=() l_git_write=() l_profile=()
for ((i = 0; i < n; i++)); do
  a=$(jq -c ".brains[$i]" "$roster")
  name=${names[$i]} pane=${panes[$i]}
  engine=$(jq -r '.engine' <<<"$a")
  model=$(jq -r --arg d "$AGY_DEFAULT_MODEL" 'if .engine == "agy" and ((.model // "") == "") then $d else (.model // "") end' <<<"$a")
  skills_list=$(jq -r '.skills | join(", ")' <<<"$a")
  write_list=$(jq -r '.write | if length == 0 then "READ-ONLY" else join(", ") end' <<<"$a")
  card="$cwd/$state_dir/briefs/$name.md"
  profile="$cwd/$state_dir/sandbox/$name.sb"
  [ -f "$card" ] || die "missing rendered Session Brief: $card"

  git_write=0
  if jq -e '(.effects // [] | index("git") != null) and ((.write // [] | map(ascii_downcase | sub("^\\./"; "") | sub("/+$"; ""))) == [".git"])' <<<"$a" >/dev/null 2>&1; then
    git_write=1
  fi
  run_dir="$cwd/.agents/sessions/runs/$prefix/$name"
  host_cache="${HOME}/Library/Caches/carik-runs/$prefix/$name"
  mkdir -p "$run_dir/posts" "$run_dir/requests" "$run_dir/scratch" || die "cannot create run_dir $run_dir"
  mkdir -p "$host_cache/tmp" && chmod 700 "$host_cache" "$host_cache/tmp" || die "cannot create host_cache $host_cache"

  if [ "$PM_SBPL_FLOOR" = "1" ]; then
    mkdir -p "$host_cache/engine-state/omp" "$host_cache/engine-state/pi" "$host_cache/engine-state/state" "$host_cache/engine-state/cache" \
      && chmod 700 "$host_cache/engine-state" || die "cannot create engine state in $host_cache"
    # Seed per-engine state dir (mode 0700) with auth/config/extensions subset when present
    if [ "$engine" = "omp" ] && [ -d "${HOME}/.omp/agent" ]; then
      for f in agent.db config.yml models.db; do
        [ -f "${HOME}/.omp/agent/$f" ] && cp -p "${HOME}/.omp/agent/$f" "$host_cache/engine-state/omp/$f" && chmod 600 "$host_cache/engine-state/omp/$f"
      done
      [ -d "${HOME}/.omp/agent/extensions" ] && cp -R "${HOME}/.omp/agent/extensions" "$host_cache/engine-state/omp/extensions"
    elif [ "$engine" = "pi" ] && [ -d "${HOME}/.pi/agent" ]; then
      for f in auth.json settings.json models.json; do
        [ -f "${HOME}/.pi/agent/$f" ] && cp -p "${HOME}/.pi/agent/$f" "$host_cache/engine-state/pi/$f" && chmod 600 "$host_cache/engine-state/pi/$f"
      done
      [ -d "${HOME}/.pi/agent/extensions" ] && cp -R "${HOME}/.pi/agent/extensions" "$host_cache/engine-state/pi/extensions"
    fi
  fi
  control_args=(--deny-herdr-sock "$PM_DENY_HERDR_SOCK" --monitor-tty "${PM_MONITOR_TTY:-}")
  if [ "$PM_SBPL_FLOOR" = "1" ]; then
    allow_keychain_read=0
    agy_state_write=0
    if [ "$engine" = "agy" ]; then
      allow_keychain_read=1
      agy_state_write=1
    fi
    if [ "$git_write" = "1" ]; then
      allow_keychain_read=1
    fi
    sbpl_args=(--cwd "$cwd" --git-write "$git_write" --allow-keychain-read "$allow_keychain_read" --agy-state-write "$agy_state_write" --run-dir "$run_dir" --host-cache "$host_cache" --monitor-dir "$monitor_dir" "${control_args[@]}")
    while IFS= read -r p; do
      [ -n "$p" ] || continue
      case $(printf '%s' "${p%/}" | tr '[:upper:]' '[:lower:]') in .git | ./.git) continue ;; esac
      r=$(pm_resolve "$p")
      if [ "${p%/}" != "$p" ] || [ -d "$r" ]; then
        [ -e "$r" ] || mkdir -p "$r"
      else
        mkdir -p "$(dirname "$r")"
      fi
      sbpl_args+=(--write "$r")
    done < <(jq -r '.write[]' <<<"$a")
    while IFS= read -r cw; do
      [ -n "$cw" ] || continue
      rcw=$(pm_resolve "$cw")
      [ -e "$rcw" ] || mkdir -p "$rcw"
      sbpl_args+=(--cache-write "$rcw")
    done < <(jq -r '.cache_write[]? // empty' <<<"$a")
    while IFS= read -r g; do
      [ -n "$g" ] || continue
      sbpl_args+=(--git-dir "$g")
    done <<<"$git_dirs"
    /bin/bash "$SBPL_PROFILE_SH" "${sbpl_args[@]}" >"$profile" || die "cannot write sandbox profile $profile"
  else
    {
      echo "(version 1)"
      echo "(allow default)"
      echo "(deny file-write* (subpath \"$cwd\"))"
      while IFS= read -r p; do
        [ -n "$p" ] || continue
        case $(printf '%s' "${p%/}" | tr '[:upper:]' '[:lower:]') in .git | ./.git) continue ;; esac
        r=$(pm_resolve "$p")
        if [ "${p%/}" != "$p" ] || [ -d "$r" ]; then
          [ -e "$r" ] || mkdir -p "$r"
          echo "(allow file-write* (subpath \"$r\"))"
        else
          mkdir -p "$(dirname "$r")"
          echo "(allow file-write* (literal \"$r\"))"
        fi
      done < <(jq -r '.write[]' <<<"$a")
      while IFS= read -r cw; do
        [ -n "$cw" ] || continue
        rcw=$(pm_resolve "$cw")
        [ -e "$rcw" ] || mkdir -p "$rcw"
        echo "(allow file-write* (subpath \"$rcw\"))"
      done < <(jq -r '.cache_write[]? // empty' <<<"$a")
      if [ "$PM_DENY_HERDR_SOCK" = "1" ]; then
        echo "(allow file-write* (subpath \"$run_dir\"))"
        control_args+=(--monitor-dir "$monitor_dir")
      fi
      while IFS= read -r g; do
        [ -n "$g" ] || continue
        if [ "$git_write" = "1" ]; then
          echo "(deny file-write* (subpath \"$g\"))"
          echo "(allow file-write* (subpath \"$g/objects\"))"
          echo "(allow file-write* (subpath \"$g/refs\"))"
          echo "(allow file-write* (subpath \"$g/logs\"))"
          for gf in "index" "index.lock" "HEAD" "HEAD.lock" "ORIG_HEAD" "COMMIT_EDITMSG" "packed-refs" "packed-refs.lock" "FETCH_HEAD"; do
            echo "(allow file-write* (literal \"$g/$gf\"))"
          done
          echo "(deny file-write* (literal \"$g/config\"))"
          echo "(deny file-write* (literal \"$g/config.lock\"))"
          echo "(deny file-write* (literal \"$g/commondir\"))"
          echo "(deny file-write* (subpath \"$g/hooks\"))"
          echo "(deny file-write* (subpath \"$g/info\"))"
          echo "(deny file-write* (subpath \"$g/modules\"))"
        else
          echo "(deny file-write* (subpath \"$g\"))"
        fi
      done <<<"$git_dirs"
      /bin/bash "$SBPL_PROFILE_SH" --project-hardened --cwd "$cwd" --git-write "$git_write" "${control_args[@]}"
    } >"$profile" || die "cannot write sandbox profile $profile"
  fi

  tail=""
  case $engine in
    # agy has no system-prompt flag: the Session Brief becomes the first turn.
    agy) args=("${AGY_FLAGS[@]}")
         tail="-i \"\$(printf '%s\\n\\n' 'The Session Brief below is your system instruction for this entire session. Do not run any tools right now; reply with the single word READY and wait for the next instruction.'; cat $(printf %q "$card"))\"" ;;
    *) args=(--append-system-prompt "$card") ;;
  esac
  [ -n "$model" ] && args+=(--model "$model")

  herdr pane rename "$pane" "$name" >/dev/null
  l_engine[$i]=$engine l_model[$i]=${model:-default} l_skills[$i]=$skills_list l_write[$i]=$write_list l_git_write[$i]=$git_write l_profile[$i]=$profile
  l_start[$i]=$(launch_start "$pane" "$engine" "$profile" "$host_cache/tmp" "$host_cache/engine-state" "$tail" "${args[@]}")
done

for ((i = 0; i < n; i++)); do
  name=${names[$i]} pane=${panes[$i]} engine=${l_engine[$i]}
  st=${l_start[$i]}
  [ "$st" = ok ] && st=$(launch_await "$pane" "$engine" "$cwd/.agents/sessions/runs/$prefix/$name/posts")
  if [ "$st" = ok ] && [ "$engine" = agy ]; then
    [ "$(herdr pane get "$pane" | jq -r '.result.pane.agent_status')" = working ] ||
      herdr agent wait "$pane" --until working --timeout 15000 >/dev/null 2>&1
    herdr agent wait "$pane" --timeout 120000 >/dev/null 2>&1
    case $(herdr pane get "$pane" | jq -r '.result.pane.agent_status') in
      idle | done) ;;
      blocked) st="not_ready:blocked" ;;
      *) st="not_ready:brief_turn" ;;
    esac
  fi
  if [ "$st" = ok ]; then
    herdr agent rename "$pane" "$name" >/dev/null 2>&1 || st="rename_failed"
  fi
  if [ "$st" = ok ]; then
    got=$(herdr pane get "$pane" | jq -r '.result.pane | "\(.agent)|\(.cwd)"')
    g_agent=${got%%|*} g_cwd=${got#*|}
    g_cwd=$(cd "$g_cwd" 2>/dev/null && pwd -P || echo "$g_cwd")
    if [ "$g_agent" != "$engine" ]; then st="wrong_agent:$g_agent"
    elif [ "$g_cwd" != "$cwd" ]; then st="wrong_cwd:$g_cwd"
    elif [ "${l_git_write[$i]}" = "1" ]; then
      probe_git_dir=$(head -n 1 <<<"$git_dirs")
      probe_file="$probe_git_dir/objects/.pm-git-probe-$$-$i"
      if [ -z "$probe_git_dir" ] || ! sandbox-exec -f "${l_profile[$i]}" /bin/sh -c 'f="$1"; : > "$f" && rm -f "$f"' _ "$probe_file" >/dev/null 2>&1; then
        rm -f "$probe_file" 2>/dev/null || true
        st="not_ready:git_write_denied"
      else
        st=verified
      fi
    else st=verified
    fi
  fi
  results+=("$name|$pane|$engine|${l_model[$i]}|${l_skills[$i]}|${l_write[$i]}|$st")
done

# ---------- 4. Pane map (monitor/scripts are the only writer) ----------
map="$state_dir/pane-map.md"
{
  echo "# $prefix pane map"
  echo
  if [ "$monitor_pane" -eq 1 ]; then
    echo "Generated by spawn-team.sh on $(date '+%Y-%m-%d %H:%M:%S'). Monitor pane: \`$mon_name\` in \`$MON\`. cwd: \`$cwd\`. Roster: \`$roster\`."
  else
    echo "Generated by spawn-team.sh on $(date '+%Y-%m-%d %H:%M:%S'). Anchor pane: \`$MON\`. cwd: \`$cwd\`. Roster: \`$roster\`."
  fi
  echo
  echo "| Brain | Pane | Engine | Model | Scoped Skills | Write boundary | Launch check | Handshake |"
  echo "|---|---|---|---|---|---|---|---|"
  for r in "${results[@]}"; do
    IFS='|' read -r a_name a_pane a_engine a_model a_skills a_write a_status <<<"$r"
    echo "| $a_name | $a_pane | $a_engine | $a_model | $a_skills | $a_write | $a_status | pending |"
  done
} >"$map"

# ---------- 5. Handshake + wait for each handshake turn to settle ----------
handshaken=()
for r in "${results[@]}"; do
  IFS='|' read -r a_name a_pane _ _ a_skills a_write a_status <<<"$r"
  [ "$a_status" = verified ] || continue
  msg="[INITIAL HANDSHAKE] Run \"$prefix\": you are peer brain $a_name. Your Session Brief is loaded (source: $cwd/$state_dir/briefs/$a_name.md)."
  if [ "$PM_DENY_HERDR_SOCK" = "1" ]; then
    msg="$msg
Publish a new .json file by atomic rename into .agents/sessions/runs/$prefix/$a_name/posts/ containing status READY, position_change true, and an English body confirming your scoped skills ($a_skills), write boundary ($a_write), and file-post reporting. Do not edit any other files for this handshake. End your turn after publishing."
  else
    msg="$msg Do not edit any files for this handshake. Run this exact command; replace ONLY <summary>, copy everything else verbatim:
bash $REPORT_SH $MON $a_name \"STATUS: DONE — skills: $a_skills; write boundary: $a_write; report-back mandate accepted; <summary>\"
then end your turn."
  fi
  /bin/bash "$SKILL_DIR/scripts/send-prompt.sh" "$a_name" "$msg" && handshaken+=("$a_name")
done
for a_name in "${handshaken[@]}"; do
  herdr agent wait "$a_name" --timeout 180000 >/dev/null 2>&1
done

# ---------- 6. Summary ----------
layout_committed=1
if [ "$monitor_pane" -eq 1 ]; then
  echo "MONITOR $mon_name $MON"
else
  echo "ANCHOR $MON"
fi
for r in "${results[@]}"; do
  IFS='|' read -r a_name a_pane a_engine _ _ _ a_status <<<"$r"
  hs=no; printf '%s\n' "${handshaken[@]}" | grep -qxF "$a_name" && hs=sent
  final=$(herdr pane get "$a_pane" 2>/dev/null | jq -r '.result.pane.agent_status // "unknown"')
  echo "BRAIN $a_name $a_pane engine=$a_engine launch=$a_status handshake=$hs now=$final"
done
echo "PANE_MAP $map"
if [ "$PM_DENY_HERDR_SOCK" = "1" ]; then
  echo "NEXT: Run doorbell-broker.py for $prefix outside the sandbox. Verify READY posts for all launched brains."
else
  echo "NEXT: bash $SKILL_DIR/scripts/record-report.sh --inbox $roster   (repeat when a report notification arrives)"
fi
printf '%s\n' "${results[@]}" | grep -qv '|verified$' && exit 3
exit 0
