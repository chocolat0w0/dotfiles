#!/usr/bin/env bash
# Claude Code status line script

input=$(cat)

cwd=$(echo "$input" | jq -r '.cwd // empty')

# Git branch from cwd
branch=""
if [ -n "$cwd" ]; then
  branch=$(git -C "$cwd" symbolic-ref --short HEAD 2>/dev/null || git -C "$cwd" rev-parse --short HEAD 2>/dev/null)
fi

# Model and effort
model=$(echo "$input" | jq -r '.model.display_name // empty')
effort=$(echo "$input" | jq -r '.effort.level // empty')
context_pct=$(echo "$input" | jq -r '.context_window.used_percentage | numbers | floor')

# Rate limits
five_pct=$(echo "$input" | jq -r '.rate_limits.five_hour.used_percentage // empty')
five_reset=$(echo "$input" | jq -r '.rate_limits.five_hour.resets_at // empty')
week_pct=$(echo "$input" | jq -r '.rate_limits.seven_day.used_percentage // empty')
week_reset=$(echo "$input" | jq -r '.rate_limits.seven_day.resets_at // empty')

# Format a Unix timestamp in local time with English weekday abbreviations.
format_reset() {
    LC_ALL=C date -d "@$1" "$2" 2>/dev/null || LC_ALL=C date -r "$1" "$2" 2>/dev/null
}

# Read the cached GitHub mergeability and refresh it without blocking rendering.
pr_has_conflict() (
    command -v gh >/dev/null 2>&1 && command -v python3 >/dev/null 2>&1 || return 1

    cache_key=$(printf '%s' "$1" | git hash-object --stdin) || return 1
    cache_file=${XDG_CACHE_HOME:-"$HOME/.cache"}/claude-statusline/$cache_key
    now=$(date +%s)
    mergeable=''
    age=120
    if [ -r "$cache_file" ] && read -r checked_at mergeable < "$cache_file"; then
        age=$((now - checked_at))
    fi

    if [ "$age" -ge 60 ]; then
        GH_PROMPT_DISABLED=1 python3 - "$cache_file" "$1" <<'PYTHON' >/dev/null 2>&1 &
import fcntl
from pathlib import Path
import subprocess
import sys
import time

cache = Path(sys.argv[1])
cache.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
with cache.with_suffix(".lock").open("a") as lock:
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        sys.exit(0)

    if cache.exists() and time.time() - cache.stat().st_mtime < 60:
        sys.exit(0)

    try:
        result = subprocess.run(
            ["gh", "pr", "view", sys.argv[2], "--json", "mergeable", "--jq", ".mergeable"],
            stdout=subprocess.PIPE, text=True, timeout=8, check=True,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        result = "UNKNOWN"

    if result not in ("MERGEABLE", "CONFLICTING"):
        result = "UNKNOWN"
    pending = cache.with_suffix(".tmp")
    pending.write_text(f"{int(time.time())} {result}\n")
    pending.replace(cache)
PYTHON
    fi

    [ "$age" -lt 120 ] && [ "$mergeable" = CONFLICTING ]
)

# Build output parts
parts=()

# Model + effort
if [ -n "$model" ]; then
  if [ -n "$effort" ]; then
    parts+=("$(printf '\033[36m%s [%s]\033[0m' "$model" "$effort")")
  else
    parts+=("$(printf '\033[36m%s\033[0m' "$model")")
  fi
fi

# Context window usage
if [ -n "$context_pct" ]; then
  parts+=("ctx ${context_pct}%")
fi

# Rate limits
if [ -n "$five_pct" ]; then
  five_str=$(printf '%.0f%%' "$five_pct")
  if [ -n "$five_reset" ] && five_reset_fmt=$(format_reset "$five_reset" "+%H:%M"); then
    five_str="$five_reset_fmt $five_str"
  fi
  parts+=("$(printf '\033[35m%s\033[0m' "$five_str")")
fi

if [ -n "$week_pct" ]; then
  week_str=$(printf '%.0f%%' "$week_pct")
  if [ -n "$week_reset" ] && week_reset_fmt=$(format_reset "$week_reset" "+%a%-H"); then
    week_str="$week_reset_fmt $week_str"
  fi
  parts+=("$(printf '\033[35m%s\033[0m' "$week_str")")
fi

# Branch
if [ -n "$branch" ]; then
  worktree=$(echo "$input" | jq -r '.workspace.git_worktree // .worktree.name // empty')
  # Older Claude Code versions may omit the worktree name.
  if [ -z "$worktree" ] &&
    common_dir_file=$(git -C "$cwd" rev-parse --path-format=absolute --git-path commondir 2>/dev/null) &&
    [ -f "$common_dir_file" ] &&
    worktree_root=$(git -C "$cwd" rev-parse --show-toplevel 2>/dev/null); then
    worktree=${worktree_root##*/}
  fi
  branch_label="$branch${worktree:+ ($worktree)}"
  parts+=("$(printf '\033[33m%s\033[0m' "$branch_label")")
fi

# Pull request
pr_label=$(echo "$input" | jq -r '.pr | select(.number | type == "number") | "\(if .kind == "mr" then "MR" else "PR" end) #\(.number)"')
if [ -n "$pr_label" ]; then
    pr_url=$(echo "$input" | jq -r '.pr.url | strings | select(test("^https?://[^[:space:][:cntrl:]]+$"))')
    pr_conflict=''
    case "$pr_label" in
        'PR '*)
            if [ -n "$pr_url" ] && pr_has_conflict "$pr_url"; then
                pr_conflict=' ⚠ conflict'
            fi
            ;;
    esac
    if [ -n "$pr_url" ]; then
        pr_label=$(printf '\033]8;;%s\a%s\033]8;;\a' "$pr_url" "$pr_label")
    fi

    case $(echo "$input" | jq -r '.pr.review_state // empty') in
        approved)          pr_icon=' ✓' ;;
        pending)           pr_icon=' ◷' ;;
        changes_requested) pr_icon=' !' ;;
        draft)             pr_icon=' ✎' ;;
        *)                 pr_icon='' ;;
    esac
    parts+=("$pr_label$pr_icon$pr_conflict")
fi

# Join with separator
result=""
for part in "${parts[@]}"; do
  if [ -z "$result" ]; then
    result="$part"
  else
    result="$result | $part"
  fi
done

printf '%s' "$result"
