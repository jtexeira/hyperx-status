<div align="center">

<img src="assets/icon.svg" width="96" height="96" alt="">

# hyperx-status

**Battery, mic state and one-click mute for the HyperX Cloud III Wireless headset on Linux.**

[![Packages](https://github.com/jtexeira/hyperx-status/actions/workflows/packages.yml/badge.svg)](https://github.com/jtexeira/hyperx-status/actions/workflows/packages.yml)
![Linux](https://img.shields.io/badge/platform-Linux-c026d3)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-c026d3)

<img src="assets/tray.png" width="800" alt="Tray icon with the mic on, muted, charging, on low battery, and with the headset off">

</div>

## What it does

- Shows the battery level and mic state in the tray.
- Left click mutes the headset and its mic in the OS. The headset's own button does the same.
- Turns the headset's audio device off while the headset is off, even if the dongle stays plugged in.
- Notifies you when the headset turns on or off, and when the battery reaches 20% and 10%.
- Sleeps until something happens. The only timer asks for the battery level every 5 minutes.

## Install

Download a package from [Releases](https://github.com/jtexeira/hyperx-status/releases).

| System | Command |
|---|---|
| Fedora | `sudo dnf install ./hyperx-status-*.noarch.rpm` |
| Debian 12+, Ubuntu 24.04+ | `sudo apt install ./hyperx-status_*_all.deb` |
| Other x86_64, glibc 2.36+ | AppImage, see below |

The tray starts at the next login, for every user. To start it right away:

```bash
systemctl --user start hyperx-tray
```

To turn it off, use `systemctl --user mask --now hyperx-tray` for yourself, or
`sudo systemctl --global disable hyperx-tray` for everyone.

<details>
<summary><b>AppImage</b></summary>

An AppImage can't install the udev rule that lets you read the dongle, so add it once:

```bash
chmod +x hyperx-status-*.AppImage
./hyperx-status-*.AppImage udev-rule | sudo tee /etc/udev/rules.d/70-hyperx-cloud3.rules
sudo udevadm control --reload && sudo udevadm trigger --action=add --subsystem-match=hidraw
./hyperx-status-*.AppImage
```

To start it at login, add the AppImage to your desktop's autostart programs.
If you write a systemd unit for it instead, set `KillMode=mixed`, or it can crash when stopped.
For the terminal tool, run `./hyperx-status-*.AppImage status`.

</details>

You need PipeWire or PulseAudio, and a tray that supports StatusNotifierItem.
KDE Plasma and Waybar have one. GNOME needs the
[AppIndicator extension](https://extensions.gnome.org/extension/615/appindicator-support/).

## Terminal

```console
$ hyperx-status
Battery: 97%
Charging: no
Mic: on
```

| Option | Effect |
|---|---|
| `--mute`, `--unmute` | Set the headset mic and wait until the headset confirms |
| `--watch` | Keep running and print each press of the mute button |

## Good to know

- **Another mic can take over.** When the headset turns off during a call, its audio device disappears and the
  app may switch to another mic, such as a webcam. It may stay there after the headset comes back.
- **Muting in PulseAudio also mutes the headset.** The dongle links the two in hardware.
- **Only the Cloud III Wireless works**, USB ID `03f0:05b7`. Other HyperX models use other commands.

## Protocol

Messages are 62 bytes on the dongle's `hidraw` device and start with `66`.

| Bytes | Direction | Meaning |
|---|---|---|
| `66 89` | ask | Battery. The fifth byte of the reply is the percentage |
| `66 8a` | ask | Charging. The third byte is `1` or `0` |
| `66 86` | ask | Mic. The third byte is `1` when muted |
| `66 03 01`, `66 03 00` | set | Mute, unmute |
| `66 0a 01 01`, `66 0a 00 01` | event | The mic was muted, unmuted |
| `66 0b`, `66 0c`, `66 0f` | event | Power or charger changed |

`86` and `03` were found by testing on one headset, so a firmware update could change them. The rest builds on
[hx-cloud3-wireless-linux-driver](https://github.com/YaroslavTarasov2019/hx-cloud3-wireless-linux-driver) and
[HyperXMutePause](https://github.com/loollolka/HyperXMutePause).

## Development

```bash
python3 -m pytest               # tests, no headset needed
packaging/build.sh rpm deb      # packages in dist/
podman run --rm --security-opt label=disable -v "$PWD:/src" -w /src debian:12 packaging/build.sh appimage
```

To release, push a tag. CI builds the packages, installs them on Fedora, Debian and Ubuntu, and attaches them to a
GitHub release:

```bash
git tag v1.0.0 && git push origin v1.0.0
```

---

<sub>[MIT license](LICENSE). Not affiliated with HP or HyperX.</sub>
