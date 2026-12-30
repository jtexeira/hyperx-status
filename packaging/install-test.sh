#!/bin/bash
# Install the package from dist/ in a clean Fedora, Debian or Ubuntu container, then start
# the installed tray and the AppImage. Run as root in a throwaway container only. If this
# machine has the dongle, hide it: podman run --security-opt mask=/sys/class/hidraw ...
set -euo pipefail
cd "$(dirname "$0")/.."

if command -v dnf >/dev/null; then
    dnf install -qy ./dist/*.rpm dbus-daemon glib2
else
    export DEBIAN_FRONTEND=noninteractive
    apt-get update -qq
    apt-get install -qqy --no-install-recommends ./dist/*.deb dbus-daemon libglib2.0-bin >/dev/null
fi
test -f /usr/lib/udev/rules.d/70-hyperx-cloud3.rules
test -f /usr/lib/systemd/user/hyperx-tray.service
check_status() {
    out=$("$@" 2>&1) || :
    [ "$out" = "Dongle 03f0:05b7 not found" ] || { echo "unexpected output of $*: $out" >&2; return 1; }
}
check_status hyperx-status
packaging/smoke-test.sh hyperx-tray

cp dist/*.AppImage /tmp/hyperx.AppImage
chmod +x /tmp/hyperx.AppImage
export APPIMAGE_EXTRACT_AND_RUN=1 # no FUSE in containers
[ "$(/tmp/hyperx.AppImage udev-rule)" = "$(cat packaging/70-hyperx-cloud3.rules)" ]
check_status /tmp/hyperx.AppImage status
packaging/smoke-test.sh /tmp/hyperx.AppImage
echo "install test passed"
