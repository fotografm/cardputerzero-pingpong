#!/bin/sh
# cardputerzero-pingpong installer — run on the CardputerZero from the unpacked repo.
#   ./install.sh            install / update
#   ./install.sh --remove   remove the app (CSV logs and settings are kept)
set -e
cd "$(dirname "$0")"
H="$HOME"
APP="$H/cardputerzero-pingpong"

if [ "$1" = "--remove" ]; then
    sudo rm -f /usr/local/bin/cz-pingpong \
        /usr/share/APPLaunch/applications/cz-pingpong.desktop \
        /usr/share/APPLaunch/share/images/cz-pingpong.png
    rm -rf "$APP"
    systemctl --user restart APPLaunch 2>/dev/null || true
    echo "Removed. Logs kept in $H/pingpong-logs, settings in $H/.config/cardputerzero-pingpong"
    exit 0
fi

# needs: python3 spidev, gpiod 2.x, smbus, PIL, numpy, evdev (all on the stock image)
python3 -c "import spidev, gpiod, smbus, PIL, numpy, evdev" || {
    echo "Missing Python modules (python3-spidev python3-libgpiod python3-smbus python3-pil python3-numpy python3-evdev)"; exit 1; }
for g in spi gpio i2c input video; do
    id -nG | grep -qw "$g" || echo "WARNING: $(id -un) is not in group '$g'"
done

mkdir -p "$APP"
install -m 644 pingpong.py "$APP/pingpong.py"
sed "s|@HOME@|$H|g" launcher/cz-pingpong > /tmp/cz-pingpong.$$
sudo install -m 755 /tmp/cz-pingpong.$$ /usr/local/bin/cz-pingpong
rm -f /tmp/cz-pingpong.$$
# Restart the launcher only when its entry is new or changed: a restart closes
# whatever app is open (including this one).
D=/usr/share/APPLaunch/applications/cz-pingpong.desktop
I=/usr/share/APPLaunch/share/images/cz-pingpong.png
if cmp -s launcher/cz-pingpong.desktop "$D" && cmp -s launcher/cz-pingpong.png "$I"; then
    echo "Launcher entry unchanged (no launcher restart). Quit and reopen PingPong to use the new version."
else
    sudo install -m 644 launcher/cz-pingpong.desktop "$D"
    sudo install -m 644 launcher/cz-pingpong.png "$I"
    echo "Restarting the M5 launcher (closes any open app)..."
    systemctl --user restart APPLaunch 2>/dev/null || true
fi
echo "Installed. Open 'PingPong' from the launcher. CSV logs: $H/pingpong-logs/"
