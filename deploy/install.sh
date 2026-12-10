#!/usr/bin/env bash
# One-time setup on the server, as the bot user (no root needed).
# Needs: python3-venv, git, and `loginctl enable-linger <user>` done by root.
set -euo pipefail
cd "$(dirname "$0")/.."

# 1. Python environment
test -d .venv || python3 -m venv .venv
.venv/bin/pip install -q -r requirements.txt

# 2. systemd user units: the bot and the auto-update timer
mkdir -p ~/.config/systemd/user
cp deploy/systemd/*.service deploy/systemd/*.timer ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now ticket_catcher.service
# Optional auto-update (polls GitHub every minute):
#   systemctl --user enable --now ticket_catcher-update.timer

systemctl --user --no-pager status ticket_catcher.service | head -5
