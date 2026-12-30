#!/usr/bin/python3
"""Battery and mic state for the HyperX Cloud III Wireless dongle (03f0:05b7).

Usage: hyperx-status.py [--mute | --unmute] [--watch]
--watch also prints each press of the headset's mute button.
"""
import os
import select
import sys
import time

from hyperx import BATTERY, CHARGING, MIC_EVENT, MIC_STATE, REPORT, SET_MIC_MUTE, find, packet


def read(fd, timeout):
    ready, _, _ = select.select([fd], [], [], timeout)
    return os.read(fd, 64) if ready else None


def query(fd, cmd, timeout=1.0):
    """Send a read command and return its reply, or None if the headset is off."""
    os.write(fd, packet(cmd))
    end = time.monotonic() + timeout
    while (left := end - time.monotonic()) > 0:
        data = read(fd, left)
        if data and data[:2] == bytes([REPORT, cmd]):
            return data
    return None


def main():
    dev = find() or sys.exit("Dongle 03f0:05b7 not found")
    try:
        fd = os.open(dev, os.O_RDWR)
    except PermissionError:
        sys.exit(f"No access to {dev}: install 70-hyperx-cloud3.rules")
    for flag, value in (("--mute", 1), ("--unmute", 0)):
        if flag in sys.argv[1:]:
            os.write(fd, packet(SET_MIC_MUTE, value))
            # The headset takes about 0.5 s to report the new state
            end = time.monotonic() + 2
            while (mic := query(fd, MIC_STATE)) is None or mic[2] != value:
                if time.monotonic() > end:
                    sys.exit(f"{flag} failed: headset did not confirm")
                time.sleep(0.1)
    battery = query(fd, BATTERY)
    if battery and 1 <= battery[4] <= 100:
        charging = query(fd, CHARGING)
        state = "unknown" if charging is None else "yes" if charging[2] else "no"
        mic = query(fd, MIC_STATE)
        mic_state = "unknown" if mic is None else "muted" if mic[2] else "on"
        print(f"Battery: {battery[4]}%\nCharging: {state}\nMic: {mic_state}")
    else:
        print("Battery: no answer (headset off or asleep)")
    if "--watch" in sys.argv[1:]:
        print("Press the mute button (Ctrl+C to stop)", flush=True)
        while True:
            data = read(fd, None)
            if data and data[:2] == bytes([REPORT, MIC_EVENT]):
                print("Mic:", "muted" if data[2] else "on", flush=True)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
