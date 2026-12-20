#!/bin/bash
# Amend one live peer brain's engine/model in place without closing its pane or regenerating
# its SBPL boundary (P6).
# Usage: amend-brain.sh <roster.json> <brain-id-or-full-name> --engine <omp|pi|agy> [--model <model>] [--contract <contract.json>]
# Compatible with macOS /bin/bash 3.2.
set -o pipefail

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
BRIEF_SCHEMA_PY="$SCRIPT_DIR/brief-schema.py"
SPAWN_TEAM_SH="$SCRIPT_DIR/spawn-team.sh"
SEND_PROMPT_SH="$SCRIPT_DIR/send-prompt.sh"
HERDR_HELPERS_PY="$SCRIPT_DIR/herdr_helpers.py"
PM_DENY_HERDR_SOCK="${PM_DENY_HERDR_SOCK:-1}"
PM_SBPL_FLOOR="${PM_SBPL_FLOOR:-0}"
AGY_DEFAULT_MODEL=gemini-4-hydrogen-medium
AGY_FLAGS=(--mode auto --settings '{"enableTerminalSandbox":false}')

die() { echo "amend-brain: $*" >&2; exit 1; }

[ $# -ge 2 ] || die "usage: amend-brain.sh <roster.json> <brain-id-or-full-name> [--engine <omp|pi|agy>] [--model <model>] [--contract <contract.json>]"
roster=$1
brain_arg=$2
shift 2

[ -f "$roster" ] || die "roster not found: $roster"
jq -e . "$roster" >/dev/null 2>&1 || die "roster is not valid JSON: $roster"

new_engine=""
new_model=""
model_set=0
contract_file=""
while [ $# -gt 0 ]; do
  case "$1" in
    --engine)
      [ $# -ge 2 ] || die "--engine requires a value"
      new_engine=$2; shift 2 ;;
    --model)
      [ $# -ge 2 ] || die "--model requires a value"
      new_model=$2; model_set=1; shift 2 ;;
    --contract)
      [ $# -ge 2 ] || die "--contract requires a path"
      contract_file=$2; shift 2 ;;
    *) die "unknown option: $1" ;;
  esac
done

[ -n "$new_engine" ] || [ "$model_set" -eq 1 ] || die "provide at least --engine or --model"
if [ -n "$new_engine" ]; then
  case "$new_engine" in omp|pi|agy) ;; *) die "unsupported engine: $new_engine" ;; esac
fi
if [ -n "$contract_file" ]; then
  [ -f "$contract_file" ] || die "contract not found: $contract_file"
fi

cwd=$(pwd -P)
prefix=$(jq -r '.prefix // empty' "$roster") || die "cannot read prefix from $roster"
state_dir=$(jq -r '.state_dir // empty' "$roster" | sed 's:^\./::; s:/*$::') || die "cannot read state_dir from $roster"
[ -n "$prefix" ] && [ -n "$state_dir" ] || die "roster missing prefix or state_dir"
sd_lower=$(printf '%s' "$state_dir" | tr '[:upper:]' '[:lower:]')
case "$sd_lower" in
  .agents/memory|.agents/memory/*)
    die "roster state_dir must not target .agents/memory/ (got $state_dir); use .agents/sessions/runs/$prefix/state" ;;
esac
expected_sd=".agents/sessions/runs/$prefix/state"
if [ "$sd_lower" != "$(printf '%s' "$expected_sd" | tr '[:upper:]' '[:lower:]')" ]; then
  die "roster state_dir must equal $expected_sd (got $state_dir)"
fi
cur_sd="$cwd"
IFS='/' read -r -a sd_parts <<<"$state_dir"
for part in "${sd_parts[@]}"; do
  cur_sd="$cur_sd/$part"
  [ ! -L "$cur_sd" ] || die "roster state_dir contains symlink component: $state_dir"
done

short_id="$brain_arg"
case "$brain_arg" in
  "${prefix}-"*) short_id="${brain_arg#"${prefix}-"}" ;;
esac
full_name="${prefix}-${short_id}"

idx=$(jq -r --arg id "$short_id" '[.brains[] | .id] | index($id) // empty' "$roster")
[ -n "$idx" ] || die "brain '$brain_arg' not found in $roster"

cur_engine=$(jq -r --argjson i "$idx" '.brains[$i].engine' "$roster")
eff_engine="${new_engine:-$cur_engine}"

# RT-WB-M2 & RT-WB-M3: Resolve pane, check profile, and enforce run floor mode BEFORE mutating roster/briefs
map="$cwd/$state_dir/pane-map.md"
run_env="$cwd/$state_dir/run.env"
profile="$cwd/$state_dir/sandbox/$full_name.sb"
[ -f "$profile" ] || die "existing sandbox profile not found: $profile"

run_floor=""
[ -f "$run_env" ] && run_floor=$(sed -n 's/^PM_SBPL_FLOOR=//p' "$run_env" 2>/dev/null)
eff_floor="${run_floor:-$PM_SBPL_FLOOR}"
if grep -Fq '(deny file-write* (subpath "/"))' "$profile" 2>/dev/null; then
  eff_floor=1
fi
if [ "$eff_floor" = "1" ]; then
  if [ "$cur_engine" = "agy" ] && [ "$eff_engine" != "agy" ]; then
    die "cannot amend floor-mode brain from agy to $eff_engine in place (existing profile grants agy state-write/Keychain access); respawn the brain instead"
  fi
  if [ "$eff_engine" = "agy" ]; then
    if [ "$cur_engine" != "agy" ] \
       || ! grep -Eq '^\(allow file-read\* \(subpath ".*Library/Keychains"\)\)$' "$profile" 2>/dev/null \
       || ! grep -Fq '(allow mach-lookup (global-name "com.apple.SecurityServer")' "$profile" 2>/dev/null \
       || ! grep -Eq '^\(allow file-write\* \(subpath ".*\.gemini/antigravity-cli"\)\)$' "$profile" 2>/dev/null; then
      die "existing floor sandbox profile $profile lacks agy Keychain/state rules or cannot switch from $cur_engine to agy in place; respawn the brain instead"
    fi
  fi
fi

pane_id=$(python3 -B "$HERDR_HELPERS_PY" resolve-pane "$full_name" --pane-map "$map" 2>/dev/null) || true
[ -n "$pane_id" ] || die "could not resolve live pane_id for $full_name via Herdr label or $map"

# Backup original roster and write amended copy atomically
roster_bak=$(mktemp "${TMPDIR:-/tmp}/pm-amend-bak.XXXXXX") || die "cannot create backup temp file"
roster_tmp=$(mktemp "${TMPDIR:-/tmp}/pm-amend-new.XXXXXX") || { rm -f "$roster_bak"; die "cannot create temp roster"; }
cp "$roster" "$roster_bak" || { rm -f "$roster_bak" "$roster_tmp"; die "cannot back up $roster"; }
cleanup_tmp() { rm -f "$roster_bak" "$roster_tmp" 2>/dev/null || true; }
trap cleanup_tmp EXIT

restore_roster_and_briefs() {
  cp "$roster_bak" "$roster" 2>/dev/null || true
  local restore_args=(--repo-root "$cwd" --render-briefs "$roster" --out-dir "$cwd/$state_dir/briefs" --cwd "$cwd" --deny-herdr-sock "$PM_DENY_HERDR_SOCK")
  [ -n "$contract_file" ] && restore_args+=(--contract "$contract_file")
  python3 -B "$BRIEF_SCHEMA_PY" "${restore_args[@]}" >/dev/null 2>&1 || true
}

jq --argjson i "$idx" \
   --arg eng "$eff_engine" \
   --arg mod "$new_model" \
   --argjson mset "$model_set" \
   --arg agy_def "$AGY_DEFAULT_MODEL" '
  .brains[$i].engine = $eng
  | if $mset == 1 then
      if $mod == "" then del(.brains[$i].model) else .brains[$i].model = $mod end
    elif ($eng == "agy" and ((.brains[$i].model // "") == "")) then
      .brains[$i].model = $agy_def
    else . end
' "$roster" >"$roster_tmp" || die "failed to update roster JSON"

# Validate amended roster while team is live (--dry-run --allow-live)
if ! PM_SBPL_FLOOR="$eff_floor" /bin/bash "$SPAWN_TEAM_SH" --dry-run --allow-live "$roster_tmp"; then
  die "amended roster failed validation; original $roster unchanged"
fi

mv "$roster_tmp" "$roster" || { cp "$roster_bak" "$roster"; die "failed to replace $roster"; }

# Re-render Session Briefs
render_args=(--repo-root "$cwd" --render-briefs "$roster" --out-dir "$cwd/$state_dir/briefs" --cwd "$cwd" --deny-herdr-sock "$PM_DENY_HERDR_SOCK")
[ -n "$contract_file" ] && render_args+=(--contract "$contract_file")
if ! python3 -B "$BRIEF_SCHEMA_PY" "${render_args[@]}"; then
  restore_roster_and_briefs
  die "brief-schema.py --render-briefs failed; restored original $roster"
fi

card="$cwd/$state_dir/briefs/$full_name.md"
[ -f "$card" ] || { restore_roster_and_briefs; die "rendered Session Brief not found: $card"; }

# RT-WB-M3: Stop old engine and wait until pane agent clears before relaunching
wait_loops="${PM_AMEND_WAIT_LOOPS:-15}"
grace_loops="${PM_AMEND_AGY_GRACE_LOOPS:-$wait_loops}"
old_exited=0
g_agent=""
g_status=""
poll_old_exit() {
  local max_loops=$1 w got
  for ((w = 0; w < max_loops; w++)); do
    got=$(herdr pane get "$pane_id" 2>/dev/null | jq -r 'if (.result.pane | type) == "object" then "\(.result.pane.agent // "")|\(.result.pane.agent_status // "")" else "err|err" end' 2>/dev/null) || got="err|err"
    [ -n "$got" ] || got="err|err"
    g_agent=${got%%|*} g_status=${got#*|}
    case "$g_agent:$g_status" in
      err:* | *:err) ;;
      *:exited | *:dead | shell:* | bash:* | zsh:*)
        old_exited=1
        return 0
        ;;
    esac
    sleep 0.5
  done
  return 1
}

if [ "$cur_engine" = "agy" ]; then
  if herdr pane send-text "$pane_id" /exit >/dev/null 2>&1 && herdr pane send-keys "$pane_id" Enter >/dev/null 2>&1; then
    poll_old_exit "$grace_loops" || true
  fi
  if [ "$old_exited" -ne 1 ]; then
    herdr pane send-keys "$pane_id" C-c >/dev/null 2>&1 || true
    herdr pane send-keys "$pane_id" C-d >/dev/null 2>&1 || true
    poll_old_exit "$wait_loops" || true
  fi
else
  herdr pane send-keys "$pane_id" C-c >/dev/null 2>&1 || true
  herdr pane send-keys "$pane_id" C-d >/dev/null 2>&1 || true
  poll_old_exit "$wait_loops" || true
fi
if [ "$old_exited" -ne 1 ]; then
  restore_roster_and_briefs
  die "old engine (${g_agent:-unknown}) did not exit in pane $pane_id; restored original $roster"
fi

# Relaunch in the same pane with the same SBPL profile
host_cache="${HOME}/Library/Caches/carik-runs/$prefix/$full_name"
mkdir -p "$host_cache/tmp" && chmod 700 "$host_cache" "$host_cache/tmp" || { restore_roster_and_briefs; die "cannot prepare $host_cache"; }
eff_model=$(jq -r --argjson i "$idx" --arg d "$AGY_DEFAULT_MODEL" 'if .brains[$i].engine == "agy" and ((.brains[$i].model // "") == "") then $d else (.brains[$i].model // "") end' "$roster")
skills_list=$(jq -r --argjson i "$idx" '.brains[$i].skills | join(", ")' "$roster")
write_list=$(jq -r --argjson i "$idx" '.brains[$i].write | if length == 0 then "READ-ONLY" else join(", ") end' "$roster")

tail=""
case "$eff_engine" in
  agy)
    args=("${AGY_FLAGS[@]}")
    tail="-i \"\$(printf '%s\\n\\n' 'The Session Brief below is your system instruction for this entire session. Do not run any tools right now; reply with the single word READY and wait for the next instruction.'; cat $(printf %q "$card"))\""
    ;;
  *)
    args=(--append-system-prompt "$card")
    ;;
esac
[ -n "$eff_model" ] && args+=(--model "$eff_model")

if [ "$eff_floor" = "1" ]; then
  cmd="env -u SSH_AUTH_SOCK CARIK_PEER_RUN=$(printf %q "$prefix") TMPDIR=$(printf %q "$host_cache/tmp") PI_CODING_AGENT_DIR=$(printf %q "$host_cache/engine-state/$eff_engine") XDG_STATE_HOME=$(printf %q "$host_cache/engine-state/state") XDG_CACHE_HOME=$(printf %q "$host_cache/engine-state/cache") sandbox-exec -f $(printf %q "$profile") $eff_engine"
else
  cmd="env -u SSH_AUTH_SOCK CARIK_PEER_RUN=$(printf %q "$prefix") TMPDIR=$(printf %q "$host_cache/tmp") sandbox-exec -f $(printf %q "$profile") $eff_engine"
fi
for a in "${args[@]}"; do cmd+=" $(printf %q "$a")"; done
[ -n "$tail" ] && cmd+=" $tail"

herdr pane rename "$pane_id" "$full_name" >/dev/null 2>&1 || true
if ! herdr pane run "$pane_id" "$cmd" >/dev/null 2>&1; then
  restore_roster_and_briefs
  die "herdr pane run failed for $full_name ($pane_id); restored original $roster"
fi

# RT-WB-M3: Verify the pane's agent kind actually switched to eff_engine before handshake
switched=0
last_agent=""
last_status=""
for ((w = 0; w < wait_loops; w++)); do
  got=$(herdr pane get "$pane_id" 2>/dev/null | jq -r 'if (.result.pane | type) == "object" then "\(.result.pane.agent // "")|\(.result.pane.agent_status // "")" else "err|err" end' 2>/dev/null) || got="err|err"
  [ -n "$got" ] || got="err|err"
  last_agent=${got%%|*} last_status=${got#*|}
  if [ "$last_agent" = "$eff_engine" ]; then
    case "$last_status" in
      idle | done | working)
        switched=1
        break
        ;;
      blocked | dead | exited)
        break
        ;;
    esac
  fi
  sleep 0.5
done
if [ "$switched" -ne 1 ]; then
  restore_roster_and_briefs
  die "engine switch verification failed for $full_name ($pane_id): expected '$eff_engine', observed agent='${last_agent:-none}' status='${last_status:-none}'; restored original $roster"
fi

herdr agent rename "$pane_id" "$full_name" >/dev/null 2>&1 || true

# Send Session Brief handshake via send-prompt.sh
msg="[INITIAL HANDSHAKE] Run \"$prefix\": you are peer brain $full_name (amended to engine=$eff_engine model=${eff_model:-default}). Your Session Brief is loaded (source: $card).
Publish a new .json file by atomic rename into .agents/sessions/runs/$prefix/$full_name/posts/ containing status READY, position_change true, and an English body confirming your scoped skills ($skills_list), write boundary ($write_list), and file-post reporting. Do not edit any other files for this handshake. End your turn after publishing."
hs="failed"
if /bin/bash "$SEND_PROMPT_SH" "$full_name" "$msg"; then
  hs="sent"
fi

# Update pane-map.md atomically
if [ -f "$map" ]; then
  map_tmp=$(mktemp "${TMPDIR:-/tmp}/pm-map.XXXXXX") || die "cannot create temp pane-map"
  awk -F'|' -v b="$full_name" -v p="$pane_id" -v e="$eff_engine" -v m="${eff_model:-default}" -v sk="$skills_list" -v wr="$write_list" -v hs="$hs" '
    BEGIN { updated = 0 }
    {
      if (NF >= 9) {
        c1 = $2; gsub(/^[ \t]+|[ \t]+$/, "", c1)
        if (c1 == b) {
          printf "| %s | %s | %s | %s | %s | %s | amended | %s |\n", b, p, e, m, sk, wr, hs
          updated = 1
          next
        }
      }
      print $0
    }
  ' "$map" >"$map_tmp" && mv "$map_tmp" "$map" || { rm -f "$map_tmp"; die "failed to update $map"; }
fi

echo "AMENDED $full_name $pane_id engine=$eff_engine model=${eff_model:-default} handshake=$hs"
[ "$hs" = "sent" ] || exit 3
exit 0
