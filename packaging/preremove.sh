#!/bin/sh
# Removal only, not an upgrade. RPM passes 0, DEB passes "remove".
if [ "$1" = 0 ] || [ "$1" = remove ]; then
    if command -v systemctl >/dev/null 2>&1; then
        systemctl --global disable hyperx-tray.service || :
    fi
fi
