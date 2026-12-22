#!/usr/bin/env bash
# Instala o Cortex como servico de usuario e o inicia junto com a sessao grafica.
# O start vem do autostart do desktop (e nao do default.target) para que o servico
# herde DISPLAY/XAUTHORITY, necessarios para system.launch, notify, type_text etc.
set -e

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SYSTEMD_DIR="$HOME/.config/systemd/user"
AUTOSTART_DIR="$HOME/.config/autostart"

mkdir -p "$SYSTEMD_DIR" "$AUTOSTART_DIR" "$ROOT/logs"

if [ ! -f "$ROOT/web/dist/index.html" ]; then
    echo "buildando a interface web..."
    (cd "$ROOT/web" && npm ci && npm run build)
fi

sed "s|%h|$HOME|g" "$ROOT/scripts/cortex.service" > "$SYSTEMD_DIR/cortex.service"
echo "unit file: $SYSTEMD_DIR/cortex.service"

cat > "$AUTOSTART_DIR/cortex.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=Cortex
Comment=Inicia o servidor do Cortex
Exec=sh -c 'systemctl --user import-environment DISPLAY XAUTHORITY WAYLAND_DISPLAY DBUS_SESSION_BUS_ADDRESS; systemctl --user restart cortex.service'
X-GNOME-Autostart-enabled=true
NoDisplay=true
DESKTOP
echo "autostart: $AUTOSTART_DIR/cortex.desktop"

systemctl --user daemon-reload
systemctl --user import-environment DISPLAY XAUTHORITY WAYLAND_DISPLAY DBUS_SESSION_BUS_ADDRESS 2>/dev/null || true
systemctl --user restart cortex.service

echo ""
systemctl --user status cortex.service --no-pager | head -12
echo ""
echo "Cortex em http://127.0.0.1:8765"
