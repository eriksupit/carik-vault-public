#!/bin/bash
# macOS Seatbelt (SBPL) profile generator for Carik pane-management.
# --legacy-denies emits only control denies to append to the project-scoped profile.
# A full profile emits rules in strict last-match order:
#   1. (version 1) + (allow default)
#   2. Base root write deny: (deny file-write* (subpath "/"))
#   3. Signal isolation + credential read denies + keychain mach-lookup denies + unix-socket denies
#   4. Explicit write allowlists (own run dir, host-cache, write_set, safe .git allowlist when --git-write 1,
#      device literals, optional inbox when PM_DENY_HERDR_SOCK=0)
#   5. FINAL explicit denies LAST (monitor-tty read+write, .git/config+hooks+info+commondir+modules,
#      monitor ledger/state, shared engine/skill/LaunchAgents dirs, and inbox when PM_DENY_HERDR_SOCK=1)
# Compatible with macOS /bin/bash 3.2.
set -o pipefail

die() { echo "sbpl-profile: $*" >&2; exit 1; }

pm_realpath() {
  # Resolves symlinks including leaf symlinks; falls back to parent resolution for non-existent tails.
  local p=$1 rest="" resolved=""
  while [ ! -e "$p" ] && [ ! -L "$p" ] && [ "$p" != "/" ] && [ "$p" != "." ]; do
    rest="/$(basename "$p")$rest"
    p=$(dirname "$p")
  done
  if [ -e "$p" ] || [ -L "$p" ]; then
    resolved=$(/usr/bin/perl -MCwd -e 'my $r = Cwd::abs_path($ARGV[0]); print defined($r) ? $r : "";' "$p" 2>/dev/null)
    if [ -n "$resolved" ]; then
      echo "${resolved}${rest}"
      return 0
    fi
  fi
  if [ -d "$p" ]; then
    echo "$(cd "$p" && pwd -P)$rest"
  elif [ -e "$p" ]; then
    echo "$(cd "$(dirname "$p")" && pwd -P)/$(basename "$p")$rest"
  else
    echo "$1"
  fi
}

sbpl_escape() {
  local s=$1
  s=${s//\\/\\\\}
  s=${s//\"/\\\"}
  printf '%s' "$s"
}

pm_resolve_home_rel() {
  # Strictly validate a home-relative path for opt-in SBPL exceptions:
  # reject empty/absolute/.. paths, reject any symlink component under canonical home_dir,
  # and require resolved path to equal exact canonical home_dir/rel.
  local rel=$1 real_home cur part resolved expected old_ifs
  [ -n "$rel" ] || die "empty home-relative path"
  case "$rel" in
    /* | *..* ) die "unsafe home-relative path: $rel" ;;
  esac
  real_home=$(pm_realpath "$home_dir")
  [ -n "$real_home" ] && [ "${real_home#/}" != "$real_home" ] || die "cannot canonicalize home_dir: $home_dir"
  real_home="${real_home%/}"
  cur="$real_home"
  old_ifs=$IFS
  IFS='/'
  set -f
  for part in $rel; do
    [ -n "$part" ] || continue
    cur="$cur/$part"
    if [ -L "$cur" ]; then
      set +f
      IFS=$old_ifs
      die "symlink component refused in scoped home exception: $cur (from $rel)"
    fi
  done
  set +f
  IFS=$old_ifs
  resolved=$(pm_realpath "$real_home/$rel")
  expected="$real_home/$rel"
  if [ -z "$resolved" ] || [ "$resolved" != "$expected" ]; then
    die "scoped home exception path mismatch: $rel -> ${resolved:-<empty>} (expected $expected)"
  fi
  printf '%s' "$resolved"
}

emit_herdr_socket_denies() {
  local real_herdr sock_name sock_link sock_real
  real_herdr=$(pm_realpath "$home_dir/.config/herdr")
  sock_link="$real_herdr/herdr.sock.agent"
  echo "(deny network-outbound (remote unix-socket (literal \"$(sbpl_escape "$sock_link")\")))"
  echo '(deny network-outbound (remote unix-socket (regex #"^/private/tmp/com\.apple\.launchd\.[^/]+/Listeners$")))'
  if [ "$deny_herdr_sock" = "1" ]; then
    echo "(deny network-outbound (remote unix-socket (subpath \"$(sbpl_escape "$real_herdr")\")))"
  fi
  for sock_name in herdr.sock.agent herdr.sock herdr-client.sock; do
    [ "$sock_name" = herdr.sock.agent ] || [ "$deny_herdr_sock" = "1" ] || continue
    sock_link="$real_herdr/$sock_name"
    sock_real=$(pm_realpath "$sock_link")
    if [ "$sock_real" != "$sock_link" ]; then
      echo "(deny network-outbound (remote unix-socket (literal \"$(sbpl_escape "$sock_real")\")))"
    fi
  done
}

emit_control_denies() {
  local path allow_canon allow_real allow_esc allow_real_esc
  [ -n "$cwd" ] || die "--cwd is required to emit .agents/allow-external denies"
  allow_canon="${cwd%/}/.agents/allow-external"
  allow_real=$(pm_realpath "$allow_canon")
  allow_esc=$(sbpl_escape "$allow_canon")
  echo "(deny file-write* (literal \"$allow_esc\"))"
  echo "(deny file-link (literal \"$allow_esc\"))"
  if [ -n "$allow_real" ] && [ "$allow_real" != "$allow_canon" ]; then
    allow_real_esc=$(sbpl_escape "$allow_real")
    echo "(deny file-write* (literal \"$allow_real_esc\"))"
    echo "(deny file-link (literal \"$allow_real_esc\"))"
  fi
  if [ -n "$monitor_tty" ]; then
    path=$(sbpl_escape "$(pm_realpath "$monitor_tty")")
    echo "(deny file-read* (literal \"$path\"))"
    echo "(deny file-write* (literal \"$path\"))"
  fi
  if [ -n "$monitor_dir" ]; then
    echo "(deny file-write* (subpath \"$(sbpl_escape "$(pm_realpath "$monitor_dir")")\"))"
  fi
  if [ "$deny_herdr_sock" = "1" ]; then
    path=$(sbpl_escape "$(pm_realpath "$inbox_dir")")
    if [ "$legacy_denies" = "0" ]; then
      echo "(deny file-read* (subpath \"$path\"))"
    fi
    echo "(deny file-write* (subpath \"$path\"))"
  fi
}

cwd=""
git_write=0
allow_keychain_read=0
agy_state_write=0
run_dir=""
host_cache=""
pty_path=""
monitor_tty=""
monitor_dir=""
deny_herdr_sock="${PM_DENY_HERDR_SOCK:-1}"
inbox_dir="${PANE_MANAGEMENT_STATE:-$HOME/.local/state/pane-management}"
home_dir="${HOME:-/Users/unknown}"
test_fixture=0
legacy_denies=0
project_hardened=0
writes=()
cache_writes=()
git_dirs=()

while [ $# -gt 0 ]; do
  case $1 in
    --test-fixture) test_fixture=1; shift ;;
    --legacy-denies) legacy_denies=1; shift ;;
    --project-hardened) project_hardened=1; shift ;;
    --cwd) cwd=$2; shift 2 ;;
    --git-write) git_write=$2; shift 2 ;;
    --allow-keychain-read) allow_keychain_read=$2; shift 2 ;;
    --agy-state-write) agy_state_write=$2; shift 2 ;;
    --run-dir) run_dir=$2; shift 2 ;;
    --host-cache) host_cache=$2; shift 2 ;;
    --write) writes+=("$2"); shift 2 ;;
    --cache-write) cache_writes+=("$2"); shift 2 ;;
    --git-dir) git_dirs+=("$2"); shift 2 ;;
    --pty) pty_path=$2; shift 2 ;;
    --monitor-tty) monitor_tty=$2; shift 2 ;;
    --monitor-dir) monitor_dir=$2; shift 2 ;;
    --deny-herdr-sock) deny_herdr_sock=$2; shift 2 ;;
    --inbox-dir) inbox_dir=$2; shift 2 ;;
    --home) home_dir=$2; shift 2 ;;
    *) die "unknown argument: $1" ;;
  esac
done

if [ "$test_fixture" -eq 1 ]; then
  cwd=$(pwd -P)
  git_write=0
  allow_keychain_read=0
  agy_state_write=0
  run_dir="$cwd/.agents/sessions/runs/m0-fixture/brain-a"
  host_cache="$home_dir/Library/Caches/carik-runs/m0-fixture/brain-a"
  monitor_dir="$cwd/.agents/sessions/runs/m0-fixture/monitor"
  writes=("$cwd/work")
  git_dirs=("$cwd/.git")
fi

case "$git_write" in 0|1) ;; *) die "--git-write must be 0 or 1" ;; esac
case "$allow_keychain_read" in 0|1) ;; *) die "--allow-keychain-read must be 0 or 1" ;; esac
case "$agy_state_write" in 0|1) ;; *) die "--agy-state-write must be 0 or 1" ;; esac
case "$deny_herdr_sock" in 0|1) ;; *) die "PM_DENY_HERDR_SOCK must be 0 or 1" ;; esac

if [ "$legacy_denies" = "1" ]; then
  if [ "$deny_herdr_sock" = "1" ]; then
    emit_herdr_socket_denies
  fi
  legacy_denies=1
  emit_control_denies
  exit $?
fi

if [ "$project_hardened" = "1" ]; then
  echo "; --- Project-hardened credential read denies & sensitive write denies (H6, R4) ---"
  for cred in ".ssh" ".aws" ".gnupg" ".netrc" ".git-credentials" ".docker/config.json" ".config/gh"; do
    rc=$(pm_realpath "$home_dir/$cred")
    echo "(deny file-read* (subpath \"$(sbpl_escape "$rc")\"))"
  done
  echo '(deny file-read* (regex #"/\.env([^/]*)$"))'
  if [ "$git_write" = "1" ]; then
    for ghf in ".config/gh/hosts.yml" ".config/gh/config.yml"; do
      rgf=$(pm_resolve_home_rel "$ghf") || exit 1
      echo "(allow file-read* (literal \"$(sbpl_escape "$rgf")\"))"
    done
  fi
  for sw in ".claude" ".codex" "Library/LaunchAgents" ".zshrc" ".bashrc" ".zprofile" ".bash_profile" ".profile"; do
    rsw=$(pm_realpath "$home_dir/$sw")
    echo "(deny file-write* (subpath \"$(sbpl_escape "$rsw")\"))"
  done
  if [ "$deny_herdr_sock" = "1" ]; then
    emit_herdr_socket_denies
  fi
  legacy_denies=1
  emit_control_denies
  exit $?
fi

[ -n "$cwd" ] || die "--cwd is required (or pass --test-fixture)"
[ -n "$run_dir" ] || die "--run-dir is required"
[ -n "$host_cache" ] || die "--host-cache is required"

real_run=$(pm_realpath "$run_dir")
real_cache=$(pm_realpath "$host_cache")

echo "(version 1)"
echo "(allow default)"
echo "; --- Base root write deny (last-match floor) ---"
echo '(deny file-write* (subpath "/"))'
echo "; --- Signal isolation ---"
echo "(deny signal)"
echo "(allow signal (target same-sandbox))"
echo "; --- Credential read denies & keychain isolation ---"
for cred in ".ssh" ".config/gh" ".git-credentials" ".netrc" ".aws" ".gnupg" ".kube" ".docker/config.json" "Library/Keychains"; do
  rc=$(pm_realpath "$home_dir/$cred")
  echo "(deny file-read* (subpath \"$(sbpl_escape "$rc")\"))"
done
echo '(deny file-read* (regex #"/\.env([^/]*)$"))'
echo '(deny mach-lookup (global-name "com.apple.SecurityServer") (global-name "com.apple.securityd.xpc") (global-name "com.apple.security.agent") (global-name "com.apple.secd"))'
if [ "$allow_keychain_read" = "1" ]; then
  echo "; --- Scoped Keychain read & mach-lookup allowlist (M0 Gate 4) ---"
  rkc=$(pm_resolve_home_rel "Library/Keychains") || exit 1
  echo "(allow file-read* (subpath \"$(sbpl_escape "$rkc")\"))"
  echo '(allow mach-lookup (global-name "com.apple.SecurityServer") (global-name "com.apple.securityd.xpc") (global-name "com.apple.security.agent") (global-name "com.apple.secd"))'
fi
if [ "$git_write" = "1" ]; then
  for ghf in ".config/gh/hosts.yml" ".config/gh/config.yml"; do
    rgf=$(pm_resolve_home_rel "$ghf") || exit 1
    echo "(allow file-read* (literal \"$(sbpl_escape "$rgf")\"))"
  done
fi
echo "; --- Unix-socket isolation ---"
emit_herdr_socket_denies

echo "; --- Explicit write allowlists ---"
echo '(allow file-write* (literal "/dev/null"))'
echo '(allow file-write* (literal "/dev/tty"))'
echo '(allow file-write* (literal "/dev/ptmx"))'
echo '(allow file-write* (literal "/dev/dtracehelper"))'
if [ -n "$pty_path" ]; then
  rp=$(pm_realpath "$pty_path")
  echo "(allow file-write* (literal \"$(sbpl_escape "$rp")\"))"
fi
echo "(allow file-write* (subpath \"$(sbpl_escape "$real_run")\"))"
echo "(allow file-write* (subpath \"$(sbpl_escape "$real_cache")\"))"
if [ "$agy_state_write" = "1" ]; then
  ragy=$(pm_resolve_home_rel ".gemini/antigravity-cli") || exit 1
  echo "(allow file-write* (subpath \"$(sbpl_escape "$ragy")\"))"
fi
if [ "$deny_herdr_sock" != "1" ]; then
  echo "(allow file-write* (subpath \"$(sbpl_escape "$(pm_realpath "$inbox_dir")")\"))"
fi

for w in "${writes[@]}"; do
  [ -n "$w" ] || continue
  rw=$(pm_realpath "$w")
  if [ -f "$rw" ] || { [ ! -d "$rw" ] && [ "${w%/}" = "$w" ] && [[ "$(basename "$w")" == *.* ]]; }; then
    echo "(allow file-write* (literal \"$(sbpl_escape "$rw")\"))"
  else
    echo "(allow file-write* (subpath \"$(sbpl_escape "$rw")\"))"
  fi
done

for cw in "${cache_writes[@]}"; do
  [ -n "$cw" ] || continue
  rcw=$(pm_realpath "$cw")
  echo "(allow file-write* (subpath \"$(sbpl_escape "$rcw")\"))"
done

if [ "$git_write" = "1" ]; then
  for g in "${git_dirs[@]}"; do
    [ -n "$g" ] || continue
    rg=$(pm_realpath "$g")
    # Strict allowlist of safe git operational paths (closes .git/commondir & .git/modules/*/config escape)
    echo "(allow file-write* (subpath \"$(sbpl_escape "$rg/objects")\"))"
    echo "(allow file-write* (subpath \"$(sbpl_escape "$rg/refs")\"))"
    echo "(allow file-write* (subpath \"$(sbpl_escape "$rg/logs")\"))"
    for gf in "index" "index.lock" "HEAD" "HEAD.lock" "ORIG_HEAD" "COMMIT_EDITMSG" "packed-refs" "packed-refs.lock" "FETCH_HEAD"; do
      echo "(allow file-write* (literal \"$(sbpl_escape "$rg/$gf")\"))"
    done
  done
fi

echo "; --- FINAL explicit denies (emitted last for SBPL last-match precedence) ---"
for g in "${git_dirs[@]}"; do
  [ -n "$g" ] || continue
  rg=$(pm_realpath "$g")
  if [ "$git_write" = "1" ]; then
    echo "(deny file-write* (literal \"$(sbpl_escape "$rg/config")\"))"
    echo "(deny file-write* (literal \"$(sbpl_escape "$rg/config.lock")\"))"
    echo "(deny file-write* (literal \"$(sbpl_escape "$rg/commondir")\"))"
    echo "(deny file-write* (subpath \"$(sbpl_escape "$rg/hooks")\"))"
    echo "(deny file-write* (subpath \"$(sbpl_escape "$rg/info")\"))"
    echo "(deny file-write* (subpath \"$(sbpl_escape "$rg/modules")\"))"
  else
    echo "(deny file-write* (subpath \"$(sbpl_escape "$rg")\"))"
  fi
done

for prot in ".claude" ".codex" ".omp" ".pi" ".agents/skills" ".config/herdr" "Library/LaunchAgents"; do
  rp=$(pm_realpath "$home_dir/$prot")
  echo "(deny file-write* (subpath \"$(sbpl_escape "$rp")\"))"
done

emit_control_denies
