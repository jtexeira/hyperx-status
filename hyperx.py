"""Protocol of the HyperX Cloud III Wireless dongle (03f0:05b7)."""
import glob
import os

VENDOR, PRODUCT = "0x03f0", "0x05b7"
HID_ID = "000003F0:000005B7"
REPORT = 0x66
# Read commands. The reply starts with the same two bytes.
BATTERY, CHARGING = 0x89, 0x8A
# Undocumented, found by testing on the headset
MIC_STATE, SET_MIC_MUTE = 0x86, 0x03
# Sent by the headset on its own when its mic is muted or unmuted
MIC_EVENT = 0x0A


def packet(*data):
    return bytes([REPORT, *data]).ljust(62, b"\0")


def find():
    """Return the dongle's /dev/hidrawN path, or None if it is not plugged in."""
    for path in glob.glob("/sys/class/hidraw/hidraw*"):
        try:
            with open(f"{path}/device/uevent") as f:
                if HID_ID in f.read().upper():
                    return f"/dev/{os.path.basename(path)}"
        except OSError:  # unplugged while we were looking
            pass
    return None
