"""Offscreen behaviour tests for main.py (statuses, profiles, window chrome).

Run:  python test_statuses_offscreen.py
Uses QT_QPA_PLATFORM=offscreen and a throw-away APPDATA; never touches the
real user profile or opens audio streams / native dialogs.
"""
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
TMP = Path(tempfile.mkdtemp(prefix="mellowtuber_test_"))
os.environ["APPDATA"] = str(TMP / "appdata_legacy")
os.environ["MELLOWTUBER_DATA_DIR"] = str(TMP / "data")

from PySide6.QtCore import Qt, QTimer, QPoint, QPointF, QAbstractAnimation
from PySide6.QtGui import QColor, QFont, QImage, QWheelEvent, QFontDatabase
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QMessageBox, QAbstractSpinBox, QLabel, QPushButton,
)

import main

# Legacy behaviour tests below use an empty default profile; bundled starter
# characters are tested separately in section [30] with the real function.
_real_starter_profile_dirs = main.starter_profile_dirs
main.starter_profile_dirs = lambda: []

PASSED, FAILED = [], []


def check(name, condition, extra=""):
    if condition:
        PASSED.append(name)
        print(f"  ok   {name}")
    else:
        FAILED.append(name)
        print(f"  FAIL {name}  {extra}")


def pump(ms):
    """Process events for ms milliseconds (waits for animations/timers)."""
    end = time.monotonic() + ms / 1000.0
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)
    app.processEvents()


def wait_panel(win):
    pump(main.PANEL_ANIM_MS + 160)


def wait_scroll():
    pump(main.WHEEL_SCROLL_DURATION + 150)


def ui_font(pt):
    font = QFont()
    font.setFamilies(["Quicksand", "Segoe UI"])
    font.setPointSize(pt)
    return font


def wheel_event(widget, delta=-120, modifiers=Qt.KeyboardModifier.NoModifier):
    local = QPointF(widget.width() / 2.0, widget.height() / 2.0)
    glob = QPointF(widget.mapToGlobal(QPoint(int(local.x()), int(local.y()))))
    return QWheelEvent(
        local, glob, QPoint(0, 0), QPoint(0, delta),
        Qt.MouseButton.NoButton, modifiers,
        Qt.ScrollPhase.NoScrollPhase, False,
    )


def send_wheel(widget, delta=-120, modifiers=Qt.KeyboardModifier.NoModifier):
    QApplication.sendEvent(widget, wheel_event(widget, delta, modifiers))


def write_config(profiles=None, active="p1", language="en"):
    cfg = {
        "language": language,
        "active_profile": active,
        "profiles": profiles if profiles is not None else [
            {"id": "p1", "name": "Character 1", "data": {"image_list": []}},
        ],
        "status_conflict_warn": True,
        "panel_open": False,
        "onboarding_shown": True,
    }
    main.CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    main.CONFIG_PATH.write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")


# --------------------------------------------------------------------------
# Fixtures: fake PNGs, patched audio, patched file dialog / message boxes
# --------------------------------------------------------------------------
SRC = TMP / "src_pngs"
SRC.mkdir()
COLORS = ["#ff0000", "#00ff00", "#0000ff", "#ffff00", "#ff00ff", "#00ffff"]


def make_png(name, color):
    # QImage.save is used because QPixmap.save crashes in the offscreen
    # plugin build on this machine; the app itself loads QPixmap(path) fine.
    img = QImage(64, 64, QImage.Format.Format_ARGB32)
    img.fill(QColor(color))
    path = SRC / name
    assert img.save(str(path)), f"cannot save {path}"
    return str(path)


PNGS = [make_png(f"p{i}.png", c) for i, c in enumerate(COLORS)]

audio_calls = {"start": 0, "stop": 0}


def fake_start(self, device):
    audio_calls["start"] += 1
    self.stream = object()  # truthy fake stream; no real device is opened
    self.level = 0.0


def fake_stop(self):
    audio_calls["stop"] += 1
    self.stream = None


main.AudioMeter.start = fake_start
main.AudioMeter.stop = fake_stop


class _MsgBox(QMessageBox):
    """Real QMessageBox for the conflict dialog, silent stubs otherwise."""

    @staticmethod
    def warning(*args, **kwargs):
        return None

    @staticmethod
    def question(*args, **kwargs):
        return QMessageBox.StandardButton.Yes


main.QMessageBox = _MsgBox

open_queue = []


class _FileDialog:
    last_caption = ""
    last_filter = ""

    @staticmethod
    def getOpenFileName(parent=None, caption="", directory="", filter=""):
        _FileDialog.last_caption = caption
        _FileDialog.last_filter = filter
        return (open_queue.pop(0) if open_queue else ""), filter


main.QFileDialog = _FileDialog


class _InputDialog:
    answer = ("", False)

    @staticmethod
    def getText(parent=None, title="", label="", text=""):
        return _InputDialog.answer


main.QInputDialog = _InputDialog

app = QApplication(sys.argv)
app.setStyle("Fusion")
wins = []  # keep windows alive for the whole run


def new_window():
    win = main.MainWindow()
    wins.append(win)
    win.show()
    app.processEvents()
    return win


def statuses(win):
    return {i["key"]: i.get("status") for i in win.image_list}


def pick(win, key, status):
    """Select a status in the image's row combo (real signal path)."""
    combo = win.status_combos[key]
    index = combo.findData(status)
    assert index >= 0, f"status {status!r} not offered for {key}"
    combo.setCurrentIndex(index)
    app.processEvents()


def force_blink(win):
    win.last_blink = time.monotonic() - 1000.0
    win.update_avatar()


def drag_threshold(win, key, value):
    """Simulate dragging a marker on the ThresholdScale widget."""
    scale = win.threshold_scale
    scale.active_key = key
    scale._move_active(scale._x(value))
    scale.active_key = None
    app.processEvents()


def switch_profile(win, pid):
    win.profile_combo.setCurrentIndex(win.profile_combo.findData(pid))
    app.processEvents()


def add_slot(win):
    """Click "+": adds an empty image slot (no dialog, no file)."""
    win.add_image()
    app.processEvents()
    return win.image_list[-1]["key"]


def fill_slot(win, key, png):
    """Choose a PNG for an image slot via Replace."""
    open_queue.append(png)
    win.replace_image(key)
    app.processEvents()


def add_filled_image(win, png):
    key = add_slot(win)
    fill_slot(win, key, png)
    return key


img_dir = main.IMAGES_DIR

# ==========================================================================
print("\n[1] Fresh start: one default profile, empty images, no topmost")
win = new_window()
check("image list empty", win.image_list == [])
check("thresholds empty", win.thresholds == {})
check("ruler empty", win.threshold_scale.order == [])
check("view has no state", win.view.state is None)
check("one default profile", len(win.profiles) == 1
      and win.profiles[0]["id"] == "p1"
      and win.profiles[0]["name"] == "Character 1"
      and win.active_profile_id == "p1", win.profiles)
check("profile combo shows it", win.profile_combo.count() == 1
      and win.profile_combo.currentData() == "p1"
      and win.profile_combo.currentText() == "Character 1")
check("no 'always on top' control", not hasattr(win, "topmost"))
check("no 'always on top' checkbox in panel",
      all("top" not in cb.text().lower() and "поверх" not in cb.text().lower()
          for cb in win.findChildren(main.QCheckBox)))
check("main window is not topmost",
      not bool(win.windowFlags() & Qt.WindowType.WindowStaysOnTopHint))
check("Quicksand font family is registered", "Quicksand" in QFontDatabase.families())
app_families = app.font().families()
check("application font is Quicksand with Segoe UI fallback",
      app_families and app_families[0] == "Quicksand" and "Segoe UI" in app_families,
      app_families)
check("application font size is 10pt", app.font().pointSize() == 10, app.font().pointSize())
check("stylesheet uses Quicksand with Segoe UI fallback",
      'font-family: "Quicksand", "Segoe UI"' in win.styleSheet())
check("ThresholdScale helper font uses Quicksand + Segoe UI",
      main.ui_font(8).families()[:2] == ["Quicksand", "Segoe UI"]
      and main.ui_font(8, bold=True).weight() == QFont.Weight.Bold)

# ==========================================================================
print("\n[1b] Open settings panel stays visible when the window is inactive")
win.panel_open = True
win._window_active = True
win._sync_overlay()
app.processEvents()
check("panel visible when open + active", win.panel.isVisible())
wait_panel(win)
check("open panel settles at PANEL_WIDTH after animation",
      win.panel.width() == main.PANEL_WIDTH and win._panel_width == main.PANEL_WIDTH,
      win.panel.width())
win._window_active = False  # what the poll sees while a file dialog is open
win._sync_overlay()
app.processEvents()
check("panel stays visible when window becomes inactive", win.panel.isVisible())
check("arrow stays visible with open panel", win.arrow.isVisible())
check("deactivation does not start/restart the panel animation",
      win._panel_anim.state() != QAbstractAnimation.State.Running
      and win.panel.width() == main.PANEL_WIDTH, win.panel.width())
win._refresh_activation()  # activation poll: isActiveWindow() is False here
app.processEvents()
check("panel survives the activation poll", win.panel.isVisible())
check("poll keeps open panel at PANEL_WIDTH",
      win.panel.width() == main.PANEL_WIDTH
      and win._panel_anim.state() != QAbstractAnimation.State.Running)
win._window_active = True
win._sync_overlay()
win.panel_open = False
win._window_active = False
win._sync_overlay()
check("closed panel + inactive: arrow hidden", not win.arrow.isVisible())
wait_panel(win)
check("closed panel + inactive: panel hidden", not win.panel.isVisible())
win._window_active = True
win._sync_overlay()
check("closed panel + active: arrow visible", win.arrow.isVisible())
check("closed panel + active: panel hidden", not win.panel.isVisible())

# ==========================================================================
print("\n[2] Add images: new images get NO status (never steal an assigned one)")
open_queue.clear()
for _ in range(3):
    win.add_image()
check("'+' adds slots without opening a file dialog", open_queue == [])
check("'+' creates empty slots (no file)", [(i["file"], i["status"]) for i in win.image_list]
      == [("", ""), ("", ""), ("", "")], win.image_list)
for _slot_key, _png in zip([i["key"] for i in win.image_list], PNGS[:3]):
    fill_slot(win, _slot_key, _png)
check("Replace fills every slot with a PNG", all(
    k in win.view.images and Path(win.image_paths[k]).is_file()
    for k in [i["key"] for i in win.image_list]))
k1, k2, k3 = [i["key"] for i in win.image_list]
check("new images have no status", [i["status"] for i in win.image_list] == ["", "", ""],
      [i["status"] for i in win.image_list])
check("new images have no thresholds", win.thresholds == {})
check("ruler stays empty for unassigned images", win.threshold_scale.order == [])
check("row combos show 'Not assigned'",
      all(win.status_combos[k].currentData() == "" for k in (k1, k2, k3)))
win.audio.stream = object()
win.audio.level = 0.9
win.update_avatar()
check("unassigned images are not displayed", win.view.state is None)
win.audio.stream = None
win.audio.level = 0.0
check("paint without state does not crash", not win.view.grab().isNull())

print("\n[2b] Assigning talk statuses manually gives independent thresholds")
pick(win, k1, "talk1")
pick(win, k2, "talk2")
pick(win, k3, "talk3")
check("statuses talk1/2/3", statuses(win) == {k1: "talk1", k2: "talk2", k3: "talk3"})
check("thresholds 0.10/0.20/0.30 on assignment",
      [win.thresholds[k] for k in (k1, k2, k3)] == [0.10, 0.20, 0.30])
check("ruler has 3 markers", win.threshold_scale.order == [k1, k2, k3])
check("marker numbers = talk numbers",
      win.threshold_scale.numbers == {k1: 1, k2: 2, k3: 3})
drag_threshold(win, k2, 0.15)
check("thresholds independent", win.thresholds == {k1: 0.10, k2: 0.15, k3: 0.30})
check("ruler reflects dragged value", win.threshold_scale.values[k2] == 0.15)
check("ruler keeps other markers untouched",
      win.threshold_scale.values[k1] == 0.10
      and win.threshold_scale.values[k3] == 0.30)
win.audio.stream = object()
win.audio.level = 0.50
win.update_avatar()
check("highest reached threshold wins (talk3)", win.view.state == k3)
win.audio.level = 0.20
win.update_avatar()
check("talk2 (0.15) chosen over talk1 (0.10)", win.view.state == k2)
win.audio.level = 0.05
win.hold_until = 0
win.update_avatar()
check("no talk reached and no idle -> background only", win.view.state is None)
win.audio.stream = None
win.audio.level = 0.0

print("\n[2c] Bug 2: adding a 4th image leaves all assigned statuses alone")
k4_extra = add_filled_image(win, PNGS[3])
check("4th image has no status", statuses(win)[k4_extra] == "", statuses(win))
check("assigned statuses untouched",
      statuses(win)[k1] == "talk1" and statuses(win)[k2] == "talk2"
      and statuses(win)[k3] == "talk3", statuses(win))
check("ruler unchanged (3 talk markers)",
      win.threshold_scale.order == [k1, k2, k3])
check("4th image combo shows 'Not assigned'",
      win.status_combos[k4_extra].currentData() == "")
win.delete_image(k4_extra)  # QMessageBox.question stub answers Yes
check("delete keeps statuses", statuses(win) == {k1: "talk1", k2: "talk2", k3: "talk3"})
check("delete keeps ruler", win.threshold_scale.order == [k1, k2, k3])

# ==========================================================================
print("\n[3] Silence image: no marker, shown without microphone")
pick(win, k1, "idle")
check("k1 is idle", statuses(win)[k1] == "idle")
check("idle has no ruler marker", k1 not in win.threshold_scale.values)
check("ruler numbers 2 and 3", win.threshold_scale.numbers == {k2: 2, k3: 3})
check("threshold label lists talk only",
      "1:" not in win.threshold_values_label.text()
      and "2:0.15" in win.threshold_values_label.text()
      and "3:0.30" in win.threshold_values_label.text(),
      win.threshold_values_label.text())
win.audio.stop()  # microphone unavailable: no stream, level 0
check("audio stream is None", win.audio.stream is None)
win.hold_until = 0
win.audio.level = 0.0
win.update_avatar()
check("idle shown with microphone unavailable", win.view.state == k1)
win._set_audio_status("audio.error", e="boom")
win.update_avatar()
check("idle shown on microphone error", win.view.state == k1)

# ==========================================================================
print("\n[4] Conflict: confirm moves the status and clears the old owner")
asked = []
win._status_conflict_dialog = lambda status, name: (asked.append((status, name)), True)[1]
pick(win, k2, "idle")  # idle is held by k1
check("dialog asked about idle / Image 1", asked == [("idle", "Image 1")], asked)
check("k2 now idle, k1 not assigned",
      statuses(win)[k2] == "idle" and statuses(win)[k1] == "", statuses(win))
check("k1 combo shows 'Not assigned'", win.status_combos[k1].currentData() == "")
check("k1 unassigned not on ruler", k1 not in win.threshold_scale.values)
win.audio.stream = object()
win.audio.level = 0.9
win.update_avatar()
check("unassigned image is never displayed", win.view.state == k3,
      f"state={win.view.state}")
win.audio.stream = None
win.audio.level = 0.0
check("after k2 became silence the ruler holds only talk3",
      set(win.threshold_scale.values) == {k3}, set(win.threshold_scale.values))

# ==========================================================================
print("\n[5] Conflict: cancel keeps everything and reverts the combo")
win._status_conflict_dialog = lambda status, name: False
pick(win, k3, "idle")  # idle is held by k2
check("cancel: statuses unchanged",
      statuses(win)[k2] == "idle" and statuses(win)[k3] == "talk3")
check("cancel: combo reverted to talk3", win.status_combos[k3].currentData() == "talk3")

# ==========================================================================
print("\n[6] Status exchange (rotation) through conflicts")
win._status_conflict_dialog = lambda status, name: True
# current: k1 "", k2 idle, k3 talk3  ->  target: k1 "", k2 talk3, k3 idle
pick(win, k3, "idle")   # steals idle from k2 -> k2 ""
pick(win, k2, "talk3")  # steals talk3 from k3 -> k3 keeps idle
check("rotation result", statuses(win) == {k1: "", k2: "talk3", k3: "idle"},
      statuses(win))
check("combos follow rotation",
      win.status_combos[k1].currentData() == ""
      and win.status_combos[k2].currentData() == "talk3"
      and win.status_combos[k3].currentData() == "idle")

# ==========================================================================
print("\n[7] Real conflict dialog (real QMessageBox, auto-clicked) + flag")
del win._status_conflict_dialog  # restore the real dialog method
check("warn flag on by default", win.status_conflict_warn is True)
auto_state = {"opened": False, "text": "", "checkbox": "", "buttons": []}


def auto_answer():
    box = app.activeModalWidget()
    if not isinstance(box, QMessageBox):
        for widget in app.topLevelWidgets():
            if isinstance(widget, QMessageBox) and widget.isVisible():
                box = widget
                break
    if not isinstance(box, QMessageBox):
        return
    auto_state["opened"] = True
    auto_state["text"] = box.text()
    checkbox = box.findChild(QCheckBox)
    if checkbox is not None:
        auto_state["checkbox"] = checkbox.text()
        checkbox.setChecked(True)
    buttons = box.buttons()
    auto_state["buttons"] = [box.buttonRole(b) for b in buttons]
    for button in buttons:
        if box.buttonRole(button) == QMessageBox.ButtonRole.YesRole:
            button.click()
            break


QTimer.singleShot(0, auto_answer)
pick(win, k1, "idle")  # idle is held by k3 -> real dialog opens
check("real dialog opened", auto_state["opened"])
check("dialog mentions status and occupant",
      "Silence" in auto_state["text"] and "Image 3" in auto_state["text"],
      auto_state["text"])
check("dialog text asks to reassign", "Reassign?" in auto_state["text"])
check("dialog has Yes/No roles",
      QMessageBox.ButtonRole.YesRole in auto_state["buttons"]
      and QMessageBox.ButtonRole.NoRole in auto_state["buttons"])
check("dialog checkbox text", auto_state["checkbox"] == "Don't ask again",
      auto_state["checkbox"])
check("confirmed: k1 idle, k3 not assigned",
      statuses(win)[k1] == "idle" and statuses(win)[k3] == "", statuses(win))
check("'don't ask again' flag turned off", win.status_conflict_warn is False)

# Guard: if a dialog unexpectedly opened, close it so the test cannot hang.
QTimer.singleShot(2500, lambda: (app.activeModalWidget() and app.activeModalWidget().close()))
auto_state["opened"] = False
pick(win, k3, "idle")  # idle is held by k1 -> silent reassignment
check("no dialog after 'don't ask again'", auto_state["opened"] is False)
check("silent reassignment done",
      statuses(win)[k3] == "idle" and statuses(win)[k1] == "", statuses(win))

# ==========================================================================
print("\n[8] Blink image assignment and overlay display")
pick(win, k1, "blink")
check("k1 is blink", statuses(win)[k1] == "blink")
check("blink has no ruler marker", k1 not in win.threshold_scale.values)
check("ruler has only talk3 (number 3)",
      win.threshold_scale.order == [k2] and win.threshold_scale.numbers == {k2: 3})
win.audio.stream = None  # mic unavailable -> idle is the base image
win.audio.level = 0.0
win.blink_until = 0
win.update_avatar()
check("base image is idle (k3)", win.view.state == k3)
check("not blinking yet", win.view.blink_active is False)
force_blink(win)
check("blink overlay active on the blink image",
      win.view.blink_active and win.view.blink_key == k1)
check("blink keeps the base image underneath", win.view.state == k3)
check("paint with blink overlay does not crash", not win.view.grab().isNull())

win.audio.stream = object()
drag_threshold(win, k2, 0.42)
win.audio.level = 0.5
force_blink(win)
check("blink overlay also works over talk image",
      win.view.state == k2 and win.view.blink_active and win.view.blink_key == k1)

# ==========================================================================
print("\n[9] Hold 0.12 s and blink gating while talking")
win.audio.level = 0.5
win.update_avatar()
check("talk3 shown at level 0.5", win.view.state == k2)
win.audio.level = 0.0
win.update_avatar()
check("hold keeps talk image right after level drops", win.view.state == k2)
time.sleep(0.15)
win.update_avatar()
check("after hold expires -> idle", win.view.state == k3)
win.blink_during_voice.setChecked(False)
win.blink_until = 0
win.audio.level = 0.5
force_blink(win)
check("no blink during talk when 'blink while speaking' is off",
      win.view.blink_active is False)
win.audio.level = 0.0
time.sleep(0.15)
win.blink_until = 0
force_blink(win)
check("blinks while silent even with 'blink while speaking' off",
      win.view.blink_active and win.view.blink_key == k1)
win.blink_during_voice.setChecked(True)
win.blink_until = 0

# ==========================================================================
print("\n[10] New image + manual talk assignment (threshold above talk max)")
k4 = add_filled_image(win, PNGS[3])
check("new image has no status even with blink/talk3/idle present",
      statuses(win)[k4] == "" and statuses(win)[k2] == "talk3"
      and statuses(win)[k3] == "idle" and statuses(win)[k1] == "blink",
      statuses(win))
check("ruler unchanged before assignment",
      win.threshold_scale.numbers == {k2: 3})
pick(win, k4, "talk1")
check("manual talk1 assignment gets threshold 0.52 (talk max 0.42 + 0.10)",
      win.thresholds.get(k4) == 0.52, win.thresholds)
check("ruler has talk1 and talk3 as markers 1 and 3",
      win.threshold_scale.numbers == {k4: 1, k2: 3}, win.threshold_scale.numbers)

# ==========================================================================
print("\n[11] Save / load round trip (profiles format)")
win.save_settings()
saved = json.loads(main.CONFIG_PATH.read_text(encoding="utf-8"))
check("settings: profiles list with one profile",
      isinstance(saved.get("profiles"), list) and len(saved["profiles"]) == 1)
check("settings: active profile saved", saved.get("active_profile") == "p1")
prof = saved["profiles"][0]["data"]
check("settings: flat per-profile keys moved into profile",
      not any(k in saved for k in ("image_list", "thresholds", "gain", "shake",
                                   "blink_file", "topmost", "background")),
      list(saved.keys()))
check("settings: statuses saved",
      [i["status"] for i in prof["image_list"]] == ["blink", "talk3", "idle", "talk1"])
check("settings: legacy blink_file key is gone",
      "blink_file" not in saved and "blink_file" not in prof)
check("settings: topmost is gone", "topmost" not in saved and "topmost" not in prof)
check("settings: thresholds only for talk images",
      prof["thresholds"] == {k2: 0.42, k4: 0.52}, prof["thresholds"])
check("settings: silence/blink not in thresholds",
      k1 not in prof["thresholds"] and k3 not in prof["thresholds"])
check("settings: status_conflict_warn saved as false",
      saved["status_conflict_warn"] is False)

win2 = new_window()
check("reload: statuses restored",
      [i["status"] for i in win2.image_list] == ["blink", "talk3", "idle", "talk1"],
      [i["status"] for i in win2.image_list])
check("reload: talk thresholds restored",
      win2.thresholds == {k2: 0.42, k4: 0.52}, win2.thresholds)
check("reload: blink image pixmap loaded", k1 in win2.view.images)
check("reload: conflict flag restored", win2.status_conflict_warn is False)
check("reload: ruler has talk1 and talk3 only",
      win2.threshold_scale.numbers == {k4: 1, k2: 3})
win2.audio.stop()
win2.audio.level = 0.0
win2.update_avatar()
check("reload: silence shown without microphone", win2.view.state == k3)
force_blink(win2)
check("reload: blink overlay works", win2.view.blink_active and win2.view.blink_key == k1)

# ==========================================================================
print("\n[11b] Character profiles: add / switch / rename / delete")
win2.bg_combo.setCurrentIndex(win2.bg_combo.findData("black"))
win2.blink_duration.setValue(200)
win2.blink_min.setValue(2)
win2.blink_during_voice.setChecked(False)
win2.gain_slider.setValue(150)
app.processEvents()

win2.add_profile()
check("second profile added and active",
      len(win2.profiles) == 2 and win2.active_profile_id == "p2", win2.profiles)
check("second profile named Character 2",
      win2.profiles[1]["name"] == "Character 2", win2.profiles[1]["name"])
check("profile combo shows 2, selected p2",
      win2.profile_combo.count() == 2 and win2.profile_combo.currentData() == "p2"
      and win2.profile_combo.currentText() == "Character 2")
check("new profile is empty",
      win2.image_list == [] and win2.thresholds == {} and win2.view.images == {}
      and win2.threshold_scale.order == [])
check("new profile has default settings",
      win2.bg_combo.currentData() == "transparent"
      and win2.blink_duration.value() == 160 and win2.blink_min.value() == 3
      and win2.blink_during_voice.isChecked() and win2.gain_slider.value() == 100,
      (win2.bg_combo.currentData(), win2.blink_duration.value(),
       win2.blink_min.value(), win2.blink_during_voice.isChecked(),
       win2.gain_slider.value()))

k5 = add_filled_image(win2, PNGS[4])
check("p2 image stored in images/p2",
      Path(win2.image_paths[k5]).parent.name == "p2", win2.image_paths[k5])
pick(win2, k5, "idle")
win2.audio.stop()
win2.audio.level = 0.0
win2.update_avatar()
check("p2 silence image is shown", win2.view.state == k5)

_InputDialog.answer = ("Hero", True)
win2.rename_profile()
check("profile renamed",
      win2.profiles[1]["name"] == "Hero"
      and win2.profile_combo.currentText() == "Hero"
      and win2.profile_combo.currentData() == "p2")

# switch to profile 1 via the combo (microphone must not be restarted)
starts_before = audio_calls["start"]
stream_obj = object()
win2.audio.stream = stream_obj
switch_profile(win2, "p1")
check("switched to p1", win2.active_profile_id == "p1"
      and win2.profile_combo.currentData() == "p1")
check("p1 statuses restored",
      [i["status"] for i in win2.image_list] == ["blink", "talk3", "idle", "talk1"],
      [i["status"] for i in win2.image_list])
check("p1 thresholds restored", win2.thresholds == {k2: 0.42, k4: 0.52})
check("p1 settings restored (background, blink, gain)",
      win2.bg_combo.currentData() == "black"
      and win2.blink_duration.value() == 200 and win2.blink_min.value() == 2
      and not win2.blink_during_voice.isChecked()
      and win2.gain_slider.value() == 150)
check("p1 images restored", set(win2.view.images) == {k1, k2, k3, k4})
check("p1 files live in images/p1",
      all(Path(p).parent.name == "p1" for p in win2.image_paths.values()))
check("ruler restored for p1", win2.threshold_scale.numbers == {k4: 1, k2: 3})

_InputDialog.answer = ("Hero", True)
win2.rename_profile()  # duplicate name must be rejected
check("duplicate profile name rejected",
      win2.profiles[0]["name"] == "Character 1", win2.profiles[0]["name"])

switch_profile(win2, "p2")
check("switched back to Hero", win2.active_profile_id == "p2"
      and len(win2.image_list) == 1 and win2.image_list[0]["key"] == k5
      and win2.image_list[0]["status"] == "idle",
      [i["status"] for i in win2.image_list])
check("p2 settings did not inherit p1 values",
      win2.bg_combo.currentData() == "transparent"
      and win2.blink_duration.value() == 160
      and win2.gain_slider.value() == 100)
check("p2 images contain only its own image", set(win2.view.images) == {k5})
win2.audio.level = 0.0
win2.update_avatar()
check("p2 silence image shown after switch", win2.view.state == k5)
check("microphone was not restarted by profile switches",
      audio_calls["start"] == starts_before and win2.audio.stream is stream_obj)

# two profiles survive save + reload
win2.save_settings()
win2r = new_window()
check("reload: both profiles restored",
      [p["name"] for p in win2r.profiles] == ["Character 1", "Hero"]
      and win2r.active_profile_id == "p2", win2r.profiles)
check("reload: active profile (Hero) images restored",
      len(win2r.image_list) == 1 and win2r.image_list[0]["status"] == "idle")
switch_profile(win2r, "p1")
check("reload: p1 images + settings restored after switch",
      [i["status"] for i in win2r.image_list] == ["blink", "talk3", "idle", "talk1"]
      and win2r.thresholds == {k2: 0.42, k4: 0.52}
      and win2r.bg_combo.currentData() == "black"
      and win2r.gain_slider.value() == 150)
switch_profile(win2, "p2")  # win2 is back on Hero (settings file: p1 active now)
win2.delete_profile()
check("profile deleted, neighbour becomes active",
      [p["name"] for p in win2.profiles] == ["Character 1"]
      and win2.active_profile_id == "p1", win2.profiles)
check("deleted profile folder removed", not (img_dir / "p2").exists())
check("p1 intact after deleting the other profile",
      [i["status"] for i in win2.image_list] == ["blink", "talk3", "idle", "talk1"]
      and set(win2.view.images) == {k1, k2, k3, k4}
      and win2.bg_combo.currentData() == "black")
win2.delete_profile()  # last profile: warning stub, nothing deleted
check("last profile cannot be deleted",
      len(win2.profiles) == 1 and win2.active_profile_id == "p1"
      and len(win2.image_list) == 4)

win2.save_settings()
win2b = new_window()
check("reload: single profile keeps name, images and settings",
      len(win2b.profiles) == 1 and win2b.profiles[0]["name"] == "Character 1"
      and [i["status"] for i in win2b.image_list] == ["blink", "talk3", "idle", "talk1"]
      and win2b.bg_combo.currentData() == "black"
      and win2b.blink_duration.value() == 200
      and win2b.gain_slider.value() == 150)

# ==========================================================================
print("\n[12] Migration: v0.6 flat format (files in images/, no statuses, blink_file)")
for src, dst in zip(PNGS, ["a.png", "b.png", "c.png", "blink_old.png"]):
    shutil.copyfile(src, img_dir / dst)
v06 = {
    "language": "en",
    "image_list": [
        {"key": "img1", "name": "Base", "file": "a.png"},
        {"key": "img2", "name": "Mid", "file": "b.png"},
        {"key": "img3", "name": "Loud", "file": "c.png"},
    ],
    "blink_file": "blink_old.png",
    "thresholds": {"img1": 0.0, "img2": 0.2, "img3": 0.55},
    "shake": {"blink": {"amplitude": 3, "speed": 25},
              "img1": {"amplitude": 1, "speed": 5}},
    "gain": 100, "blink_min": 3, "blink_max": 7, "blink_duration": 160,
    "blink_during_voice": True, "background": "transparent",
    "topmost": True, "panel_open": False,
}
main.CONFIG_PATH.write_text(json.dumps(v06), encoding="utf-8")
win4 = new_window()
check("v0.6: migrated into one profile named Character 1",
      len(win4.profiles) == 1 and win4.profiles[0]["id"] == "p1"
      and win4.profiles[0]["name"] == "Character 1"
      and win4.active_profile_id == "p1", win4.profiles)
check("v0.6: files moved into images/p1",
      all((img_dir / "p1" / n).is_file()
          for n in ("a.png", "b.png", "c.png", "blink_old.png"))
      and not any((img_dir / n).exists()
                  for n in ("a.png", "b.png", "c.png", "blink_old.png")))
st4 = statuses(win4)
check("v0.6: first image idle, then talk1, talk2",
      st4.get("img1") == "idle" and st4.get("img2") == "talk1"
      and st4.get("img3") == "talk2", st4)
blink_items = [i for i in win4.image_list if i["status"] == "blink"]
check("v0.6: blink_file became a blink-status image",
      len(blink_items) == 1 and blink_items[0]["file"] == "blink_old.png",
      blink_items)
check("v0.6: blink image keeps the legacy 'blink' key (shake applies)",
      len(blink_items) == 1 and blink_items[0]["key"] == "blink"
      and win4._shake_values.get("blink") == (3, 25))
check("v0.6: talk thresholds kept",
      win4.thresholds == {"img2": 0.2, "img3": 0.55}, win4.thresholds)
check("v0.6: idle threshold dropped", "img1" not in win4.thresholds)
check("v0.6: ruler has only talk markers (1 and 2)",
      win4.threshold_scale.numbers == {"img2": 1, "img3": 2},
      win4.threshold_scale.numbers)
after_norm = json.loads(main.CONFIG_PATH.read_text(encoding="utf-8"))
prof4 = after_norm["profiles"][0]["data"]
check("v0.6: normalized settings use profiles, legacy keys gone",
      "profiles" in after_norm and "image_list" not in after_norm
      and "blink_file" not in after_norm and "blink_file" not in prof4
      and "topmost" not in after_norm and "topmost" not in prof4)
check("v0.6: normalized statuses",
      [i.get("status") for i in prof4["image_list"]]
      == ["idle", "talk1", "talk2", "blink"])
check("v0.6: normalized thresholds are talk-only",
      prof4["thresholds"] == {"img2": 0.2, "img3": 0.55})
check("v0.6: old topmost=true is not applied",
      not bool(win4.windowFlags() & Qt.WindowType.WindowStaysOnTopHint))
win4.audio.stop()
win4.audio.level = 0.0
win4.update_avatar()
check("v0.6: silence shown without microphone", win4.view.state == "img1")
force_blink(win4)
check("v0.6: migrated blink image is the overlay",
      win4.view.blink_active and win4.view.blink_key == "blink")
check("v0.6: paint with migrated blink works", not win4.view.grab().isNull())

# ==========================================================================
print("\n[13] Migration: legacy format (images dict with idle/talk1/talk2/shout/blink)")
for src, dst in zip(PNGS, ["i.png", "t1.png", "t2.png", "s.png", "b.png"]):
    shutil.copyfile(src, img_dir / dst)
legacy = {
    "images": {"idle": "i.png", "talk1": "t1.png", "talk2": "t2.png",
               "shout": "s.png", "blink": "b.png"},
    "thresholds": {"talk1": 0.08, "talk2": 0.25, "shout": 0.6},
}
main.CONFIG_PATH.write_text(json.dumps(legacy), encoding="utf-8")
win5 = new_window()
st5 = statuses(win5)
check("legacy: idle/talk1/talk2/shout -> idle/talk1/talk2/talk3",
      st5 == {"idle": "idle", "talk1": "talk1", "talk2": "talk2",
              "shout": "talk3", "blink": "blink"}, st5)
check("legacy: thresholds preserved",
      win5.thresholds == {"talk1": 0.08, "talk2": 0.25, "shout": 0.6},
      win5.thresholds)
check("legacy: ruler markers 1, 2, 3",
      win5.threshold_scale.numbers == {"talk1": 1, "talk2": 2, "shout": 3})
check("legacy: blink status image loaded", "blink" in win5.view.images)
check("legacy: files moved into images/p1",
      all((img_dir / "p1" / n).is_file() for n in ("i.png", "t1.png", "t2.png", "s.png", "b.png")))

# ==========================================================================
print("\n[14] Language switch EN <-> RU does not restart the microphone")
starts_before = audio_calls["start"]
stream_before = win4.audio.stream


def status_text(win_, key, data):
    combo = win_.status_combos[key]
    return combo.itemText(combo.findData(data))


win4.lang_combo.setCurrentIndex(win4.lang_combo.findData("ru"))
app.processEvents()
check("ru: silence label", status_text(win4, "img2", "idle") == "Тишина")
check("ru: talk label", status_text(win4, "img2", "talk1") == "Разговор 1")
check("ru: blink label", status_text(win4, "img2", "blink") == "Моргание")
check("ru: not assigned label", status_text(win4, "img2", "") == "Не назначено")
check("ru: statuses unchanged after switch", statuses(win4)["img2"] == "talk1")
check("ru: threshold label translated",
      win4.threshold_values_label.text().startswith("Пороги:"),
      win4.threshold_values_label.text())
group_titles = [w.title() for w in win4.findChildren(main.QGroupBox)]
check("ru: image group retranslated", "ИЗОБРАЖЕНИЯ" in group_titles)
check("ru: profile group retranslated", "ПРОФИЛЬ ПЕРСОНАЖА" in group_titles, group_titles)
win4.lang_combo.setCurrentIndex(win4.lang_combo.findData("en"))
app.processEvents()
check("en: silence label back", status_text(win4, "img2", "idle") == "Silence")
check("en: talk label back", status_text(win4, "img2", "talk1") == "Talk 1")
check("en: blink label back", status_text(win4, "img2", "blink") == "Blink")
check("en: not assigned label back", status_text(win4, "img2", "") == "Not assigned")
check("en: profile group back",
      "CHARACTER PROFILE" in [w.title() for w in win4.findChildren(main.QGroupBox)])
check("no microphone restart on language switch",
      audio_calls["start"] == starts_before and win4.audio.stream is stream_before)

# ==========================================================================
print("\n[15] Dialog / message texts in EN and RU")
box = win4._build_status_conflict_dialog("talk2", "My Image")
check("en dialog text",
      box.text() == 'Status "Talk 2" is already assigned to image "My Image". Reassign?',
      box.text())
check("en dialog checkbox", box._mt_checkbox.text() == "Don't ask again")
check("en dialog title", box.windowTitle() == "Status already in use")
check("en dialog buttons Yes/No", box._mt_yes.text() == "Yes" and box._mt_no.text() == "No")
box.deleteLater()

main.set_language("ru")
box = win4._build_status_conflict_dialog("talk2", "Картинка 2")
check("ru dialog text",
      box.text() == "Статус «Разговор 2» уже занят картинкой «Картинка 2». Переназначить?",
      box.text())
check("ru dialog checkbox", box._mt_checkbox.text() == "Больше не показывать")
check("ru dialog buttons Да/Нет",
      box._mt_yes.text() == "Да" and box._mt_no.text() == "Нет")
box.deleteLater()
check("ru profile delete question",
      main.tr("msg.profile_delete_ask", name="Герой")
      == "Удалить профиль «Герой» со всеми его картинками и настройками?")
main.set_language("en")
check("en profile last message",
      main.tr("msg.profile_last") == "The last profile cannot be deleted.")
check("en profile name taken message",
      main.tr("msg.profile_name_taken", name="Hero")
      == 'A profile named "Hero" already exists.')

# ==========================================================================
print("\n[16] No horizontal scrollbar (10pt / 13pt ~150%, EN / RU, long names)")
win5.save_settings()  # 5 image rows profile is the one restored
LONG_NAME = "Очень длинное название профиля персонажа для проверки переноса"
for font_pt, scale_pct in ((10, 100), (13, 100), (13, 150)):
    app.setFont(ui_font(font_pt))
    win_sb = new_window()
    check(f"stress window has >= 5 image rows ({font_pt}pt, {scale_pct}%)",
          len(win_sb.image_list) >= 5, len(win_sb.image_list))
    win_sb.profiles[0]["name"] = LONG_NAME
    win_sb._rebuild_profile_combo()
    win_sb.panel_open = True
    win_sb._window_active = True
    win_sb._sync_overlay()
    wait_panel(win_sb)
    check(f"stress panel is fully open ({font_pt}pt, {scale_pct}%)",
          win_sb.panel.width() == main.PANEL_WIDTH and win_sb.panel.isVisible(),
          win_sb.panel.width())
    for lang in ("en", "ru"):
        win_sb.lang_combo.setCurrentIndex(win_sb.lang_combo.findData(lang))
        for width, height in ((1160, 740), (900, 620)):
            win_sb.resize(width, height)
            app.processEvents()
            bar = win_sb.panel_scroll.horizontalScrollBar()
            check(f"no h-scroll {font_pt}pt {scale_pct}% {lang} {width}x{height}",
                  bar.maximum() == 0 and not bar.isVisible(),
                  f"max={bar.maximum()}")
    win_sb.hide()
app.setFont(ui_font(10))

# ==========================================================================
print("\n[17] Output window completely removed")
check("no output_btn attribute", not hasattr(win, "output_btn"))
check("no output_view attribute", not hasattr(win, "output_view"))
check("no show_avatar_window method", not hasattr(win, "show_avatar_window"))
check("'ui.bg.output' translation key removed", "ui.bg.output" not in main.TR)
check("no 'ui.bg.output' registration in _i18n",
      all(entry[1] != "ui.bg.output" for entry in win._i18n))
btn_texts = [b.text().lower() for b in win.findChildren(QPushButton)]
check("no output-window button in the panel",
      all("output window" not in t and "окно вывода" not in t for t in btn_texts),
      btn_texts)
main.set_language("ru")
check("no 'ui.bg.output' key in RU either", "ui.bg.output" not in main.TR)
main.set_language("en")
check("main view has no translucent output-window attribute",
      not win.view.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground))
check("background group keeps its note and buttons",
      any("Chroma key" in l.text() for l in win.findChildren(QLabel))
      and any(b.text() == "Image…" for b in win.findChildren(QPushButton)))

# ==========================================================================
print("\n[18] Empty image slots: '+' adds a slot, Replace chooses the PNG")
write_config()
win_e = new_window()
open_queue.clear()
check("empty-slot window starts with no images", win_e.image_list == [])
win_e.add_image()
app.processEvents()
k_e1 = win_e.image_list[0]["key"]
check("'+' does not call QFileDialog (queue untouched)", open_queue == [])
check("slot: default key/name/file/status",
      win_e.image_list[0] == {"key": "img1", "name": "Image 1", "file": "",
                              "status": ""}, win_e.image_list[0])
row_texts = [l.text() for l in win_e.image_rows_host.findChildren(QLabel)]
check("slot row shows 'No file selected'", "No file selected" in row_texts, row_texts)
check("slot combo shows 'Not assigned'",
      win_e.status_combos[k_e1].currentData() == ""
      and win_e.status_combos[k_e1].currentText() == "Not assigned")
check("slot has no pixmap", k_e1 not in win_e.view.images)
check("slot is not on the threshold ruler", win_e.threshold_scale.order == [])
win_e.audio.stream = object()
win_e.audio.level = 0.9
win_e.update_avatar()
check("slot: avatar draws nothing (state None)", win_e.view.state is None)
check("slot: paint does not crash", not win_e.view.grab().isNull())
win_e.audio.stream = None
win_e.audio.level = 0.0
win_e.save_settings()
saved = json.loads(main.CONFIG_PATH.read_text(encoding="utf-8"))
check("slot saved with file ''",
      saved["profiles"][0]["data"]["image_list"]
      == [{"key": "img1", "name": "Image 1", "file": "", "status": ""}],
      saved["profiles"][0]["data"]["image_list"])
win_e2 = new_window()
check("slot restored from settings as an empty slot",
      len(win_e2.image_list) == 1 and win_e2.image_list[0]["key"] == "img1"
      and win_e2.image_list[0]["name"] == "Image 1"
      and win_e2.image_list[0]["file"] == "" and win_e2.image_list[0]["status"] == ""
      and "img1" not in win_e2.view.images, win_e2.image_list)
win_e2.add_image()
app.processEvents()
k_e2 = win_e2.image_list[-1]["key"]
check("second empty slot gets the next key/name",
      k_e2 == "img2" and win_e2.image_list[-1]["name"] == "Image 2",
      (k_e2, win_e2.image_list))
win_e2.rename_image(k_e2, "Empty Two")
app.processEvents()
check("empty slot can be renamed",
      next(i for i in win_e2.image_list if i["key"] == k_e2)["name"] == "Empty Two")
pick(win_e2, k_e2, "talk1")
check("talk status on empty slot: assigned, threshold, ruler marker",
      statuses(win_e2)[k_e2] == "talk1" and win_e2.thresholds.get(k_e2) == 0.10
      and win_e2.threshold_scale.numbers == {k_e2: 1},
      (statuses(win_e2), win_e2.thresholds, win_e2.threshold_scale.numbers))
win_e2.audio.stream = object()
win_e2.audio.level = 0.9
win_e2.hold_until = 0
win_e2.update_avatar()
check("empty talk slot is never chosen as the active image", win_e2.view.state is None,
      win_e2.view.state)
check("paint with empty talk slot does not crash", not win_e2.view.grab().isNull())
k_e3 = add_slot(win_e2)
fill_slot(win_e2, k_e3, PNGS[0])
check("Replace on an empty slot copies the PNG into the profile folder",
      k_e3 in win_e2.view.images and Path(win_e2.image_paths[k_e3]).is_file()
      and Path(win_e2.image_paths[k_e3]).parent.name == "p1", win_e2.image_paths)
item_e3 = next(i for i in win_e2.image_list if i["key"] == k_e3)
check("Replace updates item file and the row label",
      item_e3["file"] == Path(win_e2.image_paths[k_e3]).name
      and item_e3["file"] != ""
      and item_e3["file"] in [l.text() for l in win_e2.image_rows_host.findChildren(QLabel)]
      and "No file selected" in [l.text() for l in win_e2.image_rows_host.findChildren(QLabel)],
      item_e3)
pick(win_e2, k_e3, "idle")
win_e2.audio.level = 0.9
win_e2.update_avatar()
check("empty talk slot falls back to the silence image", win_e2.view.state == k_e3,
      win_e2.view.state)
fill_slot(win_e2, k_e2, PNGS[1])
win_e2.audio.level = 0.9
win_e2.hold_until = 0
win_e2.update_avatar()
check("empty talk slot shows once a PNG is chosen via Replace",
      win_e2.view.state == k_e2, win_e2.view.state)
win_e2.audio.level = 0.05
win_e2.hold_until = 0
win_e2.update_avatar()
check("below threshold -> silence image again", win_e2.view.state == k_e3)
win_e2.audio.stream = None
win_e2.audio.level = 0.0
keys = [i["key"] for i in win_e2.image_list]
check("slot keys stay unique", len(keys) == len(set(keys)) == 3, keys)
k_new = add_slot(win_e2)
check("new slot after empty/filled slots does not collide with existing keys",
      k_new not in keys, (k_new, keys))
fill_slot(win_e2, k_new, PNGS[2])
new_path = Path(win_e2.image_paths[k_new])
other_names = {Path(win_e2.image_paths[k]).name for k in (k_e2, k_e3)}
check("new slot file does not overwrite existing files",
      new_path.is_file() and new_path.name not in other_names
      and new_path.name != "image1.png"
      and all(Path(p).is_file() for p in win_e2.image_paths.values()),
      win_e2.image_paths)
expected_slots = [(i["key"], i["file"], i["status"]) for i in win_e2.image_list]
win_e2.save_settings()
win_e2r = new_window()
check("reload keeps empty slot + filled slots with names/statuses/files",
      [(i["key"], i["file"], i["status"]) for i in win_e2r.image_list] == expected_slots,
      [(i["key"], i["file"], i["status"]) for i in win_e2r.image_list])
check("reload: empty slot has no pixmap, filled ones are loaded",
      "img1" not in win_e2r.view.images
      and set(win_e2r.view.images) == {i["key"] for i in win_e2r.image_list if i["file"]},
      (set(win_e2r.view.images), expected_slots))
check("reload: talk threshold and ruler marker restored",
      win_e2r.thresholds == {k_e2: 0.10}
      and win_e2r.threshold_scale.numbers == {k_e2: 1},
      (win_e2r.thresholds, win_e2r.threshold_scale.numbers))
win_e2r.add_profile()
check("new profile is empty", win_e2r.image_list == [] and win_e2r.view.images == {})
switch_profile(win_e2r, "p1")
check("switching profiles keeps the empty slot",
      win_e2r.image_list[0]["key"] == "img1" and win_e2r.image_list[0]["file"] == ""
      and win_e2r.image_list[0]["status"] == "" and "img1" not in win_e2r.view.images,
      win_e2r.image_list[0])
check("switching profiles keeps the filled slots",
      set(win_e2r.view.images) == {k_e2, k_e3, k_new}, set(win_e2r.view.images))
n_before = len(win_e2r.image_list)
win_e2r.delete_image("img1")
app.processEvents()
check("empty slot can be deleted",
      len(win_e2r.image_list) == n_before - 1
      and all(i["key"] != "img1" for i in win_e2r.image_list)
      and "img1" not in win_e2r.status_combos)
check("delete keeps talk threshold and ruler",
      win_e2r.thresholds == {k_e2: 0.10} and win_e2r.threshold_scale.numbers == {k_e2: 1})
k_empty_talk = add_slot(win_e2r)
pick(win_e2r, k_empty_talk, "talk2")
win_e2r.save_settings()
win_e2t = new_window()
win_e2t.audio.stream = object()
win_e2t.audio.level = 0.95
win_e2t.hold_until = 0
win_e2t.update_avatar()
check("reload: loud level picks the filled talk slot, not the empty talk2 slot",
      win_e2t.view.state == k_e2 and k_empty_talk in win_e2t.threshold_scale.values
      and k_empty_talk not in win_e2t.view.images,
      (win_e2t.view.state, win_e2t.threshold_scale.values))
win_e2t.audio.level = 0.05
win_e2t.hold_until = 0
win_e2t.update_avatar()
check("reload: empty talk slot stays on the ruler but falls back to silence",
      win_e2t.view.state == k_e3, win_e2t.view.state)
win_e2t.audio.stream = None
win_e2t.audio.level = 0.0

# ==========================================================================
print("\n[19] Mouse wheel over the panel scrolls it smoothly, never changes values")
win_w = win_e2t
win_w.resize(980, 600)
win_w.panel_open = True
win_w._window_active = True
win_w._sync_overlay()
wait_panel(win_w)
bar = win_w.panel_scroll.verticalScrollBar()
check("wheel test window has something to scroll", bar.maximum() > 0, bar.maximum())
bar.setValue(0)
app.processEvents()
wheel_targets = [
    ("closed device combo", win_w.device_combo, lambda: win_w.device_combo.currentIndex()),
    ("bg combo", win_w.bg_combo, lambda: win_w.bg_combo.currentIndex()),
    ("profile combo", win_w.profile_combo, lambda: win_w.profile_combo.currentIndex()),
    ("lang combo", win_w.lang_combo, lambda: win_w.lang_combo.currentIndex()),
    ("status combo", win_w.status_combos[k_e3], lambda: win_w.status_combos[k_e3].currentIndex()),
    ("blink spinbox", win_w.blink_min, lambda: win_w.blink_min.value()),
    ("blink duration spinbox", win_w.blink_duration, lambda: win_w.blink_duration.value()),
    ("shake spinbox", win_w.shake_widgets[k_e3][0], lambda: win_w.shake_widgets[k_e3][0].value()),
    ("shake speed spinbox", win_w.shake_widgets[k_e3][1], lambda: win_w.shake_widgets[k_e3][1].value()),
    ("gain slider", win_w.gain_slider, lambda: win_w.gain_slider.value()),
]
first_step = min(bar.maximum(), main.WHEEL_SCROLL_STEP)
for label, widget, getter in wheel_targets:
    bar.setValue(0)
    app.processEvents()
    widget.setFocus()
    before = getter()
    send_wheel(widget, -120)
    check(f"wheel over {label}: value unchanged", getter() == before, (before, getter()))
    check(f"wheel over {label}: scroll is animated, not instant", bar.value() == 0, bar.value())
    wait_scroll()
    check(f"wheel over {label}: panel scrolled smoothly to target",
          bar.value() == first_step, bar.value())

bar.setValue(0)
app.processEvents()
sample_label = next(l for l in win_w.panel.findChildren(QLabel) if l.text())
send_wheel(sample_label, -120)
wait_scroll()
check("wheel over a QLabel scrolls the panel", bar.value() == first_step, bar.value())
bar.setValue(0)
app.processEvents()
sample_group = win_w.panel.findChildren(main.QGroupBox)[0]
send_wheel(sample_group, -120)
wait_scroll()
check("wheel over a QGroupBox scrolls the panel", bar.value() == first_step, bar.value())
bar.setValue(0)
app.processEvents()
send_wheel(win_w.panel_scroll.viewport(), -120)
wait_scroll()
check("wheel over empty panel space scrolls the panel", bar.value() == first_step, bar.value())
bar.setValue(0)
app.processEvents()
send_wheel(win_w.panel, +120)
check("wheel up at the top keeps the panel at 0", bar.value() == 0 and
      win_w._scroll_anim.state() != QAbstractAnimation.State.Running)

bar.setValue(0)
app.processEvents()
send_wheel(win_w.blink_min, -120)
send_wheel(win_w.blink_min, -120)
wait_scroll()
check("two quick notches accumulate to two steps",
      bar.value() == min(bar.maximum(), 2 * main.WHEEL_SCROLL_STEP), bar.value())

bar.setValue(bar.maximum())
app.processEvents()
send_wheel(win_w.blink_min, -120)
wait_scroll()
check("wheel down clamps at the bottom", bar.value() == bar.maximum(), bar.value())
send_wheel(win_w.blink_min, +120)
wait_scroll()
check("wheel up scrolls back by one step",
      bar.value() == max(0, bar.maximum() - main.WHEEL_SCROLL_STEP), bar.value())

bar.setValue(0)
app.processEvents()
send_wheel(win_w.blink_min, -120)
bar.setValue(bar.maximum())
app.processEvents()
check("direct scrollBar.setValue() is immediate and stops the animation",
      bar.value() == bar.maximum()
      and win_w._scroll_anim.state() != QAbstractAnimation.State.Running, bar.value())
wait_scroll()
check("direct setValue() is not overridden later", bar.value() == bar.maximum(), bar.value())
check("wheel over panel did not change blink_min", win_w.blink_min.value() == 3,
      win_w.blink_min.value())

dummy_popup = main.QWidget(win_w, Qt.WindowType.Popup)
dummy_popup.resize(120, 120)
check("separate popup windows are not intercepted by the panel wheel filter",
      win_w._wheel_over_panel(dummy_popup) is False)
dummy_popup.deleteLater()

write_config()
win_ns = new_window()
win_ns.resize(1100, 1700)
win_ns.panel_open = True
win_ns._window_active = True
win_ns._sync_overlay()
wait_panel(win_ns)
bar_ns = win_ns.panel_scroll.verticalScrollBar()
if bar_ns.maximum() == 0:
    send_wheel(win_ns.blink_min, -120)
    wait_scroll()
    check("no scroll animation when there is nothing to scroll",
          bar_ns.value() == 0
          and win_ns._scroll_anim.state() != QAbstractAnimation.State.Running
          and win_ns.blink_min.value() == 3)
else:
    print("  note: tall window still scrolls; no-scroll check skipped")

# ==========================================================================
print("\n[20] Spin boxes: custom arrow buttons, steps, suffixes, localization")
spin = win_w.blink_min
check("spin boxes are _ArrowSpinBox with native buttons hidden",
      isinstance(spin, main._ArrowSpinBox)
      and spin.buttonSymbols() == QAbstractSpinBox.ButtonSymbols.NoButtons
      and isinstance(win_w.blink_max, main._ArrowSpinBox)
      and isinstance(win_w.blink_duration, main._ArrowSpinBox)
      and all(isinstance(w, main._ArrowSpinBox) for pair in win_w.shake_widgets.values() for w in pair))
check("arrow buttons exist and are visible",
      isinstance(spin.up_button, QPushButton) and isinstance(spin.down_button, QPushButton)
      and spin.up_button.isVisible() and spin.down_button.isVisible())
geo_ok = (spin.up_button.x() > spin.width() // 2
          and spin.up_button.x() + spin.up_button.width() <= spin.width()
          and spin.up_button.y() < spin.down_button.y()
          and spin.down_button.y() + spin.down_button.height() <= spin.height()
          and spin.up_button.geometry().intersected(spin.down_button.geometry()).isEmpty()
          and spin.up_button.width() >= 18 and spin.up_button.height() >= 12
          and spin.down_button.height() >= 12)
check("arrow buttons sit on the right, stacked, readable size", geo_ok,
      (spin.up_button.geometry(), spin.down_button.geometry(), spin.size()))
suffix_cases = (
    ("blink min", win_w.blink_min, " s"),
    ("blink max", win_w.blink_max, " s"),
    ("blink duration", win_w.blink_duration, " ms"),
    ("shake amplitude", win_w.shake_widgets[k_e3][0], " px"),
    ("shake speed", win_w.shake_widgets[k_e3][1], " %"),
)
for name, sp, unit in suffix_cases:
    check(f"{name}: suffix '{unit.strip()}' kept", sp.suffix() == unit, sp.suffix())
spin.setValue(5)
app.processEvents()
spin.up_button.click()
app.processEvents()
check("up button increases the value by one step", spin.value() == 6, spin.value())
spin.down_button.click()
app.processEvents()
spin.down_button.click()
app.processEvents()
check("down button decreases the value by one step", spin.value() == 4, spin.value())
check("arrow buttons auto-repeat (hold to repeat)",
      spin.up_button.autoRepeat() and spin.down_button.autoRepeat())
spin.setValue(spin.maximum())
spin.up_button.click()
check("up button respects the maximum", spin.value() == spin.maximum(), spin.value())
spin.setValue(spin.minimum())
spin.down_button.click()
check("down button respects the minimum", spin.value() == spin.minimum(), spin.value())
spin.setValue(3)
amp_spin = win_w.shake_widgets[k_e3][0]
amp_spin.setValue(0)
amp_spin.up_button.click()
check("shake spin step works too", amp_spin.value() == spin.singleStep(), amp_spin.value())
win_w.lang_combo.setCurrentIndex(win_w.lang_combo.findData("ru"))
app.processEvents()
check("ru: spin suffixes localized",
      win_w.blink_min.suffix() == " с" and win_w.blink_duration.suffix() == " мс"
      and win_w.shake_widgets[k_e3][0].suffix() == " пикс."
      and win_w.shake_widgets[k_e3][1].suffix() == " %",
      (win_w.blink_min.suffix(), win_w.blink_duration.suffix(),
       win_w.shake_widgets[k_e3][0].suffix(), win_w.shake_widgets[k_e3][1].suffix()))
check("ru: arrow buttons survive language switch",
      win_w.blink_min.up_button.isVisible() and win_w.blink_min.down_button.isVisible())
win_w.lang_combo.setCurrentIndex(win_w.lang_combo.findData("en"))
app.processEvents()

# ==========================================================================
print("\n[21] Settings panel slide animation")
write_config()
win_a = new_window()
win_a._window_active = True
win_a._sync_overlay()
check("panel starts hidden with '›' arrow",
      not win_a.panel.isVisible() and win_a.arrow.text() == "›" and win_a.arrow.isVisible())
win_a.toggle_panel()
check("open: panel visible immediately, arrow '‹', slide running",
      win_a.panel.isVisible() and win_a.arrow.text() == "‹"
      and win_a._panel_anim.state() == QAbstractAnimation.State.Running
      and win_a.panel.width() < main.PANEL_WIDTH, win_a.panel.width())
wait_panel(win_a)
check("open: after animation panel is visible with PANEL_WIDTH",
      win_a.panel.isVisible() and win_a.panel.width() == main.PANEL_WIDTH
      and win_a._panel_width == main.PANEL_WIDTH
      and win_a._panel_anim.state() != QAbstractAnimation.State.Running,
      (win_a.panel.isVisible(), win_a.panel.width(), win_a._panel_width))
win_a.toggle_panel()
check("close: panel still visible while sliding out, arrow '›'",
      win_a.panel.isVisible() and win_a.arrow.text() == "›"
      and win_a._panel_anim.state() == QAbstractAnimation.State.Running,
      win_a.panel.width())
wait_panel(win_a)
check("close: after animation panel hidden and width 0",
      not win_a.panel.isVisible() and win_a._panel_width == 0,
      (win_a.panel.isVisible(), win_a._panel_width, win_a.panel.width()))
win_a.toggle_panel()
pump(60)
win_a.toggle_panel()
pump(40)
win_a.toggle_panel()
wait_panel(win_a)
check("rapid toggles (open-close-open) end fully open",
      win_a.panel_open and win_a.panel.isVisible()
      and win_a.panel.width() == main.PANEL_WIDTH and win_a.arrow.text() == "‹",
      (win_a.panel_open, win_a.panel.isVisible(), win_a.panel.width()))
win_a.toggle_panel()
pump(50)
win_a.toggle_panel()
pump(40)
win_a.toggle_panel()
wait_panel(win_a)
check("rapid toggles (close-open-close) end hidden",
      (not win_a.panel_open) and (not win_a.panel.isVisible())
      and win_a._panel_width == 0)
win_a.toggle_panel()
wait_panel(win_a)
win_a._window_active = False
win_a._sync_overlay()
app.processEvents()
check("inactive window + open panel: panel stays visible, animation not restarted",
      win_a.panel.isVisible() and win_a.panel.width() == main.PANEL_WIDTH
      and win_a._panel_anim.state() != QAbstractAnimation.State.Running)
win_a._refresh_activation()
app.processEvents()
check("activation poll does not hide or shrink the open panel",
      win_a.panel.isVisible() and win_a.panel.width() == main.PANEL_WIDTH)
win_a.toggle_panel()
pump(40)
win_a._window_active = False
win_a._sync_overlay()
wait_panel(win_a)
check("deactivation mid-close does not break the slide",
      (not win_a.panel.isVisible()) and win_a._panel_width == 0)
win_a._window_active = True
win_a._sync_overlay()
win_a.toggle_panel()
pump(40)
win_a.resize(1000, 680)
wait_panel(win_a)
check("resize during animation keeps the panel at PANEL_WIDTH",
      win_a.panel.isVisible() and win_a.panel.width() == main.PANEL_WIDTH,
      win_a.panel.width())
win_a.toggle_panel()
wait_panel(win_a)
win_a._window_active = True
win_a._sync_overlay()
check("closed panel + active window: only the arrow remains",
      (not win_a.panel.isVisible()) and win_a.arrow.isVisible()
      and win_a.arrow.text() == "›")

# ==========================================================================
print("\n[22] Rounded combo buttons, painted icons, smoother wheel scrolling")
write_config()
win_c = new_window()
win_c.panel_open = True
win_c._window_active = True
win_c._sync_overlay()
wait_panel(win_c)
win_c.add_image()
app.processEvents()
combos = [win_c.lang_combo, win_c.profile_combo, win_c.device_combo,
          win_c.bg_combo, win_c.status_combos[win_c.image_list[0]["key"]]]
check("all combos use the custom rounded drop-down button",
      all(isinstance(c, main._Combo) for c in combos), [type(c).__name__ for c in combos])
check("combo drop-down buttons paint without errors",
      all(not c.grab().isNull() for c in combos))
combo_geo_ok = True
for c in combos:
    rect = c._drop_button_rect()
    combo_geo_ok = combo_geo_ok and rect.width() >= 18 and rect.height() >= 16 \
        and rect.right() <= c.width() and rect.top() >= 0 and rect.bottom() <= c.height()
check("combo drop button is a rounded rect inside the combo", combo_geo_ok)
check("combo QSS hides the native arrow and reserves room for the button",
      'QComboBox::down-arrow { image: none;' in win_c.styleSheet()
      and "QComboBox::drop-down { border: 0; background: transparent;" in win_c.styleSheet())
check("spin step buttons are painted chevrons (no font glyph dependency)",
      all(b.text() == "" and isinstance(b, main._ChevronButton)
          for pair in win_c.shake_widgets.values() for s in pair
          for b in (s.up_button, s.down_button))
      and isinstance(win_c.blink_min.up_button, main._ChevronButton))
check("profile rename/delete buttons are painted icons",
      isinstance(win_c.profile_rename_btn, main._GlyphButton)
      and isinstance(win_c.profile_delete_btn, main._GlyphButton)
      and win_c.profile_rename_btn.text() == "" and win_c.profile_delete_btn.text() == "")
check("image row delete button is a painted cross",
      len(win_c.image_rows_host.findChildren(main._GlyphButton)) == 1)
check("painted buttons grab without errors",
      not win_c.profile_rename_btn.grab().isNull()
      and not win_c.profile_delete_btn.grab().isNull()
      and not win_c.blink_min.up_button.grab().isNull())
check("background color button is rounded with hover style",
      "border-radius:10px" in win_c.bg_color_btn.styleSheet()
      and "hover" in win_c.bg_color_btn.styleSheet())
check("wheel scroll animation is slower (>= 300 ms)",
      main.WHEEL_SCROLL_DURATION >= 300, main.WHEEL_SCROLL_DURATION)

# ==========================================================================
print("\n[23] Ctrl + wheel zooms the character (never cropped); app icon is set")
write_config()
win_z = new_window()
win_z.resize(1160, 740)
win_z.panel_open = True
win_z._window_active = True
win_z._sync_overlay()
wait_panel(win_z)
k_z = add_filled_image(win_z, PNGS[0])
pick(win_z, k_z, "idle")
win_z.audio.stream = None
win_z.audio.level = 0.0
win_z.update_avatar()
check("fresh view scale is 1.0 (fits completely)", win_z.view.scale == 1.0, win_z.view.scale)
check("zoom limits keep the max at fit-to-view (no cropping)",
      main.ZOOM_MAX <= 1.0 and main.ZOOM_MIN < main.ZOOM_MAX, (main.ZOOM_MIN, main.ZOOM_MAX))
send_wheel(win_z.view, -120, Qt.KeyboardModifier.ControlModifier)
check("ctrl+wheel down over the canvas zooms out",
      abs(win_z.view.scale - round(1.0 - main.ZOOM_STEP, 4)) < 1e-6, win_z.view.scale)
s_out = win_z.view.scale
send_wheel(win_z.view, +120, Qt.KeyboardModifier.ControlModifier)
check("ctrl+wheel up over the canvas zooms back in", win_z.view.scale > s_out, win_z.view.scale)
send_wheel(win_z.view, +120 * 50, Qt.KeyboardModifier.ControlModifier)
check("zoom in never exceeds ZOOM_MAX (fit-to-view)", win_z.view.scale == main.ZOOM_MAX, win_z.view.scale)
check("character at max zoom fits inside the view (not cropped)",
      int(win_z.view.width() * win_z.view.scale) <= win_z.view.width()
      and int(win_z.view.height() * win_z.view.scale) <= win_z.view.height())
send_wheel(win_z.view, -120 * 100, Qt.KeyboardModifier.ControlModifier)
check("zoom out clamps at ZOOM_MIN", win_z.view.scale == main.ZOOM_MIN, win_z.view.scale)
check("paint at ZOOM_MIN does not crash", not win_z.view.grab().isNull())
send_wheel(win_z.view, +120 * 100, Qt.KeyboardModifier.ControlModifier)
before = win_z.view.scale
send_wheel(win_z.view, -120)
check("plain wheel over the canvas does not zoom", win_z.view.scale == before)
bar_z = win_z.panel_scroll.verticalScrollBar()
bar_z.setValue(0)
app.processEvents()
before = win_z.view.scale
send_wheel(win_z.blink_min, -120, Qt.KeyboardModifier.ControlModifier)
wait_scroll()
check("ctrl+wheel over the panel zooms the character",
      before > win_z.view.scale >= main.ZOOM_MIN, (before, win_z.view.scale))
check("ctrl+wheel over the panel does not scroll or change values",
      bar_z.value() == 0 and win_z.blink_min.value() == 3,
      (bar_z.value(), win_z.blink_min.value()))
if bar_z.maximum() > 0:
    send_wheel(win_z.blink_min, -120)
    wait_scroll()
    check("plain wheel over the panel still scrolls smoothly",
          bar_z.value() == min(bar_z.maximum(), main.WHEEL_SCROLL_STEP)
          and win_z.view.scale < before, bar_z.value())
win_z.view.scale = 1.0
win_z.view.update()
check("paint at full scale does not crash", not win_z.view.grab().isNull())
check("icon file is available at runtime",
      main.app_icon_path() is not None and main.app_icon_path().is_file(),
      main.app_icon_path())
check("window icon is set", not win_z.windowIcon().isNull())
check("application icon is set", not app.windowIcon().isNull())
check("icon renders a non-empty pixmap", not win_z.windowIcon().pixmap(32, 32).isNull())
check("windows taskbar app id is defined", bool(main.WINDOWS_APP_ID))

# ==========================================================================
print("\n[24] Resource optimizations: no redundant updates, behavior preserved")
write_config()
win_opt = new_window()
win_opt.audio.stop()
win_opt.audio.level = 0.0
k_idle = add_filled_image(win_opt, PNGS[0])
pick(win_opt, k_idle, "idle")
k_talk = add_filled_image(win_opt, PNGS[1])
pick(win_opt, k_talk, "talk1")
win_opt.last_blink = time.monotonic()
win_opt.blink_next = 1000.0
win_opt.blink_until = 0
win_opt.audio.stream = None
win_opt.audio.level = 0.0
win_opt.update_avatar()
check("optimization fixture: idle image is shown", win_opt.view.state == k_idle, win_opt.view.state)
app.processEvents()
app.processEvents()

opt = {"view_update": 0, "paint": 0, "index": 0, "readout": 0, "meter": 0}
orig_av_update = main.AvatarView.update
orig_av_paint = main.AvatarView.paintEvent
orig_lbl_set = main.QLabel.setText
orig_bar_set = main.QProgressBar.setValue
orig_scale_update = main.ThresholdScale.update


def _opt_av_update(self, *a, **k):
    if self is win_opt.view:
        opt["view_update"] += 1
    return orig_av_update(self, *a, **k)


def _opt_av_paint(self, ev):
    if self is win_opt.view:
        opt["paint"] += 1
    return orig_av_paint(self, ev)


def _opt_lbl_set(self, text):
    if self is win_opt.level_index:
        opt["index"] += 1
    elif self is win_opt.level_readout:
        opt["readout"] += 1
    return orig_lbl_set(self, text)


def _opt_bar_set(self, value):
    if self is win_opt.meter:
        opt["meter"] += 1
    return orig_bar_set(self, value)


def _opt_scale_update(self, *a, **k):
    if self is win_opt.threshold_scale:
        opt["scale_update"] = opt.get("scale_update", 0) + 1
    return orig_scale_update(self, *a, **k)


main.AvatarView.update = _opt_av_update
main.AvatarView.paintEvent = _opt_av_paint
main.QLabel.setText = _opt_lbl_set
main.QProgressBar.setValue = _opt_bar_set
main.ThresholdScale.update = _opt_scale_update
try:
    win_opt.audio.stream = None
    win_opt.audio.level = 0.0
    win_opt.update_avatar()
    win_opt.update_avatar()
    check("unchanged level: repeated update_avatar does not call view.update/setText/setValue",
          opt["view_update"] == 0 and opt["index"] == 0 and opt["readout"] == 0
          and opt["meter"] == 0, dict(opt))
    app.processEvents()
    app.processEvents()
    opt["paint"] = 0
    pump(150)
    check("static idle image without animation: no periodic repaints",
          opt["paint"] == 0, dict(opt))
    # Hidden threshold ruler: level field updates, no repaint scheduled.
    win_opt.threshold_scale.set_level(0.42)
    check("hidden threshold scale stores level without update()",
          abs(win_opt.threshold_scale.level - 0.42) < 1e-9
          and opt.get("scale_update", 0) == 0, (win_opt.threshold_scale.level, opt))
    # Level change must update everything synchronously.
    win_opt.audio.stream = object()
    win_opt.audio.level = 0.50
    win_opt.update_avatar()
    check("level change: state, meter, index and readout update immediately",
          win_opt.view.state == k_talk and win_opt.meter.value() == 50
          and "0.50" in win_opt.level_index.text()
          and "dBFS" in win_opt.level_readout.text()
          and opt["meter"] == 1 and opt["index"] == 1 and opt["readout"] == 1,
          (win_opt.view.state, win_opt.meter.value(), dict(opt)))
    before = dict(opt)
    win_opt.update_avatar()
    win_opt.update_avatar()
    check("same level again: no repeated label/meter/redraw calls",
          opt["index"] == before["index"] and opt["readout"] == before["readout"]
          and opt["meter"] == before["meter"] and opt["view_update"] == before["view_update"],
          (before, dict(opt)))
    win_opt.audio.level = 0.25
    win_opt.update_avatar()
    check("second level change updates meter and texts again",
          win_opt.meter.value() == 25 and "0.25" in win_opt.level_index.text()
          and opt["meter"] == 2 and opt["index"] == 2 and opt["readout"] == 2,
          (win_opt.meter.value(), dict(opt)))
    amp_o, speed_o = win_opt.shake_widgets[k_talk]
    amp_o.setValue(5)
    speed_o.setValue(20)
    win_opt.update_avatar()
    v_before = opt["view_update"]
    win_opt.update_avatar()
    check("shake with amplitude > 0 keeps repainting each tick",
          opt["view_update"] > v_before, (v_before, dict(opt)))
    amp_o.setValue(0)
    win_opt.update_avatar()
    app.processEvents()
    v_static = opt["view_update"]
    win_opt.update_avatar()
    check("shake amplitude 0 stops periodic redraw again",
          opt["view_update"] == v_static, (v_static, dict(opt)))
finally:
    main.AvatarView.update = orig_av_update
    main.AvatarView.paintEvent = orig_av_paint
    main.QLabel.setText = orig_lbl_set
    main.QProgressBar.setValue = orig_bar_set
    main.ThresholdScale.update = orig_scale_update
win_opt._save_timer.stop()

# ==========================================================================
print("\n[25] Debounced settings writes and explicit flush")
for _w in wins:
    _w._save_timer.stop()
write_config()
win_d = new_window()


def _saved_cfg():
    return json.loads(main.CONFIG_PATH.read_text(encoding="utf-8"))


check("initial saved gain is 100", _saved_cfg()["profiles"][0]["data"]["gain"] == 100)
win_d.gain_slider.setValue(140)
check("slider change is debounced (not written immediately)",
      _saved_cfg()["profiles"][0]["data"]["gain"] == 100 and win_d._save_timer.isActive())
pump(main.SAVE_DEBOUNCE_MS + 150)
check("debounced save writes after timeout",
      _saved_cfg()["profiles"][0]["data"]["gain"] == 140 and not win_d._save_timer.isActive(),
      _saved_cfg()["profiles"][0]["data"]["gain"])
win_d.gain_slider.setValue(160)
win_d.save_settings()
check("explicit save_settings writes immediately and cancels timer",
      _saved_cfg()["profiles"][0]["data"]["gain"] == 160 and not win_d._save_timer.isActive())
win_d.gain_slider.setValue(170)
win_d.add_profile()
app.processEvents()
saved_d = _saved_cfg()
check("profile change flushes pending save",
      saved_d["active_profile"] == "p2"
      and saved_d["profiles"][0]["data"]["gain"] == 170
      and not win_d._save_timer.isActive(),
      (saved_d.get("active_profile"), saved_d["profiles"][0]["data"]["gain"]))
pump(main.SAVE_DEBOUNCE_MS + 150)
saved_d = _saved_cfg()
check("cancelled debounce does not fire after profile switch",
      saved_d["active_profile"] == "p2"
      and saved_d["profiles"][0]["data"]["gain"] == 170)
k_d = add_filled_image(win_d, PNGS[0])
pick(win_d, k_d, "talk1")
check("talk assignment saves threshold 0.10",
      _saved_cfg()["profiles"][1]["data"]["thresholds"].get(k_d) == 0.10)
drag_threshold(win_d, k_d, 0.33)
check("threshold drag is debounced",
      _saved_cfg()["profiles"][1]["data"]["thresholds"].get(k_d) == 0.10
      and win_d._save_timer.isActive())
pump(main.SAVE_DEBOUNCE_MS + 150)
check("debounced threshold value is written",
      _saved_cfg()["profiles"][1]["data"]["thresholds"].get(k_d) == 0.33,
      _saved_cfg()["profiles"][1]["data"]["thresholds"])
win_d.gain_slider.setValue(210)
win_d.close()
app.processEvents()
check("closing the window flushes pending save",
      _saved_cfg()["profiles"][1]["data"]["gain"] == 210
      and not win_d._save_timer.isActive(),
      _saved_cfg()["profiles"][1]["data"]["gain"])
win_d.timer.stop()
win_d._activation_timer.stop()

# ==========================================================================
print("\n[26] Data storage in %APPDATA%\\MellowTuber Studio, env override, portable migration")
PROJECT_DATA_DIR = Path(main.__file__).resolve().parent / main.DATA_DIR_NAME
PROJECT_PORTABLE_DIR = Path(main.__file__).resolve().parent / main.PORTABLE_DATA_DIR_NAME
check("no data folder created next to main.py during tests",
      not PROJECT_DATA_DIR.exists() and not PROJECT_PORTABLE_DIR.exists(),
      (PROJECT_DATA_DIR, PROJECT_PORTABLE_DIR))
check("MELLOWTUBER_DATA_DIR set before import selected the test data folder",
      main.APP_DIR == TMP / "data" and main.IMAGES_DIR == TMP / "data" / "images"
      and main.CONFIG_PATH == TMP / "data" / "settings.json", main.APP_DIR)
check("data dir name is the per-user 'MellowTuber Studio' folder",
      main.DATA_DIR_NAME == "MellowTuber Studio"
      and main.PORTABLE_DATA_DIR_NAME == "MellowTuberStudioData")

_had_frozen = hasattr(sys, "frozen")
_orig_frozen = getattr(sys, "frozen", None)
_had_meipass = hasattr(sys, "_MEIPASS")
_orig_meipass = getattr(sys, "_MEIPASS", None)
_orig_exe = sys.executable
_orig_appdata = os.environ.get("APPDATA")
_orig_env_data = os.environ.get("MELLOWTUBER_DATA_DIR")
_orig_storage_globals = (main.APP_DIR, main.IMAGES_DIR, main.CONFIG_PATH, main.STORAGE_NOTICE)
_wins_before_storage = len(wins)
for _w in wins:
    _w._save_timer.stop()
try:
    # --- Default path: %APPDATA%\MellowTuber Studio (APPDATA override) ---
    fake_roaming = TMP / "roaming_default"
    os.environ["APPDATA"] = str(fake_roaming)
    check("default data folder is %APPDATA%\\MellowTuber Studio",
          main.default_data_dir() == fake_roaming / "MellowTuber Studio"
          and main.legacy_data_dir() == Path(main.__file__).resolve().parent
              / "MellowTuberStudioData",
          (main.default_data_dir(), main.legacy_data_dir()))
    fake_app = TMP / "fake_app"
    fake_app.mkdir(parents=True, exist_ok=True)
    fake_exe = fake_app / "MellowTuberStudio.exe"
    fake_exe.write_bytes(b"")
    sys.frozen = True
    sys.executable = str(fake_exe)
    sys._MEIPASS = str(fake_app / "_internal")
    check("frozen default data folder stays in %APPDATA%, not next to the exe or _MEIPASS",
          main.default_data_dir() == fake_roaming / "MellowTuber Studio"
          and "fake_app" not in str(main.default_data_dir()),
          main.default_data_dir())
    check("frozen portable legacy folder sits next to the exe, not in _MEIPASS",
          main.legacy_data_dir() == fake_app.resolve() / "MellowTuberStudioData"
          and "_internal" not in str(main.legacy_data_dir()),
          main.legacy_data_dir())
    if _had_frozen:
        sys.frozen = _orig_frozen
    else:
        del sys.frozen
    if _had_meipass:
        sys._MEIPASS = _orig_meipass
    else:
        del sys._MEIPASS
    sys.executable = _orig_exe

    # --- Env override wins and does not migrate / touch %APPDATA% ---
    app_dir, notice = main.configure_storage(
        legacy_dir=TMP / "no_legacy", override=str(TMP / "data"))
    check("MELLOWTUBER_DATA_DIR override selects the test folder as-is",
          app_dir == TMP / "data" and main.APP_DIR == TMP / "data"
          and main.CONFIG_PATH == TMP / "data" / "settings.json"
          and main.IMAGES_DIR == TMP / "data" / "images" and notice is None,
          (app_dir, notice))

    # --- Default APPDATA folder: created at startup, save/load/profiles/bg ---
    ap_new = TMP / "roaming_new"
    os.environ["APPDATA"] = str(ap_new)
    expected_new = ap_new / "MellowTuber Studio"
    app_dir, notice = main.configure_storage(legacy_dir=TMP / "no_legacy", override="")
    check("configure_storage selects %APPDATA%\\MellowTuber Studio and creates it",
          app_dir == expected_new and main.APP_DIR == expected_new
          and main.CONFIG_PATH == expected_new / "settings.json"
          and main.IMAGES_DIR == expected_new / "images" and notice is None
          and expected_new.is_dir(),
          (app_dir, notice))
    w_p = new_window()
    check("%APPDATA% folder + settings.json + images/p1 are created at first launch",
          expected_new.is_dir() and (expected_new / "settings.json").is_file()
          and (expected_new / "images" / "p1").is_dir())
    w_p.add_profile()
    k_p = add_filled_image(w_p, PNGS[0])
    pick(w_p, k_p, "idle")
    open_queue.append(PNGS[1])
    w_p.choose_background_image()
    app.processEvents()
    check("background image is stored inside the APPDATA profile folder",
          (expected_new / "images" / "p2" / "background.png").is_file()
          and w_p.view.background_image is not None,
          w_p.background_image_path)
    w_p.save_settings()
    w_p2 = new_window()
    check("save/load, profiles and background work from %APPDATA%",
          len(w_p2.profiles) == 2 and w_p2.active_profile_id == "p2"
          and len(w_p2.image_list) == 1 and w_p2.image_list[0]["key"] == k_p
          and w_p2.image_list[0]["status"] == "idle"
          and Path(w_p2.image_paths[k_p]).is_relative_to(expected_new)
          and w_p2.view.background_image is not None
          and w_p2.bg_combo.currentData() == "image",
          (w_p2.active_profile_id, w_p2.image_list, w_p2.bg_combo.currentData()))

    # --- One-time migration of the old portable folder next to the app ---
    legacy_mig = TMP / "portable_legacy"
    (legacy_mig / "images" / "p1").mkdir(parents=True)
    (legacy_mig / "images" / "p2").mkdir(parents=True)
    shutil.copyfile(PNGS[0], legacy_mig / "images" / "p1" / "a.png")
    shutil.copyfile(PNGS[1], legacy_mig / "images" / "p2" / "b.png")
    old_cfg = {
        "language": "en",
        "active_profile": "p1",
        "profiles": [{
            "id": "p1", "name": "Old",
            "data": {"image_list": [
                {"key": "img1", "name": "A", "file": "a.png", "status": "idle"},
            ]},
        }],
        "status_conflict_warn": True,
        "panel_open": False,
        "onboarding_shown": True,
    }
    (legacy_mig / "settings.json").write_text(json.dumps(old_cfg), encoding="utf-8")
    ap_mig = TMP / "roaming_mig"
    os.environ["APPDATA"] = str(ap_mig)
    mig_target = ap_mig / "MellowTuber Studio"
    app_dir, notice = main.configure_storage(legacy_dir=legacy_mig, override="")
    check("migration copies portable settings.json and images into %APPDATA%",
          app_dir == mig_target and notice is None
          and json.loads((mig_target / "settings.json").read_text(encoding="utf-8"))
              ["profiles"][0]["name"] == "Old"
          and (mig_target / "images" / "p1" / "a.png").is_file()
          and (mig_target / "images" / "p2" / "b.png").is_file(),
          (app_dir, notice))
    check("old portable folder is kept untouched after migration",
          (legacy_mig / "settings.json").is_file()
          and (legacy_mig / "images" / "p1" / "a.png").is_file()
          and (legacy_mig / "images" / "p2" / "b.png").is_file())
    w_m = new_window()
    check("migrated profile and image load from %APPDATA% at startup",
          len(w_m.profiles) == 1 and w_m.profiles[0]["name"] == "Old"
          and len(w_m.image_list) == 1 and w_m.image_list[0]["status"] == "idle"
          and Path(w_m.image_paths["img1"]).parent == mig_target / "images" / "p1",
          (w_m.profiles, w_m.image_paths))
    # Second start: the flag/settings exist, so a changed portable folder is
    # NOT copied again (migration happens only once).
    changed_cfg = dict(old_cfg)
    changed_cfg["profiles"] = [{"id": "p1", "name": "Changed",
                                "data": {"image_list": []}}]
    (legacy_mig / "settings.json").write_text(json.dumps(changed_cfg), encoding="utf-8")
    app_dir, notice = main.configure_storage(legacy_dir=legacy_mig, override="")
    check("migration runs only once and never overwrites %APPDATA% data",
          app_dir == mig_target
          and json.loads((mig_target / "settings.json").read_text(encoding="utf-8"))
              ["profiles"][0]["name"] == "Old")

    # --- Existing %APPDATA% data is never overwritten by migration ---
    ap_existing = TMP / "roaming_existing"
    target_existing = ap_existing / "MellowTuber Studio"
    target_existing.mkdir(parents=True)
    new_cfg = {
        "language": "en", "active_profile": "p1",
        "profiles": [{"id": "p1", "name": "New", "data": {"image_list": []}}],
        "status_conflict_warn": True, "panel_open": False,
        "onboarding_shown": True,
    }
    (target_existing / "settings.json").write_text(json.dumps(new_cfg), encoding="utf-8")
    os.environ["APPDATA"] = str(ap_existing)
    app_dir, notice = main.configure_storage(legacy_dir=legacy_mig, override="")
    check("migration does not overwrite existing %APPDATA% settings or images",
          app_dir == target_existing
          and json.loads((target_existing / "settings.json").read_text(encoding="utf-8"))
              ["profiles"][0]["name"] == "New"
          and not (target_existing / "images" / "p2" / "b.png").exists())

    # --- No old portable folder -> clean start in %APPDATA% ---
    ap_clean = TMP / "roaming_clean"
    os.environ["APPDATA"] = str(ap_clean)
    target_clean = ap_clean / "MellowTuber Studio"
    app_dir, notice = main.configure_storage(legacy_dir=TMP / "no_such_legacy", override="")
    check("no old portable settings -> clean start without migration",
          app_dir == target_clean and notice is None
          and not (target_clean / "settings.json").exists())
    w_clean = new_window()
    check("clean start creates default profile in %APPDATA%",
          len(w_clean.profiles) == 1 and w_clean.profiles[0]["id"] == "p1"
          and (target_clean / "settings.json").is_file()
          and (target_clean / "images" / "p1").is_dir())

    # --- Migration without an images folder does not crash ---
    legacy_noimg = TMP / "portable_noimg"
    legacy_noimg.mkdir()
    (legacy_noimg / "settings.json").write_text(json.dumps(old_cfg), encoding="utf-8")
    ap_noimg = TMP / "roaming_noimg"
    os.environ["APPDATA"] = str(ap_noimg)
    target_noimg = ap_noimg / "MellowTuber Studio"
    app_dir, notice = main.configure_storage(legacy_dir=legacy_noimg, override="")
    check("migration without an images folder copies settings and does not crash",
          app_dir == target_noimg and notice is None
          and (target_noimg / "settings.json").is_file())

    # --- Write errors in %APPDATA% are reported, never fatal and never fall
    # back to writing into the project/install folder ---
    blocked_ap = TMP / "roaming_blocked"
    blocked_ap.write_text("not a directory", encoding="utf-8")
    os.environ["APPDATA"] = str(blocked_ap)
    app_dir, notice = main.configure_storage(legacy_dir=TMP / "no_legacy", override="")
    check("unwritable %APPDATA% is still the selected storage, no portable fallback",
          app_dir == blocked_ap / "MellowTuber Studio"
          and main.APP_DIR == app_dir and notice is None,
          (app_dir, notice))
    w_bad = new_window()
    w_bad.save_settings()
    check("save failure is reported in the status line and does not crash",
          "Could not save settings" in w_bad.audio_status.text(),
          w_bad.audio_status.text())
    check("no portable data folder was created next to main.py as a fallback",
          not PROJECT_DATA_DIR.exists() and not PROJECT_PORTABLE_DIR.exists())
finally:
    for _w in wins[_wins_before_storage:]:
        try:
            _w._save_timer.stop()
            _w.timer.stop()
            _w._activation_timer.stop()
        except Exception:
            pass
    if _orig_env_data is None:
        os.environ.pop("MELLOWTUBER_DATA_DIR", None)
    else:
        os.environ["MELLOWTUBER_DATA_DIR"] = _orig_env_data
    if _orig_appdata is None:
        os.environ.pop("APPDATA", None)
    else:
        os.environ["APPDATA"] = _orig_appdata
    main.APP_DIR, main.IMAGES_DIR, main.CONFIG_PATH, main.STORAGE_NOTICE = _orig_storage_globals

check("still no data folder next to main.py after storage tests",
      not PROJECT_DATA_DIR.exists() and not PROJECT_PORTABLE_DIR.exists(),
      (PROJECT_DATA_DIR, PROJECT_PORTABLE_DIR))

# ==========================================================================
print("\n[27] Non-PNG character images and deduplicated microphone list")
write_config()
win_im = new_window()
k_im = add_slot(win_im)
JPG_SRC = TMP / "character.jpg"
img_j = QImage(64, 64, QImage.Format.Format_ARGB32)
img_j.fill(QColor("#22aa66"))
assert img_j.save(str(JPG_SRC), "JPG")
open_queue.append(str(JPG_SRC))
win_im.replace_image(k_im)
app.processEvents()
check("Replace accepts a JPG image and stores it with its extension",
      k_im in win_im.view.images and Path(win_im.image_paths[k_im]).is_file()
      and Path(win_im.image_paths[k_im]).suffix == ".jpg"
      and win_im.image_list[0]["file"] == Path(win_im.image_paths[k_im]).name,
      win_im.image_paths)
check("image chooser offers common image formats, not only PNG",
      all(ext in _FileDialog.last_filter for ext in
          ("*.png", "*.jpg", "*.jpeg", "*.bmp", "*.webp"))
      and "PNG images" not in _FileDialog.last_filter
      and _FileDialog.last_caption == main.tr("file.png"),
      (_FileDialog.last_filter, _FileDialog.last_caption))
old_jpg = Path(win_im.image_paths[k_im])
BMP_SRC = TMP / "character.bmp"
img_b = QImage(64, 64, QImage.Format.Format_ARGB32)
img_b.fill(QColor("#3366cc"))
assert img_b.save(str(BMP_SRC), "BMP")
open_queue.append(str(BMP_SRC))
win_im.replace_image(k_im)
app.processEvents()
new_bmp = Path(win_im.image_paths[k_im])
check("replacing with another format updates the file and removes the old copy",
      new_bmp.suffix == ".bmp" and new_bmp.is_file() and not old_jpg.exists()
      and win_im.image_list[0]["file"] == new_bmp.name, win_im.image_paths)
pick(win_im, k_im, "idle")
win_im.audio.stop()
win_im.audio.level = 0.0
win_im.update_avatar()
check("non-PNG image is drawn as the active avatar", win_im.view.state == k_im)
open_queue.append(str(BMP_SRC))
win_im.choose_background_image()
app.processEvents()
check("background chooser uses the same image formats",
      "*.jpg" in _FileDialog.last_filter and "*.webp" in _FileDialog.last_filter
      and win_im.view.background_image is not None
      and win_im.view.background_mode == "image")

devices = [
    {"name": "Mic A", "max_input_channels": 1, "hostapi": 0},
    {"name": "Mic A", "max_input_channels": 2, "hostapi": 1},
    {"name": "Mic B", "max_input_channels": 2, "hostapi": 0},
    {"name": "Speakers", "max_input_channels": 0, "hostapi": 0},
    {"name": "Mic B", "max_input_channels": 2, "hostapi": 1},
    {"name": "USB Mic", "max_input_channels": 1, "hostapi": 1},
]
hostapis = [{"name": "MME"}, {"name": "Windows DirectSound"}]
selected = main._select_input_devices(devices, hostapis)
check("duplicate devices across host APIs collapse to one (preferred) API",
      [(e["name"], e["index"]) for e in selected]
      == [("Mic A", 1), ("Mic B", 4), ("USB Mic", 5)]
      and all(e["hostapi_name"] == "Windows DirectSound" for e in selected),
      selected)
dup_same = [
    {"name": "Mic", "max_input_channels": 1, "hostapi": 0},
    {"name": "mic", "max_input_channels": 2, "hostapi": 0},
    {"name": "Other", "max_input_channels": 1, "hostapi": 0},
]
sel_same = main._select_input_devices(dup_same, [{"name": "MME"}])
check("repeated names inside one host API are listed once",
      [e["name"] for e in sel_same] == ["Mic", "Other"], sel_same)
only_api = main._select_input_devices(
    [{"name": "Mic", "max_input_channels": 1, "hostapi": 1},
     {"name": "Out", "max_input_channels": 0, "hostapi": 0}],
    [{"name": "Windows DirectSound"}, {"name": "MME"}])
check("falls back to the host API that actually has inputs",
      len(only_api) == 1 and only_api[0]["name"] == "Mic", only_api)
check("no input devices -> empty list",
      main._select_input_devices(
          [{"name": "Out", "max_input_channels": 0, "hostapi": 0}],
          [{"name": "MME"}]) == [])

_orig_sd = main.sd


class _FakeSD:
    @staticmethod
    def query_devices():
        return devices

    @staticmethod
    def query_hostapis():
        return hostapis


main.sd = _FakeSD
try:
    win_im.refresh_devices()
    app.processEvents()
    combo_names = [win_im.device_combo.itemText(i)
                   for i in range(win_im.device_combo.count())]
    combo_data = [win_im.device_combo.itemData(i)
                  for i in range(win_im.device_combo.count())]
    check("device combo shows each input once with the preferred API index",
          combo_names == ["Mic A", "Mic B", "USB Mic"]
          and combo_data == [1, 4, 5]
          and win_im._device_channels == [2, 2, 1],
          (combo_names, combo_data, win_im._device_channels))
finally:
    main.sd = _orig_sd
    win_im._save_timer.stop()
    win_im.timer.stop()
    win_im._activation_timer.stop()

# ==========================================================================
print("\n[28] First-launch welcome overlay (onboarding)")
_orig_storage_globals = (main.APP_DIR, main.IMAGES_DIR, main.CONFIG_PATH, main.STORAGE_NOTICE)
_orig_env_data = os.environ.get("MELLOWTUBER_DATA_DIR")
_orig_appdata = os.environ.get("APPDATA")
_wins_before_onb = len(wins)
for _w in wins:
    _w._save_timer.stop()
try:
    ap_onb = TMP / "roaming_onboarding"
    os.environ["APPDATA"] = str(ap_onb)
    onb_dir = ap_onb / "MellowTuber Studio"
    main.configure_storage(legacy_dir=TMP / "no_legacy", override="")
    w_o1 = new_window()
    cfg_onb = json.loads((onb_dir / "settings.json").read_text(encoding="utf-8"))
    check("first launch (no settings.json) shows the onboarding overlay",
          w_o1.onboarding is not None and w_o1.onboarding.isVisible()
          and w_o1.onboarding_shown is True
          and w_o1.onboarding.parent() is w_o1.view
          and w_o1.onboarding.geometry().width() <= w_o1.view.width()
          and w_o1.onboarding.geometry().height() <= w_o1.view.height(),
          (w_o1.onboarding.isVisible(), w_o1.onboarding.geometry()))
    check("onboarding flag is saved to settings.json as onboarding_shown: true",
          cfg_onb.get("onboarding_shown") is True, cfg_onb.get("onboarding_shown"))
    # Larger card, centered both horizontally and vertically.
    _card = w_o1.onboarding
    _view = w_o1.view
    _exp_w = max(main.ONBOARDING_MIN_WIDTH,
                 min(main.ONBOARDING_WIDTH, _view.width() - 48))
    check("onboarding card is larger (ONBOARDING_WIDTH) and centered in the window",
          main.ONBOARDING_WIDTH >= 700
          and _card.width() == _exp_w
          and abs(_card.x() - (_view.width() - _card.width()) // 2) <= 2
          and abs(_card.y() - (_view.height() - _card.height()) // 2) <= 2,
          (_card.geometry(), _view.size(), _exp_w))
    check("onboarding uses larger fonts (title >= 22px, body >= 14px)",
          "font-size: 24px" in _card.styleSheet()
          and "font-size: 15px" in _card.styleSheet()
          and w_o1.onboarding_title_label.font().pixelSize() >= 22
          and all(lbl.font().pixelSize() >= 14
                  for lbl in w_o1.onboarding_text_labels),
          (w_o1.onboarding_title_label.font().pixelSize(),
           [lbl.font().pixelSize() for lbl in w_o1.onboarding_text_labels]))
    check("onboarding card has its own EN/RU language switcher",
          w_o1.onboarding_lang_combo is not None
          and _card.isAncestorOf(w_o1.onboarding_lang_combo)
          and w_o1.onboarding_lang_combo.count() == 2
          and w_o1.onboarding_lang_combo.itemData(0) == "en"
          and w_o1.onboarding_lang_combo.itemData(1) == "ru"
          and w_o1.onboarding_lang_combo.currentData() == "en",
          (w_o1.onboarding_lang_combo.currentData(),
           w_o1.onboarding_lang_combo.count()))
    # Narrow window: the card shrinks to fit and stays centered; restoring
    # the window restores the large centered card.
    w_o1.resize(700, 620)
    app.processEvents()
    pump(60)
    _vw = w_o1.view
    _ew = max(main.ONBOARDING_MIN_WIDTH, min(main.ONBOARDING_WIDTH, _vw.width() - 48))
    check("narrow window: onboarding shrinks to fit and stays centered",
          _card.width() == _ew and _card.width() <= _vw.width() - 48
          and abs(_card.x() - (_vw.width() - _card.width()) // 2) <= 2
          and abs(_card.y() - max(8, (_vw.height() - _card.height()) // 2)) <= 2,
          (_card.geometry(), _vw.size(), _ew))
    w_o1.resize(1160, 740)
    app.processEvents()
    pump(60)
    _vw = w_o1.view
    _ew = max(main.ONBOARDING_MIN_WIDTH, min(main.ONBOARDING_WIDTH, _vw.width() - 48))
    check("restored window: onboarding is large and centered again",
          _card.width() == _ew
          and abs(_card.x() - (_vw.width() - _card.width()) // 2) <= 2
          and abs(_card.y() - (_vw.height() - _card.height()) // 2) <= 2,
          (_card.geometry(), _vw.size(), _ew))
    onb_texts = [lbl.text() for lbl in w_o1.onboarding.findChildren(QLabel)]
    check("onboarding text (EN) covers arrow, Ctrl+wheel, statuses, animation, profiles, storage",
          any("Welcome" in t for t in onb_texts)
          and any("arrow" in t for t in onb_texts)
          and any("Ctrl" in t and "wheel" in t for t in onb_texts)
          and any("Silence" in t and "Talk" in t and "threshold" in t for t in onb_texts)
          and any("blink" in t.lower() and "shake" in t.lower() for t in onb_texts)
          and any("profile" in t.lower() for t in onb_texts)
          and any("%APPDATA%\\MellowTuber Studio" in t for t in onb_texts),
          onb_texts)
    check("onboarding controls are localized EN (Got it / Close tooltip)",
          w_o1.onboarding_ok_btn.text() == "Got it"
          and w_o1.onboarding_close_btn.toolTip() == "Close",
          (w_o1.onboarding_ok_btn.text(), w_o1.onboarding_close_btn.toolTip()))
    # Switch language with the switcher INSIDE the card: all texts retranslate
    # and the settings panel's language combo follows.
    w_o1.onboarding_lang_combo.setCurrentIndex(
        w_o1.onboarding_lang_combo.findData("ru"))
    app.processEvents()
    onb_texts_ru = [lbl.text() for lbl in w_o1.onboarding.findChildren(QLabel)]
    check("onboarding retranslates to RU via TR/tr without rebuilding",
          any("Добро пожаловать" in t for t in onb_texts_ru)
          and any("стрелк" in t for t in onb_texts_ru)
          and any("Ctrl" in t and "колёсико" in t for t in onb_texts_ru)
          and any("тишину" in t and "разговор" in t for t in onb_texts_ru)
          and any("Профили" in t for t in onb_texts_ru)
          and any("%APPDATA%\\MellowTuber Studio" in t for t in onb_texts_ru)
          and w_o1.onboarding_ok_btn.text() == "Понятно"
          and w_o1.onboarding_close_btn.toolTip() == "Закрыть"
          and w_o1.onboarding.isVisible(),
          onb_texts_ru)
    check("onboarding language switch updates the panel combo and settings.json",
          w_o1.lang_combo.currentData() == "ru" and w_o1.language() == "ru"
          and json.loads((onb_dir / "settings.json").read_text(encoding="utf-8"))
              .get("language") == "ru")
    check("language switch persisted and kept the onboarding flag",
          json.loads((onb_dir / "settings.json").read_text(encoding="utf-8"))
              .get("onboarding_shown") is True)
    # And the panel's combo updates the card's combo back to English.
    w_o1.lang_combo.setCurrentIndex(w_o1.lang_combo.findData("en"))
    app.processEvents()
    check("panel language switch syncs the onboarding combo back to EN",
          w_o1.onboarding_lang_combo.currentData() == "en"
          and w_o1.onboarding_ok_btn.text() == "Got it"
          and any("Welcome" in lbl.text()
                  for lbl in w_o1.onboarding.findChildren(QLabel)))
    w_o1.onboarding_ok_btn.click()
    app.processEvents()
    check("onboarding closes by its button and stays closed",
          not w_o1.onboarding.isVisible()
          and json.loads((onb_dir / "settings.json").read_text(encoding="utf-8"))
              .get("onboarding_shown") is True)
    check("closed onboarding does not hide the avatar view",
          w_o1.view.isVisible() and not w_o1.view.grab().isNull())
    w_o2 = new_window()
    check("second launch does not show the onboarding overlay",
          w_o2.onboarding is not None and not w_o2.onboarding.isVisible()
          and w_o2.onboarding_shown is True)
    # Cross button also dismisses; only when a fresh settings file exists.
    (onb_dir / "settings.json").unlink()
    w_o3 = new_window()
    check("fresh data dir shows onboarding again", w_o3.onboarding.isVisible())
    w_o3.onboarding_close_btn.click()
    app.processEvents()
    check("cross button closes onboarding and persists the flag",
          not w_o3.onboarding.isVisible()
          and json.loads((onb_dir / "settings.json").read_text(encoding="utf-8"))
              .get("onboarding_shown") is True)
    # Existing settings without the key (older version) count as "not shown".
    old_onb = {"language": "en", "active_profile": "p1",
               "profiles": [{"id": "p1", "name": "Character 1", "data": {"image_list": []}}],
               "status_conflict_warn": True, "panel_open": False}
    (onb_dir / "settings.json").write_text(json.dumps(old_onb), encoding="utf-8")
    w_o4 = new_window()
    check("settings from an older version (no onboarding_shown key) show onboarding once",
          w_o4.onboarding.isVisible()
          and json.loads((onb_dir / "settings.json").read_text(encoding="utf-8"))
              .get("onboarding_shown") is True)
    w_o4.onboarding.hide()
    # A settings file already marked as shown never shows it.
    old_onb["onboarding_shown"] = True
    (onb_dir / "settings.json").write_text(json.dumps(old_onb), encoding="utf-8")
    w_o5 = new_window()
    check("onboarding_shown: true in settings suppresses the overlay",
          not w_o5.onboarding.isVisible())
finally:
    for _w in wins[_wins_before_onb:]:
        try:
            _w._save_timer.stop()
            _w.timer.stop()
            _w._activation_timer.stop()
        except Exception:
            pass
    if _orig_env_data is None:
        os.environ.pop("MELLOWTUBER_DATA_DIR", None)
    else:
        os.environ["MELLOWTUBER_DATA_DIR"] = _orig_env_data
    if _orig_appdata is None:
        os.environ.pop("APPDATA", None)
    else:
        os.environ["APPDATA"] = _orig_appdata
    main.APP_DIR, main.IMAGES_DIR, main.CONFIG_PATH, main.STORAGE_NOTICE = _orig_storage_globals

# ==========================================================================
print("\n[29] onedir resource lookup: resources/ next to exe, _MEIPASS fallback, source tree")
_had_frozen = hasattr(sys, "frozen")
_orig_frozen = getattr(sys, "frozen", None)
_had_meipass = hasattr(sys, "_MEIPASS")
_orig_meipass = getattr(sys, "_MEIPASS", None)
_orig_exe = sys.executable
_orig_fonts_loaded = main._FONTS_LOADED
try:
    if _had_frozen:
        del sys.frozen
    if _had_meipass:
        del sys._MEIPASS
    src_root = Path(main.__file__).resolve().parent
    check("source mode: icon.ico found next to main.py",
          main.app_icon_path() == src_root / "icon.ico", main.app_icon_path())
    check("source mode: Quicksand/static font folder is searched",
          src_root / "Quicksand" / "static" in main._font_search_dirs()
          and any((d / "Quicksand-Regular.ttf").is_file()
                  for d in main._font_search_dirs()),
          main._font_search_dirs())

    # Installed onedir layout: exe + _internal/ (libs) + resources/ (fonts, icon)
    inst = TMP / "Installed App" / "MellowTuber Studio"
    internal = inst / "_internal"
    (inst / "resources" / "Quicksand" / "static").mkdir(parents=True)
    internal.mkdir(parents=True)
    (inst / "MellowTuberStudio.exe").write_bytes(b"")
    shutil.copyfile(src_root / "icon.ico", inst / "resources" / "icon.ico")
    for ttf in (src_root / "Quicksand" / "static").glob("*.ttf"):
        shutil.copyfile(ttf, inst / "resources" / "Quicksand" / "static" / ttf.name)
    sys.frozen = True
    sys.executable = str(inst / "MellowTuberStudio.exe")
    sys._MEIPASS = str(internal)
    check("onedir: icon.ico is found in resources/ next to the exe",
          main.app_icon_path() == inst / "resources" / "icon.ico",
          main.app_icon_path())
    font_dirs = main._font_search_dirs()
    check("onedir: fonts are found in resources/Quicksand/static next to the exe",
          inst / "resources" / "Quicksand" / "static" in font_dirs
          and (inst / "resources" / "Quicksand" / "static"
               / "Quicksand-Regular.ttf").is_file(),
          font_dirs[:4])
    check("onedir: _MEIPASS/_internal is among the resource search bases",
          internal in main._resource_base_dirs() and inst in main._resource_base_dirs(),
          main._resource_base_dirs())
    check("onedir: data dir is still %APPDATA%, not the install folder",
          "Installed App" not in str(main.default_data_dir()),
          main.default_data_dir())
    main._FONTS_LOADED = False
    main.load_application_fonts()
    check("onedir: bundled Quicksand loads from the exe-side resources folder",
          "Quicksand" in QFontDatabase.families() and main._FONTS_LOADED)

    # _MEIPASS fallback (PyInstaller data inside _internal without copier)
    (inst / "resources" / "icon.ico").unlink()
    shutil.copyfile(src_root / "icon.ico", internal / "icon.ico")
    for ttf in (internal / "resources" / "Quicksand" / "static").glob("*"):
        ttf.unlink()
    shutil.rmtree(internal / "resources", ignore_errors=True)
    (internal / "resources" / "Quicksand" / "static").mkdir(parents=True)
    for ttf in (src_root / "Quicksand" / "static").glob("*.ttf"):
        shutil.copyfile(ttf, internal / "resources" / "Quicksand" / "static" / ttf.name)
    check("onedir fallback: icon.ico found under _MEIPASS when resources/ is absent",
          main.app_icon_path() == internal / "icon.ico", main.app_icon_path())
    check("onedir fallback: fonts found under _MEIPASS/resources when exe resources/ is absent",
          any(d == internal / "resources" / "Quicksand" / "static"
              and (d / "Quicksand-Regular.ttf").is_file()
              for d in main._font_search_dirs()),
          main._font_search_dirs()[:4])
finally:
    main._FONTS_LOADED = _orig_fonts_loaded
    if _had_frozen:
        sys.frozen = _orig_frozen
    elif hasattr(sys, "frozen"):
        del sys.frozen
    if _had_meipass:
        sys._MEIPASS = _orig_meipass
    elif hasattr(sys, "_MEIPASS"):
        del sys._MEIPASS
    sys.executable = _orig_exe

check("still no data folder in the project after all tests",
      not (Path(main.__file__).resolve().parent / main.DATA_DIR_NAME).exists()
      and not (Path(main.__file__).resolve().parent / main.PORTABLE_DATA_DIR_NAME).exists())

# ==========================================================================
print("\n[30] Bundled starter character 'example' (template -> fresh profile)")
_orig_storage_globals = (main.APP_DIR, main.IMAGES_DIR, main.CONFIG_PATH, main.STORAGE_NOTICE)
_orig_env_data = os.environ.get("MELLOWTUBER_DATA_DIR")
_orig_appdata = os.environ.get("APPDATA")
_wins_before_starter = len(wins)
for _w in wins:
    _w._save_timer.stop()
try:
    main.starter_profile_dirs = _real_starter_profile_dirs
    example_dir = Path(main.__file__).resolve().parent / "example"
    templates = [Path(t).resolve() for t in main.starter_profile_dirs()]
    check("bundled starter template folder 'example' with profile.json is discovered",
          example_dir.resolve() in templates, templates)
    tpl = json.loads((example_dir / "profile.json").read_text(encoding="utf-8"))
    tpl_items = tpl["data"]["image_list"]
    check("template: profile named example, 5 images mapped to statuses by filename",
          tpl["id"] == "example" and tpl["name"] == "example"
          and [(i["file"], i["status"]) for i in tpl_items] == [
              ("silence.png", "idle"), ("talk1.png", "talk1"),
              ("talk2.png", "talk2"), ("talk3.png", "talk3"),
              ("blink.png", "blink")],
          tpl_items)
    tpl_shake = tpl["data"]["shake"]
    check("template: every image has 8 px / 2 % shake, talk3 has 20 px / 80 %",
          len(tpl_shake) == 5
          and all(v == {"amplitude": 8, "speed": 2}
                  for k, v in tpl_shake.items() if k != "img4")
          and tpl_shake.get("img4") == {"amplitude": 20, "speed": 80}
          and tpl["data"]["thresholds"] == {"img2": 0.1, "img3": 0.2, "img4": 0.3},
          tpl_shake)

    ap_st = TMP / "roaming_starter"
    os.environ["APPDATA"] = str(ap_st)
    st_dir = ap_st / "MellowTuber Studio"
    app_dir, notice = main.configure_storage(legacy_dir=TMP / "no_legacy", override="")
    w_s = new_window()
    check("fresh start: example profile is installed first and active",
          len(w_s.profiles) == 1 and w_s.profiles[0]["id"] == "example"
          and w_s.profiles[0]["name"] == "example"
          and w_s.active_profile_id == "example"
          and w_s.profile_combo.currentText() == "example"
          and w_s.onboarding.isVisible(),
          (w_s.profiles, w_s.active_profile_id))
    check("example pictures are copied into %APPDATA%\\...\\images\\example",
          all((st_dir / "images" / "example" / name).is_file()
              for name in ("silence.png", "talk1.png", "talk2.png",
                           "talk3.png", "blink.png")),
          list((st_dir / "images" / "example").glob("*")))
    check("example statuses and pictures are loaded from the user data folder",
          statuses(w_s) == {"img1": "idle", "img2": "talk1", "img3": "talk2",
                            "img4": "talk3", "img5": "blink"}
          and [i["name"] for i in w_s.image_list]
              == ["silence", "talk1", "talk2", "talk3", "blink"]
          and all(Path(w_s.image_paths[k]).parent == st_dir / "images" / "example"
                  for k in ("img1", "img2", "img3", "img4", "img5"))
          and all(w_s.view.images.get(k) is not None
                  for k in ("img1", "img2", "img3", "img4", "img5")),
          (statuses(w_s), w_s.image_paths))
    check("example thresholds are loaded (talk1 0.10, talk2 0.20, talk3 0.30)",
          w_s.thresholds == {"img2": 0.1, "img3": 0.2, "img4": 0.3},
          w_s.thresholds)
    exp_shake = {"img1": (8, 2), "img2": (8, 2), "img3": (8, 2),
                 "img4": (20, 80), "img5": (8, 2)}
    check("example shake spin boxes and view use 8/2 and talk3 20/80",
          w_s._shake_values == exp_shake
          and all(w_s.shake_widgets[k][0].value() == amp
                  and w_s.shake_widgets[k][1].value() == spd
                  for k, (amp, spd) in exp_shake.items())
          and all(w_s.view.shake[k] == {"amplitude": amp, "speed": spd}
                  for k, (amp, spd) in exp_shake.items()),
          (w_s._shake_values, w_s.view.shake))
    saved_st = json.loads((st_dir / "settings.json").read_text(encoding="utf-8"))
    sp = saved_st["profiles"][0]
    check("settings.json stores example with statuses, thresholds and shake settings",
          sp["id"] == "example" and sp["name"] == "example"
          and [i["status"] for i in sp["data"]["image_list"]]
              == ["idle", "talk1", "talk2", "talk3", "blink"]
          and sp["data"]["thresholds"] == {"img2": 0.1, "img3": 0.2, "img4": 0.3}
          and sp["data"]["shake"] == {
              "img1": {"amplitude": 8, "speed": 2},
              "img2": {"amplitude": 8, "speed": 2},
              "img3": {"amplitude": 8, "speed": 2},
              "img4": {"amplitude": 20, "speed": 80},
              "img5": {"amplitude": 8, "speed": 2}},
          sp)

    # The starter is a normal profile: edit it, add another character, restart.
    w_s.gain_slider.setValue(150)
    w_s.save_settings()
    w_s.add_profile()
    app.processEvents()
    check("after adding a character, example stays in images root and new one gets p1",
          [p["id"] for p in w_s.profiles] == ["example", "p1"]
          and w_s.active_profile_id == "p1"
          and w_s.profile_combo.itemText(0) == "example"
          and (st_dir / "images" / "p1").is_dir()
          and (st_dir / "images" / "example").is_dir())
    w_s2 = new_window()
    check("restart restores example first with its edited settings and pictures",
          [p["id"] for p in w_s2.profiles] == ["example", "p1"]
          and w_s2.profile_combo.itemText(0) == "example"
          and w_s2.profiles[0]["data"]["gain"] == 150
          and [i["status"] for i in w_s2.profiles[0]["data"]["image_list"]]
              == ["idle", "talk1", "talk2", "talk3", "blink"]
          and all((st_dir / "images" / "example" / f).is_file()
                  for f in ("silence.png", "talk1.png", "talk2.png",
                            "talk3.png", "blink.png")),
          (w_s2.profiles,))
    # Selecting example after restart loads its saved images/settings.
    switch_profile(w_s2, "example")
    app.processEvents()
    check("example profile data survives switching after restart",
          w_s2.active_profile_id == "example"
          and w_s2.gain_slider.value() == 150
          and len(w_s2.image_list) == 5)
finally:
    for _w in wins[_wins_before_starter:]:
        try:
            _w._save_timer.stop()
            _w.timer.stop()
            _w._activation_timer.stop()
        except Exception:
            pass
    main.starter_profile_dirs = lambda: []
    if _orig_env_data is None:
        os.environ.pop("MELLOWTUBER_DATA_DIR", None)
    else:
        os.environ["MELLOWTUBER_DATA_DIR"] = _orig_env_data
    if _orig_appdata is None:
        os.environ.pop("APPDATA", None)
    else:
        os.environ["APPDATA"] = _orig_appdata
    main.APP_DIR, main.IMAGES_DIR, main.CONFIG_PATH, main.STORAGE_NOTICE = _orig_storage_globals

check("still no data folder in the project after starter tests",
      not (Path(main.__file__).resolve().parent / main.DATA_DIR_NAME).exists()
      and not (Path(main.__file__).resolve().parent / main.PORTABLE_DATA_DIR_NAME).exists())

# ==========================================================================
print("\n[31] Memory-leak regression: retranslation table stays bounded")
write_config()
win_m = new_window()
for _ in range(5):
    add_slot(win_m)
app.processEvents()
start_i18n = len(win_m._i18n)
max_i18n = start_i18n
for i in range(40):
    k = add_slot(win_m)
    if i % 2 == 0:
        pick(win_m, k, "talk1")
    pick(win_m, k, "")
    win_m.delete_image(k)
    app.processEvents()
    max_i18n = max(max_i18n, len(win_m._i18n))
check("i18n entries do not accumulate across image/shake row rebuilds",
      start_i18n < 140 and max_i18n == start_i18n and len(win_m._i18n) == start_i18n,
      (start_i18n, max_i18n, len(win_m._i18n)))
# apply_language after many rebuilds must still work and not grow the table.
for i in range(10):
    k = add_slot(win_m)
    win_m.delete_image(k)
win_m.lang_combo.setCurrentIndex(win_m.lang_combo.findData("ru"))
app.processEvents()
win_m.lang_combo.setCurrentIndex(win_m.lang_combo.findData("en"))
app.processEvents()
check("language switch after many rebuilds works and keeps i18n bounded",
      len(win_m._i18n) == start_i18n
      and win_m.lang_combo.currentData() == "en"
      and not win_m.view.grab().isNull(),
      (len(win_m._i18n), start_i18n))
win_m.close()
app.processEvents()

# ==========================================================================
print(f"\nResult: {len(PASSED)} passed, {len(FAILED)} failed")
if FAILED:
    print("Failed checks:")
    for name in FAILED:
        print("  -", name)
    print("Temp dir kept for inspection:", TMP)
    sys.exit(1)
shutil.rmtree(TMP, ignore_errors=True)
print("All offscreen checks passed.")
