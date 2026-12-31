#!/bin/sh
# Apply the udev rule to a dongle that is already plugged in
if command -v udevadm >/dev/null 2>&1 && [ -d /run/udev ]; then
    udevadm control --reload || :
    udevadm trigger --action=add --subsystem-match=hidraw || :
fi

# First install only: start the tray at login for every user. An upgrade keeps the admin's choice.
# RPM passes 1 on a first install. DEB passes "configure" and the old version, empty on a first install.
if [ "$1" = 1 ] || { [ "$1" = configure ] && [ -z "$2" ]; }; then
    if command -v systemctl >/dev/null 2>&1; then
        systemctl --global enable hyperx-tray.service || :
    fi
fi
