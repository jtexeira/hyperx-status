import importlib.util
import json
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location("tray", Path(__file__).with_name("hyperx-tray.py"))
tray = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tray)


@pytest.fixture
def headset():
    h = tray.Headset(lambda *cmd: h.sent.append(cmd), lambda changed: h.changes.append(changed))
    h.sent, h.changes = [], []
    yield h
    h.reset()


def report(text):
    return bytes.fromhex(text).ljust(62, b"\0")


def test_replies_from_the_real_headset(headset):
    headset.refresh()
    for line in ("66 89 10 47 5f", "66 8a 01", "66 86 01"):
        headset.report(report(line))
    assert (headset.online, headset.battery, headset.charging, headset.muted) == (True, 95, True, True)
    assert headset.waiting is None


def test_mic_event_but_not_the_one_sent_at_power_off(headset):
    headset.report(report("66 0a 01 01"))
    assert headset.muted is True
    headset.report(report("66 0a 00 00"))
    assert headset.muted is True
    assert len(headset.sent) == 3 and headset.recheck is not None


def test_no_answer_or_empty_battery_means_off(headset):
    headset.refresh()
    headset.stop_waiting()
    headset.no_answer()
    assert headset.online is False
    headset.report(report("66 89 10 47 5f"))
    headset.report(report("66 89 00 00 00"))
    assert headset.online is False


def test_unknown_event_asks_again_and_same_state_is_silent(headset):
    headset.report(report("66 0f 01"))
    assert len(headset.sent) == 3
    headset.report(report("66 86 00"))
    headset.report(report("66 86 00"))
    assert headset.changes == [{"muted"}]


def test_low_battery_warns_once_per_level():
    low = tray.LowBattery()
    assert [low.check(b, False) for b in (50, 21, 20, 19, 20, 10, 9)] == [None, None, 20, None, None, 10, None]
    assert low.check(9, True) is None
    assert low.check(15, False) == 20
    assert tray.LowBattery().check(5, False) == 10


@pytest.fixture
def pulse(monkeypatch):
    """Two cards and three sources; only the dongle's may ever be touched."""
    def props(vendor, cls="sound"):
        return {"device.vendor.id": vendor, "device.product.id": "0x05b7", "device.class": cls}
    state = {
        "cards": [{"name": "other", "active_profile": "on", "properties": props("0x1111")},
                  {"name": "hyperx", "active_profile": "my-profile", "properties": props("0x03f0")}],
        "sources": [{"name": "camera", "mute": False, "properties": props("0x1111")},
                    {"name": "monitor", "mute": False, "properties": props("0x03f0", "monitor")},
                    {"name": "mic", "mute": False, "properties": props("0x03f0")}],
        "calls": []}

    def pactl(*args):
        if args[0] == "-f":
            return json.dumps(state[args[-1]])
        state["calls"].append(args)
        for item in state["cards"] + state["sources"]:
            if item["name"] == args[1]:
                item.update({"active_profile": args[2]} if "card" in args[0] else {"mute": args[2] == "1"})
    monkeypatch.setattr(tray, "pactl", pactl)
    return state


def settle(audio):
    while audio.timer is not None:
        tray.GLib.source_remove(audio.timer)
        audio.step()


def test_card_goes_off_and_comes_back_with_its_profile_and_mute(pulse):
    audio = tray.Audio()
    audio.apply(on=False)
    settle(audio)
    audio.apply(on=True, muted=True)
    settle(audio)
    assert pulse["calls"] == [("set-card-profile", "hyperx", "off"), ("set-card-profile", "hyperx", "my-profile"),
                              ("set-source-mute", "mic", "1")]


def test_quit_restores_the_card(pulse):
    audio = tray.Audio()
    audio.apply(on=False)
    audio.restore()
    assert pulse["cards"][1]["active_profile"] == "my-profile" and audio.timer is None


def test_missing_card_gives_up(pulse):
    pulse["cards"].clear()
    audio = tray.Audio()
    audio.apply(on=False)
    settle(audio)
    assert audio.tries == 0 and pulse["calls"] == []
