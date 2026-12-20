#!/bin/bash
# Full backup of the RowFrog repository while GitHub is down (owner's choice, 11 Nov 2026):
# a `git bundle --all` snapshot in RowFrog/backups/, the last 8 kept.
# Started by the main-bundle hook once a week (when the newest snapshot is 7 days old);
# by hand: bash backups/make-backup.sh. Log: RowFrog/log/backup.log.
# The Mac's tool folders (MacPorts, Homebrew or uv's installer), see scripts/local/tool-path.sh.
. "$(dirname "$(git -C "$(dirname "$0")" rev-parse --path-format=absolute --git-common-dir)")/scripts/local/tool-path.sh"
top=$(git -C "$(dirname "$0")" rev-parse --show-toplevel) || exit 1
dir="$top/backups"; log="$top/log/backup.log"
mkdir -p "$dir" "$top/log"
name="rowfrog-$(date +%Y-%m-%d_%H%M).bundle"
# One backup at a time: a pull starts the hooks twice (the fetch's reference-transaction, then
# post-merge), so two copies used to start in the same minute; the second failed on git's lock and
# its clean-up could delete the first one's file (5 and 12 Dec 2026). mkdir is atomic; a lock older
# than 60 minutes is left over from a run that was killed and is taken over.
lock="$dir/.backup.lock"
if ! mkdir "$lock" 2>/dev/null; then
  if [ -n "$(find "$lock" -maxdepth 0 -mmin +60 2>/dev/null)" ] && rmdir "$lock" 2>/dev/null && mkdir "$lock" 2>/dev/null; then
    echo "$(date '+%F %T') took over a lock older than 60 minutes" >> "$log"
  else
    echo "$(date '+%F %T') backup already running, skipped" >> "$log"; exit 0
  fi
fi
trap 'rmdir "$lock" 2>/dev/null' EXIT
{
  echo "$(date '+%F %T') start"
  if git -C "$top" bundle create -q "$dir/.$name.tmp" --all && git -C "$top" bundle verify -q "$dir/.$name.tmp"; then
    mv -f "$dir/.$name.tmp" "$dir/$name"
    echo "$(date '+%F %T') wrote $name ($(du -h "$dir/$name" | cut -f1)), main at $(git -C "$top" rev-parse --short main)"
    ls -1t "$dir"/rowfrog-*.bundle | tail -n +9 | while read -r old; do rm -f "$old"; echo "removed $(basename "$old")"; done
  else
    rm -f "$dir/.$name.tmp"; echo "$(date '+%F %T') FAILED"; exit 1
  fi
} >> "$log" 2>&1
