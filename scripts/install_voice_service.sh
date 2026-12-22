#!/usr/bin/env bash
set -e

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SYSTEMD_DIR="$HOME/.config/systemd/user"

mkdir -p "$SYSTEMD_DIR"
mkdir -p "$ROOT/logs"

sed "s|%h|$HOME|g" "$ROOT/scripts/cortex-voice.service" > "$SYSTEMD_DIR/cortex-voice.service"
echo "unit file: $SYSTEMD_DIR/cortex-voice.service"

systemctl --user daemon-reload
systemctl --user enable cortex-voice.service
systemctl --user start cortex-voice.service

echo ""
systemctl --user status cortex-voice.service --no-pager | head -20
