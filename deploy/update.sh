#!/usr/bin/env bash
# Pull new commits from origin/master and restart the bot if anything changed.
# Deploy from the laptop: ssh <server> ~/ticket_catcher/deploy/update.sh
# (or enable ticket_catcher-update.timer to poll GitHub every minute).
set -euo pipefail
cd "$(dirname "$0")/.."

# 1. Is there anything new?
git fetch -q origin master
if [ "$(git rev-parse HEAD)" = "$(git rev-parse origin/master)" ]; then
    exit 0
fi

# 2. Update the code (fast-forward only: never merge or overwrite local edits)
old_requirements=$(git rev-parse HEAD:requirements.txt)
git merge -q --ff-only origin/master
echo "updated to $(git log --oneline -1)"

# 3. Dependencies, only if requirements.txt changed
if [ "$old_requirements" != "$(git rev-parse HEAD:requirements.txt)" ]; then
    .venv/bin/pip install -q -r requirements.txt
    echo "dependencies updated"
fi

# 4. Unit files may have changed too
cp deploy/systemd/*.service deploy/systemd/*.timer ~/.config/systemd/user/
systemctl --user daemon-reload

# 5. Restart the bot
systemctl --user restart ticket_catcher.service
echo "bot restarted"
