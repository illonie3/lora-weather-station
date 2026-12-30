#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TARGET_USER="${SUDO_USER:-$USER}"
SYSTEMD_DIR="/etc/systemd/system"

if ! command -v python3 >/dev/null 2>&1; then
  echo "Error: python3 is required." >&2
  exit 1
fi

python3 -c 'import sys; assert sys.version_info >= (3, 10), "Python 3.10+ required"'

if [ ! -f "$REPO_DIR/.env" ]; then
  cp "$REPO_DIR/.env.example" "$REPO_DIR/.env"
  chmod 600 "$REPO_DIR/.env"
  echo "Created $REPO_DIR/.env from .env.example (chmod 600). Edit station coordinates before enabling services."
fi

if [ ! -d "$REPO_DIR/.venv" ]; then
  python3 -m venv "$REPO_DIR/.venv"
fi

mkdir -p "$REPO_DIR/data" "$REPO_DIR/logs"
if [ "$(id -u)" -eq 0 ] && [ -n "${SUDO_USER:-}" ]; then
  chown "${TARGET_USER}:${TARGET_USER}" "$REPO_DIR/.env" "$REPO_DIR/data" "$REPO_DIR/logs"
  chown -R "${TARGET_USER}:${TARGET_USER}" "$REPO_DIR/.venv"
fi

for unit in \
  lora-weather-receiver.service \
  lora-weather-reference.service \
  lora-weather-reference.timer; do
  sed \
    -e "s|__USER__|${TARGET_USER}|g" \
    -e "s|__INSTALL_DIR__|${REPO_DIR}|g" \
    "$REPO_DIR/systemd/$unit" | sudo tee "$SYSTEMD_DIR/$unit" >/dev/null
done

sudo systemctl daemon-reload
sudo systemctl enable --now lora-weather-reference.timer

echo ""
echo "Installed lora-weather-station systemd units for user '${TARGET_USER}' in '${REPO_DIR}'."
echo "Next steps after wiring the RFM95W SPI breakout and soldering the 8.6 cm antenna:"
echo "  1. Enable SPI via: sudo raspi-config nonint do_spi 0"
echo "  2. Install Pi SPI radio libraries: .venv/bin/pip install -r requirements-pi.txt"
echo "  3. Start receiver daemon: sudo systemctl enable --now lora-weather-receiver.service"
echo "  4. Check status: systemctl status lora-weather-receiver.service lora-weather-reference.timer"
