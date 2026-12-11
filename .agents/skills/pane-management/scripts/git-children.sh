#!/bin/bash
# Split sandboxed git children for Carik Reference Monitor & pane-management (M0 H3 closure).
# Usage:
#   git-children.sh [--emit-profile] status <repo_dir> [git-status-args...]
#   git-children.sh [--emit-profile] diff-names <repo_dir> <base_head> <head>
#   git-children.sh [--emit-profile] remote-add <repo_dir> <remote_name> <remote_url>
#   git-children.sh [--emit-profile] push <repo_dir> <remote_name> <branch>
#
# Always invokes /usr/bin/git by absolute path inside a root-write-denied sandbox-exec child.
# Compatible with macOS /bin/bash 3.2.
set -o pipefail

GIT_BIN="/usr/bin/git"
die() { echo "git-children: $*" >&2; exit 1; }

pm_realpath() {
  local p=$1 rest=""
  while [ ! -e "$p" ] && [ "$p" != "/" ] && [ "$p" != "." ]; do
    rest="/$(basename "$p")$rest"
    p=$(dirname "$p")
  done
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

emit_only=0
if [ "$1" = "--emit-profile" ]; then
  emit_only=1
  shift
fi

subcmd=$1
repo_dir=$2
[ -n "$subcmd" ] && [ -n "$repo_dir" ] || die "usage: git-children.sh [--emit-profile] <status|diff-names|remote-add|push> <repo_dir> ..."
shift 2

real_repo=$(pm_realpath "$repo_dir")
[ -d "$real_repo" ] || die "repo directory not found: $repo_dir"
real_git_dir=$(pm_realpath "$real_repo/.git")
if [ -f "$real_git_dir" ]; then
  # Worktree/submodule .git file: resolve gitdir pointer
  gd=$(sed -n 's/^gitdir: //p' "$real_git_dir")
  case "$gd" in
    /*) real_git_dir=$(pm_realpath "$gd") ;;
    *)  real_git_dir=$(pm_realpath "$real_repo/$gd") ;;
  esac
fi

emit_profile() {
  local mode=$1 rg
  rg=$(sbpl_escape "$real_git_dir")
  echo "(version 1)"
  echo "(allow default)"
  echo '(deny file-write* (subpath "/"))'
  echo '(allow file-write* (literal "/dev/null"))'
  case "$mode" in
    status|diff-names)
      echo "(deny network*)"
      ;;
    remote-add)
      echo "(deny network*)"
      echo "(allow file-write* (literal \"$rg/config\"))"
      echo "(allow file-write* (literal \"$rg/config.lock\"))"
      ;;
    push)
      echo "(allow file-write* (subpath \"$rg/refs/remotes\"))"
      echo "(allow file-write* (subpath \"$rg/logs\"))"
      echo "(allow file-write* (literal \"$rg/packed-refs\"))"
      echo "(allow file-write* (literal \"$rg/packed-refs.lock\"))"
      echo "(deny file-write* (literal \"$rg/config\"))"
      echo "(deny file-write* (literal \"$rg/config.lock\"))"
      echo "(deny file-write* (subpath \"$rg/hooks\"))"
      echo "(deny file-write* (subpath \"$rg/info\"))"
      ;;
    *)
      die "unknown subcommand: $mode"
      ;;
  esac
}

case "$subcmd" in
  status|diff-names)
    ;;
  remote-add)
    rname=$1 rurl=$2
    [ -n "$rname" ] && [ -n "$rurl" ] || die "remote-add requires <remote_name> <remote_url>"
    case "$rname" in -* | *[!A-Za-z0-9._-]*) die "invalid remote name: $rname" ;; esac
    case "$rurl" in -*) die "remote URL must not start with '-': $rurl" ;; esac
    ;;
  push)
    rname=$1 branch=$2
    [ -n "$rname" ] && [ -n "$branch" ] || die "push requires <remote_name> <branch>"
    case "$rname" in -* | *[!A-Za-z0-9._-]*) die "invalid remote name: $rname" ;; esac
    case "$branch" in -* | *[!A-Za-z0-9._/-]*) die "invalid branch name: $branch" ;; esac
    ;;
  *)
    die "unknown subcommand: $subcmd"
    ;;
esac

if [ "$emit_only" -eq 1 ]; then
  emit_profile "$subcmd"
  exit 0
fi

prof=$(mktemp "${TMPDIR:-/tmp}/pm-git-child.XXXXXX") || die "cannot create temp profile"
trap 'rm -f "$prof"' EXIT
emit_profile "$subcmd" >"$prof"

case "$subcmd" in
  status)
    exec sandbox-exec -f "$prof" "$GIT_BIN" -C "$real_repo" \
      -c core.fsmonitor= -c core.hooksPath=/dev/null -c diff.external= -c core.pager= \
      status "$@"
    ;;
  diff-names)
    base_head=$1 head_ref=$2
    [ -n "$base_head" ] && [ -n "$head_ref" ] || die "diff-names requires <base_head> <head>"
    exec sandbox-exec -f "$prof" "$GIT_BIN" -C "$real_repo" \
      -c core.fsmonitor= -c core.hooksPath=/dev/null -c diff.external= -c core.pager= \
      diff --name-only -- "$base_head" "$head_ref"
    ;;
  remote-add)
    exec sandbox-exec -f "$prof" "$GIT_BIN" -C "$real_repo" \
      -c core.hooksPath=/dev/null \
      remote add -- "$1" "$2"
    ;;
  push)
    exec sandbox-exec -f "$prof" "$GIT_BIN" -C "$real_repo" \
      -c core.hooksPath=/dev/null \
      push -- "$1" "HEAD:$2"
    ;;
esac
