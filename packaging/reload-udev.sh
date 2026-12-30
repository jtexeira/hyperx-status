#!/bin/sh
# Apply the udev rule to a dongle that is already plugged in
if command -v udevadm >/dev/null 2>&1 && [ -d /run/udev ]; then
    udevadm control --reload || :
    udevadm trigger --action=add --subsystem-match=hidraw || :
fi
