#!/bin/bash
# Deliver one prompt to a herdr agent and confirm it was submitted.
# `herdr agent prompt` can leave text in the input box when Enter lands while the
# engine is still loading; the agent then stays idle forever. Confirm the agent
# started working and resend Enter (never the text) up to 3 times.
# Engines herdr has no state manifest for (e.g. omp: `herdr agent explain` shows
# `manifest: none`) always report idle, so for them "working" is read from the
# screen instead: a braille spinner (U+2800-U+28FF) in the bottom lines.
# Usage: send-prompt.sh <agent-or-pane> <text>   exit 0 = submitted, 1 = not submitted
SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
HERDR_HELPERS_PY="$SCRIPT_DIR/herdr_helpers.py"
set -u
target=$1 text=$2

# P5: herdr drops an agent's name when it re-detects the agent, while the pane label
# set by spawn-team.sh survives. Resolve via shared herdr_helpers.py (exact label lookup)
# and re-apply the agent name so later lookups work again.
if ! herdr agent get "$target" >/dev/null 2>&1; then
  pane=$(python3 -B "$HERDR_HELPERS_PY" resolve-pane "$target" 2>/dev/null || true)
  [ -n "$pane" ] || { echo "send-prompt: no agent or pane labelled $target" >&2; exit 1; }
  herdr agent rename "$pane" "$target" >/dev/null 2>&1 || true
  herdr agent get "$target" >/dev/null 2>&1 || target=$pane
fi

if herdr agent explain "$target" 2>/dev/null | grep -q '^manifest: none'; then
  started() {
    local i
    for ((i = 0; i < 12; i++)); do
      if herdr agent read "$target" 2>/dev/null | python3 -B "$HERDR_HELPERS_PY" has-spinner --tail-lines 4; then
        return 0
      fi
      sleep 0.5
    done
    return 1
  }
else
  started() { herdr agent wait "$target" --until working --timeout 6000 >/dev/null 2>&1; }
fi

agent_status_of() {
  local st=""
  st=$(herdr agent get "$target" 2>/dev/null | jq -r '.result.agent.agent_status // .result.agent.status // .result.pane.agent_status // empty' 2>/dev/null || true)
  if [ -z "$st" ]; then
    st=$(herdr pane get "$target" 2>/dev/null | jq -r '.result.pane.agent_status // empty' 2>/dev/null || true)
  fi
  printf '%s' "$st"
}

if [ "$(agent_status_of)" = "blocked" ]; then
  echo "send-prompt: $target is blocked; refusing to send prompt or Enter" >&2
  exit 2
fi

herdr agent prompt "$target" "$text" >/dev/null 2>&1 || { echo "send-prompt: prompt failed for $target" >&2; exit 1; }
for _ in 1 2 3; do
  started && exit 0
  st=$(agent_status_of)
  if [ "$st" = "working" ]; then
    exit 0
  fi
  if [ "$st" = "blocked" ]; then
    echo "send-prompt: $target is blocked; refusing to resend Enter" >&2
    exit 2
  fi
  if [ "$st" != "idle" ]; then
    echo "send-prompt: $target status is '${st:-unknown}' (not idle); refusing to resend Enter" >&2
    exit 1
  fi
  herdr agent send-keys "$target" Enter >/dev/null 2>&1
done
started && exit 0
[ "$(agent_status_of)" = "blocked" ] && { echo "send-prompt: $target is blocked" >&2; exit 2; }
echo "send-prompt: $target did not start working" >&2
exit 1
