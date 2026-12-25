#!/bin/bash
# Hourly on the machine that hosts the research database: rewrite inbox/desk.json and save it
# to GitHub when it has changed, or once a day regardless so the inbox watch can see it is alive.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DESK="${DESK_DIR:-$HOME/research-desk}"
. "$DESK/scripts/xiaomi/desk-env.sh"
cd "$HERE"
git pull -q --rebase
mkdir -p inbox
PYTHONPATH="$DESK" "$DESK/.venv/bin/python" tools/desk_inbox.py inbox/desk.new.json inbox/desk.json
changed=1
if [ -f inbox/desk.json ]; then
  # the same content apart from the time it was written?
  if diff -q <(grep -v '"generated_utc"' inbox/desk.json) <(grep -v '"generated_utc"' inbox/desk.new.json) > /dev/null; then
    changed=0
  fi
  last=$(git log -1 --format=%ct -- inbox/desk.json 2>/dev/null || echo 0)
  if [ "$changed" = 0 ] && [ $(( $(date +%s) - ${last:-0} )) -lt 72000 ]; then
    rm inbox/desk.new.json
    echo "no change"
    exit 0
  fi
fi
mv inbox/desk.new.json inbox/desk.json
git add inbox/desk.json
git -c user.name="Kaynes tracker inbox" -c user.email="282026524+yashduttrading-ui@users.noreply.github.com" \
  commit -q -m "Inbox: $( [ "$changed" = 1 ] && echo "new data" || echo "daily heartbeat" )"
git push -q origin HEAD:main
echo "pushed (changed=$changed)"
