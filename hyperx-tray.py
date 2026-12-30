#!/usr/bin/python3
"""Tray icon for the HyperX Cloud III Wireless headset.

Shows battery and mic state, mutes on click, keeps the OS mic in step with the headset
and turns the audio card off while the headset is off. Sleeps until the kernel or D-Bus
has something for it; the only timer is a battery check every BATTERY_EVERY seconds.
"""
import json
import os
import signal
import subprocess
import sys

import cairo
import gi
import pyudev

gi.require_version("Dbusmenu", "0.4")
from gi.repository import Dbusmenu, Gio, GLib  # noqa: E402

import hyperx  # noqa: E402

try:
    gi.require_version("GLibUnix", "2.0")
    from gi.repository import GLibUnix
    fd_add, signal_add = GLibUnix.fd_add_full, GLibUnix.signal_add
except (ValueError, ImportError, AttributeError):  # older GLib, such as Debian 12
    fd_add, signal_add = GLib.unix_fd_add_full, GLib.unix_signal_add

BATTERY_EVERY = 300
REPLY_MS = 1000
RECHECK_MS = 2000  # a headset that is switching off can still answer for a moment
LOW_LEVELS = (10, 20)  # ascending
PROFILE = "output:analog-stereo+input:mono-fallback"  # used if the last one is not known
APP_ID = "io.github.hyperx_tray"
SNI, SNI_PATH, MENU_PATH = "org.kde.StatusNotifierItem", "/StatusNotifierItem", "/MenuBar"
WATCHER = "org.kde.StatusNotifierWatcher"
SNI_XML = """<node><interface name="org.kde.StatusNotifierItem">
<property name="Category" type="s" access="read"/>
<property name="Id" type="s" access="read"/>
<property name="Title" type="s" access="read"/>
<property name="Status" type="s" access="read"/>
<property name="IconName" type="s" access="read"/>
<property name="IconPixmap" type="a(iiay)" access="read"/>
<property name="ToolTip" type="(sa(iiay)ss)" access="read"/>
<property name="ItemIsMenu" type="b" access="read"/>
<property name="Menu" type="o" access="read"/>
<method name="Activate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
<method name="SecondaryActivate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
<method name="ContextMenu"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
<method name="Scroll"><arg type="i" direction="in"/><arg type="s" direction="in"/></method>
<signal name="NewIcon"/><signal name="NewToolTip"/>
<signal name="NewStatus"><arg type="s"/></signal>
</interface></node>"""


def log(*args):
    print(*args, file=sys.stderr, flush=True)


def after(ms, func):
    """Call func once, ms from now. Returns the source id."""
    def run():
        func()
        return GLib.SOURCE_REMOVE
    return GLib.timeout_add(ms, run)


class Headset:
    """What the headset last told us. online is None until the first answer or timeout."""

    def __init__(self, send, changed):
        self.send = send
        self.changed = changed  # called with the set of fields that changed
        self.waiting = self.recheck = None
        self.reset()

    def reset(self):
        self.stop_waiting()
        if self.recheck is not None:
            GLib.source_remove(self.recheck)
            self.recheck = None
        self.online = self.battery = self.charging = self.muted = None

    def refresh(self):
        """Ask for everything. No battery answer within REPLY_MS means the headset is off."""
        if self.waiting is None:
            self.waiting = after(REPLY_MS, self.no_answer)
        for cmd in (hyperx.BATTERY, hyperx.CHARGING, hyperx.MIC_STATE):
            self.send(cmd)

    def stop_waiting(self):
        if self.waiting is not None:
            GLib.source_remove(self.waiting)
            self.waiting = None

    def no_answer(self):
        self.waiting = None
        self.update(online=False)

    def update(self, **new):
        changed = {k for k, v in new.items() if getattr(self, k) != v}
        for k, v in new.items():
            setattr(self, k, v)
        if changed:
            self.changed(changed)

    def report(self, data):
        if len(data) < 5 or data[0] != hyperx.REPORT:
            return
        kind = data[1]
        if kind == hyperx.BATTERY:
            self.stop_waiting()
            if 1 <= data[4] <= 100:
                self.update(battery=data[4], online=True)
            else:
                self.update(online=False)
        elif kind == hyperx.CHARGING:
            self.update(charging=bool(data[2]))
        elif kind == hyperx.MIC_STATE:
            self.update(muted=bool(data[2]))
        elif kind == hyperx.MIC_EVENT and data[3]:
            self.update(muted=bool(data[2]))
        elif kind != hyperx.SET_MIC_MUTE:
            # Something else happened (power, charger, link): ask again
            log("event", data[:6].hex(" "))
            self.refresh()
            if self.recheck is None:
                self.recheck = after(RECHECK_MS, self.check_again)

    def check_again(self):
        self.recheck = None
        self.refresh()


class LowBattery:
    """Decides when a low battery is worth a notification: once per level, never on the charger."""

    def __init__(self):
        self.warned = 101

    def check(self, battery, charging):
        """Return the level that was just crossed, or None."""
        if charging:
            self.warned = 101
            return None
        level = next((lv for lv in LOW_LEVELS if battery <= lv), None)
        if level is None or level >= self.warned:
            return None
        self.warned = level
        return level


def pactl(*args):
    env = {**os.environ, "LC_ALL": "C"}
    return subprocess.run(["pactl", *args], capture_output=True, text=True, timeout=5, check=True, env=env).stdout


def ours(kind):
    """The dongle's cards or real sources (no monitors)."""
    for item in json.loads(pactl("-f", "json", "list", kind)):
        props = item["properties"]
        if (props.get("device.vendor.id"), props.get("device.product.id")) == (hyperx.VENDOR, hyperx.PRODUCT) \
                and props.get("device.class") != "monitor":
            yield item


class Audio:
    """Applies the headset's state to its own card and mic, and to nothing else.

    A card or mic can take a moment to appear, so each change is checked and retried for
    a few seconds. After that nothing runs until the next change.
    """

    RETRY_MS, TRIES = 500, 20

    def __init__(self):
        self.profile = PROFILE
        self.want_on = self.want_muted = None  # None means nothing to apply
        self.timer = None

    def apply(self, on=None, muted=None):
        if on is not None:
            self.want_on = on
        if muted is not None:
            self.want_muted = muted
        self.tries = self.TRIES
        if self.timer is not None:
            GLib.source_remove(self.timer)
        self.step()

    def step(self):
        self.timer = None
        try:
            done = self.converge()
        except (subprocess.SubprocessError, OSError, ValueError) as e:
            log("audio:", e)
            done = False
        self.tries -= 1
        if not done and self.tries > 0:
            self.timer = after(self.RETRY_MS, self.step)
        elif not done:
            log("audio: gave up")

    def converge(self):
        """Move one step closer. True when the system is as wanted."""
        if self.want_on is not None:
            card = next(ours("cards"), None)
            if card is None:
                return False
            active = card["active_profile"]
            if (active != "off") != self.want_on:
                if not self.want_on:
                    self.profile = active
                pactl("set-card-profile", card["name"], self.profile if self.want_on else "off")
                return False  # look again to be sure it stuck
            if not self.want_on:
                self.want_on = self.want_muted = None
                return True
            self.want_on = None
        if self.want_muted is not None:
            source = next(ours("sources"), None)
            if source is None:
                return False
            if source["mute"] != self.want_muted:
                pactl("set-source-mute", source["name"], str(int(self.want_muted)))
                return False
            self.want_muted = None
        return True

    def cancel(self):
        if self.timer is not None:
            GLib.source_remove(self.timer)
            self.timer = None
        self.want_on = self.want_muted = None

    def restore(self):
        """On quit: do not leave the card turned off."""
        self.cancel()
        try:
            for card in ours("cards"):
                if card["active_profile"] == "off":
                    pactl("set-card-profile", card["name"], self.profile)
        except (subprocess.SubprocessError, OSError, ValueError) as e:
            log("audio:", e)


def draw(online, battery, charging, muted, height=40):
    """Headset glyph plus the battery level, as an SNI pixmap (width, height, ARGB bytes)."""
    u = height / 20
    text = f"{battery}%" if online and battery else ""
    scratch = cairo.Context(cairo.ImageSurface(cairo.FORMAT_ARGB32, 1, 1))

    def font(c):
        c.select_font_face("sans-serif", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        c.set_font_size(17 * u)
    font(scratch)
    width = int(20 * u + (scratch.text_extents(text).x_advance + 3 * u if text else 0))
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, width, height)
    c = cairo.Context(surface)

    if not online:
        c.set_source_rgb(.55, .55, .55)
    else:
        c.set_source_rgb(1, 1, 1)
    c.set_line_width(2.4 * u)
    c.arc(10 * u, 10 * u, 7.5 * u, 3.14159, 0)
    c.stroke()
    for x in (1, 14.5):
        c.rectangle(x * u, 9.5 * u, 4.5 * u, 8 * u)
    c.fill()
    if online and muted:
        c.set_source_rgb(1, .25, .25)
        c.set_line_width(3 * u)
        c.move_to(2 * u, 18.5 * u)
        c.line_to(18 * u, 1.5 * u)
        c.stroke()
    if text:
        if charging:
            c.set_source_rgb(.35, .9, .4)
        elif battery <= LOW_LEVELS[-1]:
            c.set_source_rgb(1, .35, .35)
        else:
            c.set_source_rgb(1, 1, 1)
        font(c)
        c.move_to(22 * u, 16 * u)
        c.show_text(text)
    surface.flush()

    # cairo: premultiplied, native order. SNI: straight alpha, A R G B bytes.
    out = bytearray()
    raw, stride = memoryview(surface.get_data()), surface.get_stride()
    for y in range(height):
        for pixel in raw[y * stride:y * stride + width * 4].cast("I"):
            a = pixel >> 24
            if a:
                out += bytes((a, *(min(255, (pixel >> s & 255) * 255 // a) for s in (16, 8, 0))))
            else:
                out += b"\0\0\0\0"
    return width, height, bytes(out)


class Tray:
    def __init__(self, bus, toggle, quit_):
        self.bus = bus
        self.toggle = toggle
        self.status, self.text = "Passive", ""
        self.pixmap = draw(False, None, None, None)
        node = Gio.DBusNodeInfo.new_for_xml(SNI_XML)
        # GLib before 2.84 only has the short name
        register = getattr(bus, "register_object_with_closures2", None) or bus.register_object
        register(SNI_PATH, node.interfaces[0], self.on_call, self.on_get, None)

        self.menu = Dbusmenu.Server.new(MENU_PATH)
        root = Dbusmenu.Menuitem.new()
        self.items = {}
        for key, action in (("battery", None), ("mic", None), ("mute", toggle), ("quit", quit_)):
            item = self.items[key] = Dbusmenu.Menuitem.new()
            item.property_set_bool(Dbusmenu.MENUITEM_PROP_ENABLED, action is not None)
            if action:
                item.connect("item-activated", lambda _i, _t, act=action: act())
            root.child_append(item)
        self.items["quit"].property_set(Dbusmenu.MENUITEM_PROP_LABEL, "Quit")
        self.menu.set_root(root)
        # Also registers again if the bar restarts
        Gio.bus_watch_name_on_connection(bus, WATCHER, Gio.BusNameWatcherFlags.NONE, self.register, None)

    def register(self, *_):
        self.bus.call(WATCHER, "/StatusNotifierWatcher", WATCHER, "RegisterStatusNotifierItem",
                      GLib.Variant("(s)", (self.bus.get_unique_name(),)), None, Gio.DBusCallFlags.NONE, -1, None, None)

    def on_call(self, _bus, _sender, _path, _iface, method, _params, invocation):
        invocation.return_value(None)
        if method == "Activate":
            self.toggle()

    def on_get(self, _bus, _sender, _path, _iface, name):
        return {
            "Category": lambda: GLib.Variant("s", "Hardware"),
            "Id": lambda: GLib.Variant("s", "hyperx-tray"),
            "Title": lambda: GLib.Variant("s", "HyperX headset"),
            "Status": lambda: GLib.Variant("s", self.status),
            "IconName": lambda: GLib.Variant("s", ""),
            "IconPixmap": lambda: GLib.Variant("a(iiay)", [self.pixmap]),
            "ToolTip": lambda: GLib.Variant("(sa(iiay)ss)", ("", [], "HyperX Cloud III Wireless", self.text)),
            "ItemIsMenu": lambda: GLib.Variant("b", False),
            "Menu": lambda: GLib.Variant("o", MENU_PATH),
        }[name]()

    def show(self, plugged, headset):
        online = bool(headset.online)
        battery = f"Battery: {headset.battery}%{', charging' if headset.charging else ''}" if online else "Headset off"
        mic = {True: "Mic: muted", False: "Mic: on"}.get(headset.muted if online else None, "Mic: unavailable")
        for key, label in (("battery", battery), ("mic", mic), ("mute", "Unmute" if headset.muted else "Mute")):
            self.items[key].property_set(Dbusmenu.MENUITEM_PROP_LABEL, label)
        self.items["mute"].property_set_bool(Dbusmenu.MENUITEM_PROP_ENABLED, online)
        self.text = f"{battery}\n{mic}" if online else battery
        self.pixmap = draw(online, headset.battery, headset.charging, headset.muted)
        self.emit("NewIcon")
        self.emit("NewToolTip")
        status = "Active" if plugged else "Passive"
        if status != self.status:
            self.status = status
            self.emit("NewStatus", GLib.Variant("(s)", (status,)))

    def emit(self, name, args=None):
        self.bus.emit_signal(None, SNI_PATH, SNI, name, args)


class App:
    def __init__(self):
        self.loop = GLib.MainLoop()
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION)
        self.fd = self.watch = None
        self.seen_state = False  # the first state after start or plug-in is not a change
        self.low = LowBattery()
        self.audio = Audio()
        self.headset = Headset(self.send, self.on_change)
        self.tray = Tray(self.bus, self.toggle, self.loop.quit)

        monitor = pyudev.Monitor.from_netlink(pyudev.Context())
        monitor.filter_by("hidraw")
        monitor.start()
        self.monitor = monitor
        fd_add(GLib.PRIORITY_DEFAULT, monitor.fileno(), GLib.IOCondition.IN, self.on_udev)
        try:
            self.system = Gio.bus_get_sync(Gio.BusType.SYSTEM)
            self.system.signal_subscribe("org.freedesktop.login1", "org.freedesktop.login1.Manager", "PrepareForSleep",
                                         "/org/freedesktop/login1", None, Gio.DBusSignalFlags.NONE, self.on_sleep)
        except GLib.Error as e:
            log("no refresh after sleep:", e.message)
        for sig in (signal.SIGTERM, signal.SIGINT):
            signal_add(GLib.PRIORITY_DEFAULT, sig, self.loop.quit)
        GLib.timeout_add_seconds(BATTERY_EVERY, self.on_timer)

    # --- dongle ---

    def open(self):
        if self.fd is not None or not (path := hyperx.find()):
            return
        try:
            self.fd = os.open(path, os.O_RDWR | os.O_NONBLOCK | os.O_CLOEXEC)
        except OSError as e:
            log(f"{path}: {e.strerror}. Is 70-hyperx-cloud3.rules installed?")
            return
        self.watch = fd_add(GLib.PRIORITY_DEFAULT, self.fd, GLib.IOCondition.IN, self.on_input)
        log("dongle connected:", path)
        self.seen_state = False
        self.headset.reset()
        self.headset.refresh()

    def close(self):
        if self.fd is None:
            return
        GLib.source_remove(self.watch)
        os.close(self.fd)
        self.fd = self.watch = None
        self.headset.reset()
        self.audio.cancel()
        self.tray.show(False, self.headset)
        log("dongle disconnected")

    def on_udev(self, _fd, _cond):
        while (device := self.monitor.poll(timeout=0)) is not None:
            if device.action == "remove" and self.fd is not None and hyperx.find() is None:
                self.close()
            elif device.action == "add":
                self.open()
        return GLib.SOURCE_CONTINUE

    def on_input(self, fd, _cond):
        try:
            data = os.read(fd, 64)
        except BlockingIOError:
            return GLib.SOURCE_CONTINUE
        except OSError:
            data = b""
        if not data:
            self.close()  # unplugged; also removes this watch
            return GLib.SOURCE_CONTINUE
        self.headset.report(data)
        return GLib.SOURCE_CONTINUE

    def send(self, *data):
        if self.fd is None:
            return
        try:
            os.write(self.fd, hyperx.packet(*data))
        except OSError as e:
            log("send:", e)

    def on_timer(self):
        if self.headset.online:  # a headset that is off announces itself when it comes back
            self.headset.refresh()
        return GLib.SOURCE_CONTINUE

    def on_sleep(self, *args):
        if not args[-1].unpack()[0] and self.fd is not None:  # woke up
            self.headset.refresh()

    # --- reactions ---

    def toggle(self):
        if self.headset.online:
            # The headset answers with a mic event, which updates the icon and the OS
            self.send(hyperx.SET_MIC_MUTE, int(not self.headset.muted))

    def on_change(self, changed):
        h = self.headset
        log("state:", {k: getattr(h, k) for k in ("online", "battery", "charging", "muted")})
        if "online" in changed:
            known = self.seen_state
            self.seen_state = True
            self.audio.apply(on=h.online, muted=h.muted if h.online else None)
            if known:
                if h.online:
                    self.notify("HyperX headset on", f"Battery {h.battery}%")
                else:
                    self.notify("HyperX headset off", "Audio device disabled")
        if "muted" in changed and h.online:
            self.audio.apply(muted=h.muted)
        if h.online and h.battery and h.charging is not None and changed & {"battery", "charging", "online"}:
            if level := self.low.check(h.battery, h.charging):
                self.notify("HyperX battery low", f"{h.battery}% left", urgent=level == LOW_LEVELS[0])
        self.tray.show(True, h)

    def notify(self, title, body, urgent=False):
        hints = {"urgency": GLib.Variant("y", 2 if urgent else 1)}
        args = GLib.Variant("(susssasa{sv}i)", ("HyperX", 0, "audio-headset", title, body, [], hints, -1))
        self.bus.call("org.freedesktop.Notifications", "/org/freedesktop/Notifications",
                      "org.freedesktop.Notifications", "Notify", args, None, Gio.DBusCallFlags.NONE, -1, None, None)

    def run(self):
        reply = self.bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                                   "RequestName", GLib.Variant("(su)", (APP_ID, 4)), None, 0, -1, None)
        if reply.unpack()[0] != 1:
            sys.exit("hyperx-tray is already running")
        self.open()
        self.loop.run()
        self.audio.restore()


if __name__ == "__main__":
    App().run()
