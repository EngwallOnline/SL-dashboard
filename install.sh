#!/usr/bin/env bash
# Installs the Älvsjö departure board on Raspberry Pi OS with desktop (Buster or newer).
# Run as your normal user (not root) from inside this folder:   bash install.sh
set -euo pipefail

APP_DIR="$(cd "$(dirname "$0")" && pwd)"
USER_NAME="$(id -un)"
URL="http://localhost:8080"

if [ "$USER_NAME" = "root" ]; then
  echo "Run this as your normal desktop user, not with sudo." >&2
  exit 1
fi

echo "==> Installing packages"
if ! sudo apt-get update; then
  echo "WARNING: apt-get update failed. On Raspberry Pi OS Buster, point apt at the legacy archive:" >&2
  echo "  sudo sed -i 's#raspbian.raspberrypi.org/raspbian#legacy.raspbian.org/raspbian#' /etc/apt/sources.list" >&2
  echo "Continuing with the packages already installed." >&2
fi
sudo apt-get install -y python3 unclutter || true
if ! command -v chromium >/dev/null && ! command -v chromium-browser >/dev/null; then
  sudo apt-get install -y chromium || sudo apt-get install -y chromium-browser || true
fi
BROWSER="$(command -v chromium || command -v chromium-browser || true)"
if [ -z "$BROWSER" ]; then
  echo "No Chromium browser found and it could not be installed. Fix apt (see above) and run again." >&2
  exit 1
fi
if ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 7))'; then
  echo "Python 3.7 or newer is needed; found $(python3 --version 2>&1)." >&2
  exit 1
fi

echo "==> Setting timezone to Europe/Stockholm"
sudo timedatectl set-timezone Europe/Stockholm || true

echo "==> Creating systemd service for the data server"
sudo tee /etc/systemd/system/alvsjo-board.service >/dev/null <<EOF
[Unit]
Description=Älvsjö departure board server
After=network-online.target
Wants=network-online.target

[Service]
User=$USER_NAME
WorkingDirectory=$APP_DIR
ExecStart=/usr/bin/python3 $APP_DIR/server.py
Restart=always
RestartSec=5
Environment=SITE_ID=9529
Environment=DIRECTION_CODE=2
Environment=STATION_NAME=Älvsjö
Environment=PORT=8080

[Install]
WantedBy=multi-user.target
EOF
sudo systemctl daemon-reload
sudo systemctl enable --now alvsjo-board.service

echo "==> Creating kiosk launcher"
cat > "$APP_DIR/kiosk.sh" <<EOF
#!/usr/bin/env bash
# Wait for the local server, then open the board full screen.
for i in \$(seq 1 60); do
  curl -sf $URL/ >/dev/null && break
  sleep 1
done
command -v unclutter >/dev/null && (unclutter -idle 0.5 -root &) || true
exec "$BROWSER" --kiosk --noerrdialogs --disable-infobars --disable-session-crashed-bubble \\
  --check-for-update-interval=31536000 --password-store=basic \\
  --ozone-platform-hint=auto --incognito \\
  --overscroll-history-navigation=0 --disable-pinch --touch-events=enabled "$URL"
EOF
chmod +x "$APP_DIR/kiosk.sh"

echo "==> Starting the kiosk when the desktop logs in"
mkdir -p "$HOME/.config/autostart"
cat > "$HOME/.config/autostart/alvsjo-board.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Älvsjö departure board
Exec=$APP_DIR/kiosk.sh
X-GNOME-Autostart-enabled=true
EOF

echo "==> Turning off screen blanking and enabling desktop auto-login"
if command -v raspi-config >/dev/null; then
  sudo raspi-config nonint do_blanking 1 || true
  sudo raspi-config nonint do_boot_behaviour B4 || true
fi

echo
echo "Done. Server status:"
systemctl --no-pager --lines=0 status alvsjo-board.service || true
echo
echo "Reboot to start the board full screen:  sudo reboot"
