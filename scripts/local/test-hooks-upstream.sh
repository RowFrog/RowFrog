#!/bin/bash
# Test for the Mac hooks write-main-bundle and reference-transaction (owner, 29 Nov 2026):
# inbox/main.bundle follows main's upstream, origin or pi, and the weekly backup runs regardless.
# Builds a throw-away repo with two bare remotes and switches origin -> pi -> origin.
# Usage: scripts/local/test-hooks-upstream.sh   (exit 0 = all ok; run by backend/tests/test_mac_hooks.py)
set -u
# Never touch the calling repository: a caller may have GIT_DIR and friends set (the Pi's follow.sh
# runs the backend tests with GIT_DIR on its mirror, 29 Nov 2026). Drop every GIT_* variable and
# keep git away from the global and system config.
for _v in $(env | sed -n 's/^\(GIT_[A-Za-z0-9_]*\)=.*/\1/p'); do unset "$_v"; done; unset _v
export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1
H=$(cd "$(dirname "$0")/../.." && pwd)
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT; cd "$T"
export GIT_CEILING_DIRECTORIES="$T"   # no repo above the temp folder is ever found
git init -q --bare o.git; git init -q --bare p.git; git init -q -b main w; cd w
git config user.name t; git config user.email t@t
git remote add origin ../o.git; git remote add pi ../p.git
mkdir -p scripts/local/hooks
cp "$H"/scripts/local/hooks/* scripts/local/hooks/; cp "$H"/scripts/local/install.sh "$H"/scripts/local/backup.sh scripts/local/
echo a > f; git add .; git commit -qm a; bash scripts/local/install.sh >/dev/null
printf '#!/bin/bash\necho ran >> "%s/backup-ran"\n' "$T" > backups/make-backup.sh
push_o(){ git push -q origin main 2>/dev/null; git fetch -q origin; }
push_p(){ git push -q --no-verify pi main 2>/dev/null; git fetch -q pi; }  # --no-verify: pre-push runs the full checks for pi
last(){ tail -1 log/main-bundle.log 2>/dev/null | awk '{print $NF}'; }
# seen: waits up to 15 s for the bundle log to show $1 (reference-transaction writes in the background).
seen(){ local i; for i in $(seq 30); do [ "$(last)" = "$1" ] && break; sleep 0.5; done; last; }
same(){ sleep 2; last; }   # an expected "no new bundle"
ok=0; check(){ if [ "$2" = "$3" ]; then echo "ok   $1"; else echo "FAIL $1: got '$2', want '$3'"; ok=1; fi; }
push_o; push_p
# 1. No upstream: no bundle, but the weekly backup runs.
git commit -q --allow-empty -m b
check "no upstream: no bundle" "$(same)" ""
check "no upstream: backup ran" "$(head -1 "$T/backup-ran" 2>/dev/null)" "ran"
# 2. Upstream origin (GitHub): an unpushed commit makes no bundle; pushed, it does.
git branch -q -u origin/main main; git commit -q --allow-empty -m c; c=$(git rev-parse --short main)
check "origin: unpushed, no bundle" "$(same)" ""
push_o; check "origin: pushed, bundle" "$(seen "$c")" "$c"
# 3. Switch to pi (GitHub out of reach): a push to origin alone makes no bundle; a push to pi does.
git branch -q -u pi/main main; git commit -q --allow-empty -m d; d=$(git rev-parse --short main)
push_o; check "pi: pushed to origin only, no bundle" "$(same)" "$c"
push_p; check "pi: pushed to pi, bundle" "$(seen "$d")" "$d"
# 4. Back to origin.
git branch -q -u origin/main main; git commit -q --allow-empty -m e; e=$(git rev-parse --short main)
push_p; check "origin again: pushed to pi only, no bundle" "$(same)" "$d"
push_o; check "origin again: pushed to origin, bundle" "$(seen "$e")" "$e"
exit $ok
