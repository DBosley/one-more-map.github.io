#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
=====================================================================
 Allflame Voyage - bulk chart + board-border importer  (Linux port)

 The Linux twin of voyage-import.ahk. Same three phases, same
 clipboard payload, same voyage-import.ini - only the plumbing
 differs (X11/XTest instead of AutoHotkey, Tesseract instead of the
 Windows OCR engine).

 Three phases:
   Phase 1 - stays in PoE, hovers every cell and Ctrl+C's it, appending
             each chart's text into one buffer (no window switching).
   Phase 2 - hovers the 12 board-border modifiers, or reveals them all
             at once with held Alt, and reads the tooltips with the
             local Tesseract engine. Screenshots never leave the PC.
   Phase 3 - switches to the browser ONCE and pastes the whole buffer;
             the solver parses and imports every chart from that one paste.
   Empty cells copy nothing and are skipped.
   English and Korean client Chart headers are both supported.

 ---------------------------------------------------------------
 WHY THIS WORKS ON WAYLAND TOO
   Path of Exile runs under Proton/Wine, so it is an X11 client - on a
   Wayland desktop it lives on Xwayland. Everything this script does to
   PoE (find the window, read its geometry, move the pointer, send keys,
   grab a screenshot) is plain X11 against that Xwayland display, which
   works on an X11 session and a Wayland session alike.
   Three platform details cost real debugging time, so they are worth
   knowing: the root window is NOT capturable under Xwayland (screenshots
   must come from the game's own drawable), keystrokes have to be sent
   with xdotool (python-xlib's XTEST requests never reach the game), and
   Wine publishes its clipboard to X only after it has noticed losing the
   selection - and then only on roughly every other Ctrl+C, so each cell
   parks a throwaway token on the clipboard and retries until the text
   changes. An attempt that comes back empty is NOT an empty cell.
   The one thing that can fall outside X11 is your BROWSER: a
   native-Wayland browser is invisible to X. When that happens the
   script still builds the whole payload, puts it on the clipboard and
   tells you to press Ctrl+V on the solver page yourself.

 ---------------------------------------------------------------
 ONE-TIME SETUP
  1. Install the dependencies (names for the common distros):

       Arch / CachyOS
         sudo pacman -S python-pillow python-xlib xdotool tesseract tesseract-data-eng
       Debian / Ubuntu
         sudo apt install python3-pil python3-xlib xdotool tesseract-ocr tesseract-ocr-eng
       Fedora
         sudo dnf install python3-pillow python3-xlib xdotool tesseract tesseract-langpack-eng

     Optional but recommended - the tray icon, setup wizard and keybind
     editor need Qt; without it the script runs headless in a terminal:
         Arch    sudo pacman -S python-pyqt6
         Debian  sudo apt install python3-pyqt6
         Fedora  sudo dnf install python3-pyqt6

     Korean client? Add the Korean traineddata as well
     (tesseract-data-kor / tesseract-ocr-kor / tesseract-langpack-kor).

  2. In PoE open the Voyage board so the Chart panel is fully visible
     and NOT scrolled. Use Windowed or Windowed Fullscreen.
  3. Open the solver in your browser; the tab title must contain
     "Allflame Voyage Solver", and click once inside the page so focus
     is on the page (not the address bar).
  4. Run it:   chmod +x voyage-import.py && ./voyage-import.py

 CALIBRATION (the Setup wizard walks you through it)
  The wizard opens on first run; later it lives in the tray menu
  ("Setup wizard...") or `./voyage-import.py --wizard`. One key does it
  all: hover whatever the wizard asks for and press F7 - chart grid
  corners, then each of the 12 border points, then an optional aim
  preview.
  - Set GRID_COLS / GRID_ROWS below to match your panel.

 RUN
  F9  = do the real import sweep (charts + borders)
  Shift+F9 = import the 12 borders only (no chart copying)
  F10 = abort at any time
  All keys are rebindable: tray icon -> "Keybinds...", or edit the
  [keys] section of voyage-import.ini. The calibration key (F7) only
  works while the Setup wizard is open.

  The script grabs its hotkeys from the X server, so PoE never sees
  them - pick keys you have not bound in game anyway.

 If you've bound Inventory (or anything else) to the C key, move that
 bind before importing: PoE hardcodes item-copy to Ctrl+C, and on empty
 cells the game lets the C fall through to your bind, flapping panels
 mid-sweep (issue #37).
=====================================================================
"""

from __future__ import annotations

import argparse
import configparser
import math
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from datetime import datetime
from pathlib import Path

# ---------------- CONFIG ----------------
POE_WIN_TITLE = "Path of Exile"           # PoE window title
BROWSER_WIN_TITLE = "Allflame Voyage Solver"  # the solver's browser tab title

GRID_COLS = 6    # columns in the Chart panel
GRID_ROWS = 10   # rows to sweep (overshooting is fine - empty cells skip)

# Proton needs noticeably longer than native Windows to start acting on input
# after it regains focus - at the AutoHotkey build's 60ms the held-Alt border
# reveal produced a completely bare board. Paid about twice per sweep.
ACTIVATE_DELAY = 0.35    # s after focusing a window
HOVER_DELAY = 0.028      # s for PoE to register the cursor before Ctrl+C
BORDER_HOVER_DELAY = 0.25  # s for a border tooltip to appear before OCR capture
BORDER_OCR_ATTEMPTS = 2  # retry once when both filtered and unfiltered OCR are empty
BORDER_PREVIEW_DELAY = 0.9  # s per point during the visual aim preview
PASTE_DELAY = 0.09       # s after the single big paste
CLIP_SETTLE = 0.05       # s for the throwaway token to land before Ctrl+C
CLIP_TIMEOUT = 0.30      # s to wait for Ctrl+C (only empty cells wait the full time)
COPY_ATTEMPTS = 3        # Proton publishes the clipboard on ~every other try
PAGE_FLIP_DELAY = 0.15   # s for the chart panel to redraw after clicking a page tab
POINTER_SETTLE = 0.15    # s for the game to notice the cursor before Alt is held
ALT_REVEAL_DELAY = 0.35  # s for held-Alt to reveal every border tooltip at once
OCR_TIMEOUT = 90         # s before a stuck Tesseract scan is stopped
# If it ever MISSES a chart, raise HOVER_DELAY ~10ms at a time (the cursor
# isn't settling before Ctrl+C). If the final paste drops some, raise PASTE_DELAY.
# ----------------------------------------

# version stamp - shown in diagnostic bundles so reports say what they ran
SCRIPT_VERSION = "2026-08-14-linux"

SCRIPT_DIR = Path(__file__).resolve().parent
INI_FILE = SCRIPT_DIR / "voyage-import.ini"
LOG_FILE = SCRIPT_DIR / "voyage-import.log"
TEMP_DIR = Path(tempfile.gettempdir())

BORDER_LABELS = [
    "TOP - left", "TOP - middle", "TOP - right",
    "RIGHT - top", "RIGHT - middle", "RIGHT - bottom",
    "BOTTOM - left", "BOTTOM - middle", "BOTTOM - right",
    "LEFT - top", "LEFT - middle", "LEFT - bottom",
]

CHART_HEADERS = ("Item Class: Chart", "아이템 종류: 해도")


class MissingDependency(Exception):
    """A required package is absent - the message carries the install command."""


def _import_pillow():
    try:
        from PIL import Image, ImageChops, ImageOps  # noqa: F401
    except ImportError as exc:
        raise MissingDependency(
            "Pillow is missing.\n"
            "  Arch/CachyOS  sudo pacman -S python-pillow\n"
            "  Debian/Ubuntu sudo apt install python3-pil\n"
            "  Fedora        sudo dnf install python3-pillow"
        ) from exc
    return Image, ImageChops, ImageOps


def _import_xlib():
    try:
        from Xlib import X, XK, Xatom, display, error, protocol
    except ImportError as exc:
        raise MissingDependency(
            "python-xlib is missing.\n"
            "  Arch/CachyOS  sudo pacman -S python-xlib\n"
            "  Debian/Ubuntu sudo apt install python3-xlib\n"
            "  Fedora        sudo dnf install python3-xlib"
        ) from exc
    return X, XK, Xatom, display, error, protocol


# ---------------- ACTIVITY LOG ----------------
# Small rolling log beside the script. The diagnostic bundle ships it, so
# "it didn't work" reports arrive with what actually happened. Capped at
# ~256 KB - the oldest half is dropped when it grows past that.
def log(msg: str) -> None:
    try:
        if LOG_FILE.exists() and LOG_FILE.stat().st_size > 262144:
            keep = LOG_FILE.read_text("utf-8", errors="replace")[-131072:]
            LOG_FILE.write_text(keep, "utf-8")
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with LOG_FILE.open("a", encoding="utf-8") as handle:
            handle.write(f"{stamp} | {msg}\n")
    except OSError:
        pass


def save_diag_text(name: str, text: str) -> None:
    """Keep the last OCR / chart text around for the diagnostic bundle."""
    try:
        (TEMP_DIR / f"voyage-diag-{name}.txt").write_text(text, "utf-8")
    except OSError:
        pass


# ---------------- SETTINGS ----------------
# Same file, same section and key names as the AutoHotkey script, so a
# dual-boot player can carry one voyage-import.ini between Windows and Linux.
class Settings:
    def __init__(self, path: Path = INI_FILE):
        self.path = path
        self.parser = configparser.ConfigParser(delimiters=("=",), interpolation=None)
        self.parser.optionxform = str  # type: ignore[assignment] - keep AHK's key casing
        self.reload()

    def reload(self) -> None:
        self.parser.read(self.path, encoding="utf-8")

    def get(self, section: str, key: str, default: str = "") -> str:
        try:
            return self.parser.get(section, key)
        except (configparser.NoSectionError, configparser.NoOptionError):
            return default

    def get_int(self, section: str, key: str, default: int = 0) -> int:
        try:
            return int(float(self.get(section, key, str(default))))
        except ValueError:
            return default

    def set(self, section: str, key: str, value) -> None:
        if not self.parser.has_section(section):
            self.parser.add_section(section)
        self.parser.set(section, key, str(value))
        self.save()

    def drop_section(self, section: str) -> None:
        if self.parser.has_section(section):
            self.parser.remove_section(section)
            self.save()

    def save(self) -> None:
        try:
            with self.path.open("w", encoding="utf-8") as handle:
                self.parser.write(handle, space_around_delimiters=False)
        except OSError as exc:
            log(f"ini save failed | {exc}")


class Calibration:
    """The calibrated screen geometry, mirroring the AHK globals."""

    def __init__(self, settings: Settings):
        self.settings = settings
        self.reload()

    def reload(self) -> None:
        get = self.settings.get_int
        self.tl = (get("grid", "TLx"), get("grid", "TLy"))
        self.br = (get("grid", "BRx"), get("grid", "BRy"))
        self.page1_tab = (get("pages", "Tab1X"), get("pages", "Tab1Y"))
        self.page2_tab = (get("pages", "Tab2X"), get("pages", "Tab2Y"))
        self.border_tl = (get("board", "TopLeftX"), get("board", "TopY"))
        self.border_br = (get("board", "BottomRightX"), get("board", "BottomY"))
        self.empty_skip_rows = get("sweep", "EmptySkipRows", 2)
        self.alt_scan = get("sweep", "AltScan", 1)
        self.lang = self.settings.get("sweep", "Lang", "")
        self.exact_points: list[tuple[int, int]] = []
        for index in range(1, 13):
            point = (get("board-exact", f"Point{index}X"), get("board-exact", f"Point{index}Y"))
            if point == (0, 0):
                self.exact_points = []
                break
            self.exact_points.append(point)

    @property
    def grid_calibrated(self) -> bool:
        return all(value != 0 for value in (*self.tl, *self.br))

    @property
    def pages_calibrated(self) -> bool:
        return any(self.page1_tab) and any(self.page2_tab)

    @property
    def exact_borders_calibrated(self) -> bool:
        return len(self.exact_points) == 12

    @property
    def board_calibrated(self) -> bool:
        if self.exact_borders_calibrated:
            return True
        return (
            any(self.border_tl)
            and self.border_br[0] > self.border_tl[0]
            and self.border_br[1] > self.border_tl[1]
        )

    def cell_pos(self, row: int, col: int) -> tuple[int, int]:
        dx = (self.br[0] - self.tl[0]) / (GRID_COLS - 1) if GRID_COLS > 1 else 0
        dy = (self.br[1] - self.tl[1]) / (GRID_ROWS - 1) if GRID_ROWS > 1 else 0
        return round(self.tl[0] + col * dx), round(self.tl[1] + row * dy)

    def border_points(self) -> list[tuple[int, int]]:
        if self.exact_borders_calibrated:
            return list(self.exact_points)

        # The quick calibration defines the outer rectangle. Each modifier sits at
        # the centre of one of the three equal edge segments, never outside it.
        left, top = self.border_tl
        right, bottom = self.border_br
        cell_w = (right - left) / 3
        cell_h = (bottom - top) / 3
        points: list[tuple[int, int]] = []
        for i in range(3):  # 0-2: top, left to right
            points.append((round(left + (i + 0.5) * cell_w), top))
        for i in range(3):  # 3-5: right, top to bottom
            points.append((right, round(top + (i + 0.5) * cell_h)))
        for i in range(3):  # 6-8: bottom, left to right
            points.append((round(left + (i + 0.5) * cell_w), bottom))
        for i in range(3):  # 9-11: left, top to bottom
            points.append((left, round(top + (i + 0.5) * cell_h)))
        return points

    def clear_exact_borders(self) -> None:
        self.exact_points = []
        self.settings.drop_section("board-exact")


# ---------------- X11 LAYER ----------------
# Everything the AutoHotkey build got from the OS: find a window, read its
# geometry, focus it, warp the pointer, fake key/button presses, grab global
# hotkeys, and screenshot a region. Under Wayland this all runs against the
# Xwayland display, which is exactly where PoE lives.
class Screen:
    def __init__(self):
        self.X, self.XK, self.Xatom, dpy, self.xerror, self.protocol = _import_xlib()
        try:
            self.display = dpy.Display()
        except Exception as exc:  # noqa: BLE001 - Xlib raises several unrelated types
            raise MissingDependency(
                f"Can't open an X display ({exc}).\n"
                "On a Wayland session make sure Xwayland is running - PoE needs it too."
            ) from exc
        self.xdotool = shutil.which("xdotool")
        if not self.xdotool:
            raise MissingDependency(
                "xdotool is missing - it is what actually drives the mouse and keyboard.\n"
                "  Arch/CachyOS  sudo pacman -S xdotool\n"
                "  Debian/Ubuntu sudo apt install xdotool\n"
                "  Fedora        sudo dnf install xdotool"
            )
        self.root = self.display.screen().root
        self.atom = self.display.intern_atom
        self._grabs: dict[tuple[int, int], str] = {}
        self._clip_window = None
        # Several loops drain the X queue (the sweep, the clipboard read, the
        # main loop). Hotkeys land here instead of being handled wherever they
        # happened to be noticed, so an abort pressed during a clipboard wait
        # is never swallowed.
        self.pending_hotkeys: list[str] = []

    # ---- windows ----
    def _window_name(self, window) -> str:
        for prop in ("_NET_WM_NAME", "WM_NAME"):
            try:
                value = window.get_full_property(self.atom(prop), self.X.AnyPropertyType)
            except Exception:  # noqa: BLE001
                continue
            if value and value.value:
                raw = value.value
                if isinstance(raw, bytes):
                    return raw.decode("utf-8", errors="replace")
                return str(raw)
        return ""

    def _toplevels(self):
        """Managed windows first (_NET_CLIENT_LIST), then a full tree walk."""
        try:
            prop = self.root.get_full_property(self.atom("_NET_CLIENT_LIST"), self.Xatom.WINDOW)
            if prop:
                for wid in prop.value:
                    yield self.display.create_resource_object("window", wid)
        except Exception:  # noqa: BLE001
            pass
        stack = [self.root]
        while stack:
            window = stack.pop()
            try:
                children = window.query_tree().children
            except Exception:  # noqa: BLE001
                continue
            for child in children:
                stack.append(child)
                yield child

    def find_window(self, title_fragment: str):
        """Largest viewable window whose title contains the fragment."""
        needle = title_fragment.casefold()
        best = None
        best_area = -1
        seen: set[int] = set()
        for window in self._toplevels():
            if window.id in seen:
                continue
            seen.add(window.id)
            if needle not in self._window_name(window).casefold():
                continue
            try:
                if window.get_attributes().map_state != self.X.IsViewable:
                    continue
                geom = window.get_geometry()
            except Exception:  # noqa: BLE001
                continue
            area = geom.width * geom.height
            if area > best_area:
                best, best_area = window, area
        return best

    def window_rect(self, window) -> tuple[int, int, int, int]:
        geom = window.get_geometry()
        origin = self.root.translate_coords(window, 0, 0)
        return origin.x, origin.y, geom.width, geom.height

    def active_window_id(self) -> int:
        try:
            prop = self.root.get_full_property(self.atom("_NET_ACTIVE_WINDOW"), self.X.AnyPropertyType)
            return int(prop.value[0]) if prop and prop.value else 0
        except Exception:  # noqa: BLE001
            return 0

    def activate(self, window) -> None:
        """_NET_ACTIVE_WINDOW is what a pager sends; KWin/Mutter/i3 all honour it."""
        message = self.protocol.event.ClientMessage(
            window=window,
            client_type=self.atom("_NET_ACTIVE_WINDOW"),
            data=(32, [2, self.X.CurrentTime, 0, 0, 0]),
        )
        mask = self.X.SubstructureRedirectMask | self.X.SubstructureNotifyMask
        self.root.send_event(message, event_mask=mask)
        try:
            window.configure(stack_mode=self.X.Above)
            window.set_input_focus(self.X.RevertToParent, self.X.CurrentTime)
        except Exception:  # noqa: BLE001
            pass
        self.display.sync()

    def wait_active(self, window, timeout: float = 2.0) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.active_window_id() == window.id:
                return True
            time.sleep(0.03)
        return False

    # ---- input ----
    # Input goes out through xdotool rather than python-xlib's XTEST binding.
    # Measured on KDE/Xwayland against a live client (2026-08-14): xdotool's
    # keystrokes reach the game, python-xlib's FakeInput requests do not, with
    # the same window focused in the same instant. Pointer warping works either
    # way; keep one path so there is one thing to debug.
    def _xdo(self, *args: str) -> None:
        subprocess.run([str(self.xdotool), *args], check=False, timeout=10)

    def warp(self, x: int, y: int) -> None:
        self._xdo("mousemove", "--sync", str(int(x)), str(int(y)))

    def pointer_at(self) -> tuple[int, int]:
        pointer = self.root.query_pointer()
        return pointer.root_x, pointer.root_y

    def pointer_settled(self, x: int, y: int, tolerance: int = 3) -> bool:
        """
        A hand on the mouse beats the warp, and the cell that was actually
        hovered is then whatever the player was pointing at - which copies the
        wrong item or nothing at all. Checking where the cursor really is just
        before Ctrl+C turns that into something the sweep can report instead of
        a silent miss.
        """
        at_x, at_y = self.pointer_at()
        return abs(at_x - int(x)) <= tolerance and abs(at_y - int(y)) <= tolerance

    def click(self, x: int, y: int, button: int = 1) -> None:
        self.warp(x, y)
        time.sleep(0.02)
        self._xdo("click", str(button))

    def _keycode(self, name: str) -> int:
        keysym = self.XK.string_to_keysym(name)
        if keysym == 0:
            raise ValueError(f"unknown key name: {name}")
        keycode = self.display.keysym_to_keycode(keysym)
        if keycode == 0:
            raise ValueError(f"key not on this keyboard layout: {name}")
        return keycode

    def key_down(self, name: str) -> None:
        self._xdo("keydown", name)

    def key_up(self, name: str) -> None:
        self._xdo("keyup", name)

    def send_combo(self, spec: str) -> None:
        """`spec` is xdotool's own syntax: 'ctrl+c', 'ctrl+v', 'BackSpace'."""
        self._xdo("key", "--clearmodifiers", spec)

    def release_modifiers(self) -> None:
        """The script sends Ctrl and holds Alt - make sure neither stays stuck."""
        self._xdo("keyup", "ctrl", "alt", "shift")

    # ---- hotkeys ----
    # Lock modifiers are part of the event state, so every grab needs its
    # CapsLock / NumLock variants or the hotkey dies the moment NumLock is on.
    LOCK_MASKS = (0, 2, 16, 18)  # none, LockMask, Mod2Mask(NumLock), both

    def grab_hotkey(self, keycode: int, modmask: int, action: str) -> None:
        for extra in self.LOCK_MASKS:
            self.root.grab_key(
                keycode, modmask | extra, True, self.X.GrabModeAsync, self.X.GrabModeAsync
            )
        self._grabs[(keycode, modmask)] = action
        self.display.sync()

    def ungrab_hotkey(self, keycode: int, modmask: int) -> None:
        for extra in self.LOCK_MASKS:
            try:
                self.root.ungrab_key(keycode, modmask | extra)
            except Exception:  # noqa: BLE001
                pass
        self._grabs.pop((keycode, modmask), None)
        self.display.sync()

    def ungrab_all(self) -> None:
        for keycode, modmask in list(self._grabs):
            self.ungrab_hotkey(keycode, modmask)

    def parse_hotkey(self, spec: str) -> tuple[int, int]:
        """Accepts 'shift+F9' and the AutoHotkey '+F9' / '^F4' / '!F5' forms."""
        text = spec.strip()
        modmask = 0
        ahk_modifiers = {"^": self.X.ControlMask, "!": self.X.Mod1Mask, "+": self.X.ShiftMask}
        while text and text[0] in ahk_modifiers:
            modmask |= ahk_modifiers[text[0]]
            text = text[1:]
        named = {
            "ctrl": self.X.ControlMask, "control": self.X.ControlMask,
            "alt": self.X.Mod1Mask, "shift": self.X.ShiftMask,
            "super": self.X.Mod4Mask, "win": self.X.Mod4Mask,
        }
        parts = [part for part in re.split(r"[+\-]", text) if part]
        while len(parts) > 1 and parts[0].lower() in named:
            modmask |= named[parts.pop(0).lower()]
        if not parts:
            raise ValueError(f"no key in hotkey '{spec}'")
        return self._keycode(parts[0]), modmask

    def hotkey_action(self, keycode: int, state: int) -> str | None:
        # keep only the modifiers a hotkey can be bound to; the lock bits the
        # grab tolerated and any held mouse buttons must not change the match
        wanted = self.X.ShiftMask | self.X.ControlMask | self.X.Mod1Mask | self.X.Mod4Mask
        return self._grabs.get((keycode, state & wanted))

    def handle_event(self, event):
        """
        The one place X events are interpreted. Returns the event back when it
        is none of our business, so a caller waiting on something specific
        (a SelectionNotify, say) can still see it.
        """
        if event.type == self.X.KeyPress:
            action = self.hotkey_action(event.detail, event.state)
            if action:
                self.pending_hotkeys.append(action)
            return None
        return event

    def take_hotkeys(self) -> list[str]:
        actions, self.pending_hotkeys = self.pending_hotkeys, []
        return actions

    # ---- capture ----
    def capture(self, window, width: int, height: int):
        """
        Grab straight from the game's own drawable, not the root window.
        Xwayland's root is not a capturable drawable - GetImage on it fails
        with BadMatch even at 0,0 - and reading the client window is better
        anyway: nothing the desktop paints on top (our own status overlay
        included) can photobomb the tooltip the OCR needs to read.
        """
        Image, _, _ = _import_pillow()
        if width <= 0 or height <= 0:
            raise ValueError("Invalid Path of Exile window size.")
        raw = window.get_image(0, 0, int(width), int(height), self.X.ZPixmap, 0xFFFFFFFF)
        data = raw.data
        if isinstance(data, str):
            data = data.encode("latin-1")
        return Image.frombytes("RGB", (int(width), int(height)), data, "raw", "BGRX")

    # ---- clipboard ----
    # Reading is done natively off the X server: a ConvertSelection round trip
    # is sub-millisecond, where shelling out to wl-paste for every poll of
    # every cell would cost minutes over a full sweep.
    def _ensure_clip_window(self):
        if self._clip_window is None:
            self._clip_window = self.root.create_window(
                -10, -10, 1, 1, 0, self.display.screen().root_depth,
                self.X.InputOutput, self.X.CopyFromParent,
                event_mask=self.X.PropertyChangeMask,
            )
        return self._clip_window

    def read_clipboard(self, timeout: float = 1.0) -> str:
        """Pull CLIPBOARD as UTF-8 straight off the X server (no subprocess)."""
        window = self._ensure_clip_window()
        prop = self.atom("VOYAGE_CLIP")
        window.convert_selection(
            self.atom("CLIPBOARD"), self.atom("UTF8_STRING"), prop, self.X.CurrentTime
        )
        self.display.sync()
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if not self.display.pending_events():
                time.sleep(0.005)
                continue
            event = self.handle_event(self.display.next_event())
            if event is None or event.type != self.X.SelectionNotify:
                continue
            if event.property == 0:
                return ""
            data = window.get_full_property(prop, self.X.AnyPropertyType)
            window.delete_property(prop)
            if not data or not data.value:
                return ""
            value = data.value
            if isinstance(value, bytes):
                return value.decode("utf-8", errors="replace")
            return str(value)
        return ""


def set_clipboard(text: str) -> bool:
    """
    The final payload has to survive for a browser that may be a native
    Wayland client, so hand it to a real clipboard manager rather than
    holding the X selection ourselves.
    """
    candidates = []
    if os.environ.get("WAYLAND_DISPLAY") and shutil.which("wl-copy"):
        candidates.append(["wl-copy"])
    if shutil.which("xclip"):
        candidates.append(["xclip", "-selection", "clipboard"])
    if shutil.which("xsel"):
        candidates.append(["xsel", "--clipboard", "--input"])
    if shutil.which("wl-copy"):
        candidates.append(["wl-copy"])
    for command in candidates:
        try:
            subprocess.run(command, input=text.encode("utf-8"), check=True, timeout=10)
            return True
        except (OSError, subprocess.SubprocessError):
            continue
    return False


# ---------------- IMAGE PREPARATION ----------------
# A faithful port of VoyageOcrImage::Prepare / ::Normalize from the AHK's
# embedded PowerShell helper: keep the lavender modifier text, throw the rest
# of the game away, then upscale and pad so the OCR engine has room to work.
PREPARE_PADDING = 64
PREPARE_MAX_EDGE = 6000.0
PREPARE_MAX_SCALE = 2.0


def _prepare_scale(width: int, height: int) -> float:
    return min(PREPARE_MAX_SCALE, PREPARE_MAX_EDGE / max(width, height))


def _upscale_and_pad(mask, scale: float):
    """Same geometry for every path, so OCR word rects map back identically."""
    Image, _, _ = _import_pillow()
    scaled = mask.resize(
        (round(mask.width * scale), round(mask.height * scale)), Image.NEAREST
    )
    canvas = Image.new("L", (scaled.width + 2 * PREPARE_PADDING, scaled.height + 2 * PREPARE_PADDING), 255)
    canvas.paste(scaled, (PREPARE_PADDING, PREPARE_PADDING))
    return canvas


def prepare(image):
    """
    PoE board modifiers use lavender text. Keep its anti-aliased pixels and
    discard inventory levels, icons, scenery and other white UI text; the
    survivors become black on white, which is what Tesseract wants.
    """
    _, ImageChops, _ = _import_pillow()
    red, green, blue = image.convert("RGB").split()
    bright = blue.point(lambda v: 255 if v >= 130 else 0)
    blue_over_red = ImageChops.subtract(blue, red).point(lambda v: 255 if v >= 30 else 0)
    blue_over_green = ImageChops.subtract(blue, green).point(lambda v: 255 if v >= 30 else 0)
    neutral = ImageChops.difference(red, green).point(lambda v: 255 if v <= 18 else 0)
    keep = ImageChops.multiply(
        ImageChops.multiply(bright, blue_over_red),
        ImageChops.multiply(blue_over_green, neutral),
    )
    mask = keep.point(lambda v: 0 if v else 255)  # text black, everything else white
    scale = _prepare_scale(image.width, image.height)
    return _upscale_and_pad(mask, scale), scale


def normalize(image):
    """
    Last-chance pass for washed-out captures (the Linux twin of issue #33's
    HDR rescue): stretch the 2nd..98th percentile luminance to full range,
    then invert, because the game's light-on-dark tooltips read far better
    for Tesseract as dark text on a light page.
    """
    _, _, ImageOps = _import_pillow()
    gray = image.convert("L")
    histogram = gray.histogram()
    total = sum(histogram)
    low, high, seen = 0, 255, 0
    for value, count in enumerate(histogram):
        seen += count
        if seen >= total * 0.02:
            low = value
            break
    seen = 0
    for value in range(255, -1, -1):
        seen += histogram[value]
        if seen >= total * 0.02:
            high = value
            break
    if high <= low:
        low, high = 0, 255
    span = high - low
    stretched = gray.point(lambda v: max(0, min(255, round((v - low) * 255 / span))))
    inverted = ImageOps.invert(stretched)
    scale = _prepare_scale(image.width, image.height)
    return _upscale_and_pad(inverted, scale), scale


def plain_invert(image):
    """The unfiltered retry: no mask, just make the light tooltip text dark."""
    _, _, ImageOps = _import_pillow()
    gray = ImageOps.invert(image.convert("L"))
    scale = _prepare_scale(image.width, image.height)
    return _upscale_and_pad(gray, scale), scale


# ---------------- OCR ----------------
class OcrError(Exception):
    pass


class Ocr:
    """
    Tesseract stands in for Windows.Media.Ocr. `tsv` output gives per-word
    boxes, which is the piece the one-shot Alt overview needs to tell twelve
    tooltips apart.
    """

    # A whole tooltip reads best as a uniform block; the Alt overview is a
    # dozen small blocks scattered over a screenshot, which is what sparse
    # mode is for.
    PSM_BLOCK = "6"
    PSM_SPARSE = "11"

    def __init__(self, language: str = ""):
        self.binary = shutil.which("tesseract")
        if not self.binary:
            raise MissingDependency(
                "tesseract is missing.\n"
                "  Arch/CachyOS  sudo pacman -S tesseract tesseract-data-eng\n"
                "  Debian/Ubuntu sudo apt install tesseract-ocr tesseract-ocr-eng\n"
                "  Fedora        sudo dnf install tesseract tesseract-langpack-eng"
            )
        self.available = self._list_langs()
        self.language = self._pick_language(language)

    def _list_langs(self) -> list[str]:
        try:
            result = subprocess.run(
                [str(self.binary), "--list-langs"], capture_output=True, text=True, timeout=20
            )
        except (OSError, subprocess.SubprocessError):
            return []
        return [line.strip() for line in result.stdout.splitlines()[1:] if line.strip()]

    def _pick_language(self, requested: str) -> str:
        wanted = requested or "eng"
        if not self.available or wanted in self.available:
            return wanted
        # A wrong-language engine "works" but returns empty or garbage text,
        # so say exactly which package is missing rather than scanning blind.
        packages = {
            "eng": ("tesseract-data-eng", "tesseract-ocr-eng", "tesseract-langpack-eng"),
            "kor": ("tesseract-data-kor", "tesseract-ocr-kor", "tesseract-langpack-kor"),
        }.get(wanted, (f"tesseract-data-{wanted}", f"tesseract-ocr-{wanted}", f"tesseract-langpack-{wanted}"))
        raise MissingDependency(
            f"Tesseract has no '{wanted}' language data (it has: "
            f"{', '.join(self.available) or 'nothing'}).\n"
            f"  Arch/CachyOS  sudo pacman -S {packages[0]}\n"
            f"  Debian/Ubuntu sudo apt install {packages[1]}\n"
            f"  Fedora        sudo dnf install {packages[2]}"
        )

    def _run(self, image, psm: str, output: str) -> str:
        binary = str(self.binary)
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as handle:
            path = handle.name
        try:
            image.save(path)
            command = [
                binary, path, "stdout",
                "-l", self.language,
                "--psm", psm,
                "-c", "preserve_interword_spaces=1",
            ]
            if output == "tsv":
                command.append("tsv")
            result = subprocess.run(
                command, capture_output=True, text=True, timeout=OCR_TIMEOUT
            )
            if result.returncode != 0:
                raise OcrError(result.stderr.strip().splitlines()[-1] if result.stderr.strip() else "tesseract failed")
            return result.stdout
        except subprocess.TimeoutExpired as exc:
            raise OcrError(f"tesseract timed out after {OCR_TIMEOUT}s") from exc
        finally:
            try:
                os.unlink(path)
            except OSError:
                pass

    def text(self, image, psm: str = PSM_BLOCK) -> str:
        return "\n".join(
            line.strip() for line in self._run(image, psm, "text").splitlines() if line.strip()
        )

    def line_rects(self, image, scale: float, pad: float, psm: str = PSM_SPARSE) -> list[dict]:
        """Word boxes grouped into lines, mapped back to source-image coordinates."""
        tsv = self._run(image, psm, "tsv")
        rows = tsv.splitlines()
        if not rows:
            return []
        header = rows[0].split("\t")
        try:
            columns = {name: header.index(name) for name in
                       ("level", "block_num", "par_num", "line_num", "left", "top", "width", "height", "conf", "text")}
        except ValueError:
            return []
        lines: dict[tuple[int, int, int], dict] = {}
        for row in rows[1:]:
            fields = row.split("\t")
            if len(fields) <= columns["text"]:
                continue
            if fields[columns["level"]] != "5":  # level 5 = a word
                continue
            word = fields[columns["text"]].strip()
            if not word:
                continue
            try:
                conf = float(fields[columns["conf"]])
                left = int(fields[columns["left"]])
                top = int(fields[columns["top"]])
                width = int(fields[columns["width"]])
                height = int(fields[columns["height"]])
            except ValueError:
                continue
            if conf < 30:
                continue
            key = (
                int(fields[columns["block_num"]]),
                int(fields[columns["par_num"]]),
                int(fields[columns["line_num"]]),
            )
            entry = lines.get(key)
            if entry is None:
                lines[key] = {
                    "words": [word],
                    "x": left, "y": top, "r": left + width, "b": top + height,
                }
            else:
                entry["words"].append(word)
                entry["x"] = min(entry["x"], left)
                entry["y"] = min(entry["y"], top)
                entry["r"] = max(entry["r"], left + width)
                entry["b"] = max(entry["b"], top + height)
        found = []
        for entry in lines.values():
            found.append({
                "text": " ".join(entry["words"]),
                "x": (entry["x"] - pad) / scale,
                "y": (entry["y"] - pad) / scale,
                "r": (entry["r"] - pad) / scale,
                "b": (entry["b"] - pad) / scale,
            })
        return found

    def read_lines(self, image) -> str:
        """
        The lavender-only mask can occasionally be empty even though the
        tooltip is visible, so fall back to the unfiltered shot and then to a
        contrast-stretched one before declaring the border unreadable.
        """
        for build in (prepare, plain_invert, normalize):
            prepared, _ = build(image)
            text = self.text(prepared)
            if text.strip():
                return text
        raise OcrError(
            "Tesseract returned no text after filtered, unfiltered and "
            "contrast-stretched scans. Is the tooltip actually on screen, and "
            "is the border calibration aimed at it?"
        )


# ---------------- BORDER BLOCK ASSEMBLY ----------------
def add_block(index: int, text: str) -> str:
    return f"=== VOYAGE BORDER {index} ===\n{text}\n=== END VOYAGE BORDER ===\n"


BORDER_BLOCK_RE = re.compile(
    r"=== VOYAGE BORDER (\d+) ===\r?\n([\s\S]*?)\r?\n=== END VOYAGE BORDER ==="
)


def parse_border_blocks(blob: str) -> dict[int, str]:
    """Split a payload of '=== VOYAGE BORDER n ===' blocks into index -> inner text."""
    return {int(match.group(1)): match.group(2) for match in BORDER_BLOCK_RE.finditer(blob)}


def plausible_block(text: str) -> bool:
    """
    A border modifier is always a multi-word sentence, so anything shorter is
    OCR noise picked off the board art. Junk is not harmless here: the matcher
    pairs every point with some block, so one stray glyph claims a slot and
    pushes that slot's real tooltip onto its neighbour - a swapped corner pair
    rather than an obviously empty one (reported: a lone "#" took TOP-left and
    displaced it to LEFT-top).
    """
    words = [word for word in re.split(r"\s+", text) if len(word) > 1]
    return len(text.strip()) >= 12 and len(words) >= 3


def cluster_lines(lines: list[dict]) -> list[dict]:
    """Cluster vertically-adjacent, horizontally-overlapping OCR lines into tooltips."""
    blocks: list[dict] = []
    for line in sorted(lines, key=lambda item: item["y"]):
        joined = False
        for block in blocks:
            line_height = max(12.0, line["b"] - line["y"])
            overlap = min(line["r"], block["r"]) - max(line["x"], block["x"])
            if (line["y"] - block["b"]) <= line_height * 0.9 and overlap > 0:
                block["text"] += "\n" + line["text"]
                block["x"] = min(block["x"], line["x"])
                block["r"] = max(block["r"], line["r"])
                block["b"] = max(block["b"], line["b"])
                joined = True
                break
        if not joined:
            blocks.append(dict(line))
    return blocks


def _border_spacing(points) -> float:
    """Median distance from each border point to its nearest neighbour."""
    nearest = []
    for i, point in enumerate(points):
        others = [
            math.hypot(other[0] - point[0], other[1] - point[1])
            for j, other in enumerate(points)
            if j != i
        ]
        if others:
            nearest.append(min(others))
    if not nearest:
        return 0.0
    nearest.sort()
    return nearest[len(nearest) // 2]


def resolve_border_assignment(points, blocks: list[dict]) -> list[int | None]:
    """
    Match tooltip blocks to border points as a GLOBAL assignment, not greedy
    nearest: tooltips render offset outward and stack along a side, so a
    tooltip's individually-nearest point is often its neighbour's. Start from
    the greedy solution, then 2-opt swap pairs until total distance is locally
    minimal - for 12 points this converges instantly and fixes the cascades.
    CONFIRMED against a player-annotated board (2026-08-14) in the AutoHotkey
    build: this global matching placed all 12 correctly; plain cheapest-first
    greedy swapped the three corner pairs. Keep the 2-opt.
    """
    count = len(points)
    dist = [[0.0] * len(blocks) for _ in range(count)]
    for p, point in enumerate(points):
        for b, block in enumerate(blocks):
            cx = (block["x"] + block["r"]) / 2.0
            cy = (block["y"] + block["b"]) / 2.0
            dist[p][b] = (cx - point[0]) ** 2 + (cy - point[1]) ** 2

    assigned: list[int | None] = [None] * count
    used: set[int] = set()
    order = sorted(
        ((dist[p][b], p, b) for p in range(count) for b in range(len(blocks))),
        key=lambda item: item[0],
    )
    for _, p, b in order:
        if assigned[p] is None and b not in used:
            assigned[p] = b
            used.add(b)

    for _ in range(50):
        improved = False
        for i in range(count):
            for j in range(i + 1, count):
                bi, bj = assigned[i], assigned[j]
                if bi is None or bj is None:
                    continue
                if dist[i][bj] + dist[j][bi] < dist[i][bi] + dist[j][bj]:
                    assigned[i], assigned[j] = bj, bi
                    improved = True
        if not improved:
            break
    return assigned


# ---------------- THE IMPORTER ----------------
class Aborted(Exception):
    pass


class Importer:
    def __init__(self, screen: Screen, calibration: Calibration, ui: "Ui"):
        self.screen = screen
        self.calibration = calibration
        self.ui = ui
        self.running = False
        self.disturbed = 0
        self._token_seq = 0
        self._ocr: Ocr | None = None

    # ---- helpers ----
    def ocr(self) -> Ocr:
        if self._ocr is None:
            self._ocr = Ocr(self.calibration.lang or self.detect_language())
            log(f"OCR engine language {self._ocr.language}")
        return self._ocr

    def detect_language(self) -> str:
        """The Korean client ships as a *_KG executable; everything else reads as English."""
        window = self.screen.find_window(POE_WIN_TITLE)
        if window is None:
            return ""
        try:
            prop = window.get_full_property(self.screen.atom("WM_CLASS"), self.screen.X.AnyPropertyType)
            value = prop.value.decode("utf-8", errors="replace") if prop else ""
        except Exception:  # noqa: BLE001
            value = ""
        return "kor" if re.search(r"_kg", value, re.IGNORECASE) else ""

    def pump(self) -> None:
        """Keep the abort hotkey and clipboard duties alive during a long sweep."""
        self.ui.pump()
        while self.screen.display.pending_events():
            self.screen.handle_event(self.screen.display.next_event())
        if "Abort" in self.screen.take_hotkeys():
            self.abort()

    def sleep(self, seconds: float) -> None:
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            self.pump()
            if not self.running:
                raise Aborted()
            time.sleep(min(0.02, max(0.0, deadline - time.monotonic())))

    def abort(self) -> None:
        if self.running:
            self.running = False
            self.screen.release_modifiers()
            self.ui.flash("Aborted.", 2000)
            log("aborted by hotkey")

    # ---- phase 1 ----
    def copy_charts(self) -> tuple[str, dict]:
        stats = {"copied": 0, "skipped": 0, "non_chart": 0, "identical": True}
        blob_parts: list[str] = []
        first_chart = ""
        self.disturbed = 0
        pages = 2 if self.calibration.pages_calibrated else 1
        log(
            f"sweep start | grid {GRID_COLS}x{GRID_ROWS} | pages {pages} | "
            f"EmptySkipRows {self.calibration.empty_skip_rows} | AltScan {self.calibration.alt_scan}"
        )
        for page in range(1, pages + 1):
            if pages == 2:
                tab = self.calibration.page1_tab if page == 1 else self.calibration.page2_tab
                self.screen.click(*tab)
                self.sleep(PAGE_FLIP_DELAY)
            # charts pack from the top - a run of empty cells means the rest of
            # the page is blank, so stop paying the clipboard timeout for them
            empty_streak = 0
            empty_skip_cells = self.calibration.empty_skip_rows * GRID_COLS
            for row in range(GRID_ROWS):
                page_done = False
                for col in range(GRID_COLS):
                    x, y = self.calibration.cell_pos(row, col)
                    clip = self.copy_cell(x, y)
                    if clip is None:
                        stats["skipped"] += 1
                        empty_streak += 1
                        if empty_skip_cells and empty_streak >= empty_skip_cells:
                            self.ui.status(
                                f"Page {page}: {self.calibration.empty_skip_rows} blank rows"
                                " - skipping the rest..."
                            )
                            page_done = True
                            break
                        continue
                    if not any(header in clip for header in CHART_HEADERS):
                        stats["skipped"] += 1
                        stats["non_chart"] += 1
                        empty_streak = 0
                        continue
                    empty_streak = 0
                    # Keep identical item text: separate physical Charts are separate
                    # solver pieces even when every copied property is the same.
                    blob_parts.append(clip)
                    stats["copied"] += 1
                    if not first_chart:
                        first_chart = clip
                    elif clip != first_chart:
                        stats["identical"] = False
                    self.ui.status(
                        f"Copying page {page}... row {row + 1} col {col + 1}\n"
                        f"charts {stats['copied']}   skipped {stats['skipped']}"
                    )
                if page_done:
                    break
        # leave PoE back on page 1 for the player
        if pages == 2:
            self.screen.click(*self.calibration.page1_tab)
            self.sleep(PAGE_FLIP_DELAY)
        return "\n".join(blob_parts), stats

    def copy_cell(self, x: int, y: int) -> str | None:
        """
        Hover a cell and Ctrl+C it; None means the slot was empty.

        Two Proton behaviours shape this. Wine only publishes its clipboard to
        X after it has noticed losing the selection, so each attempt parks a
        throwaway token there first and waits for the text to change - the AHK
        build's `A_Clipboard := ""` for the same reason. And even then the
        export lands on roughly every other attempt (measured against a live
        client: a single cell copied on attempts 1, 3 and 5 and stayed silent
        on 2, 4 and 6), so an attempt that comes back empty is not evidence of
        an empty cell. Retrying is what turns that into a full sweep: 24 of 24
        occupied cells, 23 of them on the second try.
        """
        for _ in range(COPY_ATTEMPTS):
            self.screen.warp(x, y)
            self.sleep(HOVER_DELAY)
            if not self.screen.pointer_settled(x, y):
                # something else is driving the mouse - give it one more go
                # before blaming the cell, and count it either way
                self.disturbed += 1
                self.sleep(0.15)
                continue
            token = f"voyage-import-{self._token_seq}"
            self._token_seq += 1
            if not set_clipboard(token):
                raise MissingDependency(
                    "No clipboard tool found - install wl-clipboard (Wayland) or xclip (X11)."
                )
            self.sleep(CLIP_SETTLE)
            self.screen.send_combo("ctrl+c")
            deadline = time.monotonic() + CLIP_TIMEOUT
            while time.monotonic() < deadline:
                self.pump()
                if not self.running:
                    raise Aborted()
                current = self.screen.read_clipboard(0.5).strip(" \t\r\n")
                if current and current != token:
                    return current
                time.sleep(0.02)
        return None

    # ---- phase 2 ----
    def scan_borders(self) -> str:
        """
        Hybrid border scan: the one-screenshot Alt overview covers most segments
        in seconds; any SUSPECT segment (missing, errored, or a suspiciously tall
        block that smells like two tooltips merged at a cramped resolution) gets
        the slow per-border hover treatment individually. Worst case on an odd
        setup is a slightly slower scan, never silently wrong borders.
        """
        if self.calibration.alt_scan:
            # An overview that reveals almost nothing means the game did not
            # act on the held Alt, not that the borders are unreadable. One
            # more try costs ~2s; the per-border fallback costs ~15.
            blocks = self.scan_borders_alt()
            if sum(1 for text in blocks.values() if "OCR ERROR" not in text) < 8:
                log("alt scan | too few tooltips revealed - one more try")
                self.sleep(0.5)
                blocks = self.scan_borders_alt()
            if blocks:
                suspects = [
                    index + 1
                    for index in range(12)
                    if index not in blocks
                    or "OCR ERROR" in blocks[index]
                    or len(blocks[index].split("\n")) >= 4
                ]
                log(f"alt scan | {len(blocks)} blocks | suspects: {suspects or 'none'}")
                if len(suspects) <= 4:
                    if suspects:
                        self.ui.status(
                            f"Alt scan read {12 - len(suspects)}/12 - hovering the other {len(suspects)}..."
                        )
                        rescans = parse_border_blocks(self.scan_borders_hover(suspects))
                        for index in suspects:
                            if index - 1 in rescans:
                                blocks[index - 1] = rescans[index - 1]
                    final = "".join(
                        add_block(index, blocks[index]) for index in range(12) if index in blocks
                    )
                    save_diag_text("borders", final)
                    return final
                # 5+ suspects: the overview is unreliable here - hover everything
            log("alt overview unusable - full per-border fallback")
            self.ui.status("Alt overview didn't work here - falling back to the per-border scan...")
        result = self.scan_borders_hover()
        save_diag_text("borders", result)
        return result

    def scan_borders_alt(self) -> dict[int, str]:
        """
        Preferred path: the game reveals EVERY border tooltip while Alt is held,
        so one screenshot + one OCR pass covers all 12 (seconds instead of
        15-30s). Tooltip text is assigned to segments by proximity to the
        calibration points. Any failure falls back to the per-border hover scan.
        """
        window = self.screen.find_window(POE_WIN_TITLE)
        if window is None:
            return {}
        win_x, win_y, win_w, win_h = self.screen.window_rect(window)
        points = [(px - win_x, py - win_y) for px, py in self.calibration.border_points()]
        self.ui.status("Reading all 12 borders in one Alt scan...")
        # Park the cursor mid-board so no single tooltip is hover-highlighted,
        # and let it land before pressing Alt - the game needs the pointer
        # settled over the board or the hold reveals nothing at all, which is
        # a silent 13-second detour into the per-border fallback.
        self.screen.warp(win_x + win_w // 2, win_y + win_h // 2)
        self.sleep(POINTER_SETTLE)
        started = time.monotonic()
        self.screen.key_down("alt")
        try:
            self.sleep(ALT_REVEAL_DELAY)
            shot = self.screen.capture(window, win_w, win_h)
        finally:
            self.screen.key_up("alt")
        try:
            shot.save(TEMP_DIR / "voyage-diag-alt.png")
        except OSError:
            pass
        try:
            prepared, scale = prepare(shot)
            lines = self.ocr().line_rects(prepared, scale, PREPARE_PADDING)
            if not lines:
                prepared, scale = normalize(shot)
                lines = self.ocr().line_rects(prepared, scale, PREPARE_PADDING)
            try:
                prepared.save(TEMP_DIR / "voyage-diag-alt-prep.png")
            except OSError:
                pass
        except (OcrError, MissingDependency) as exc:
            log(f"alt scan | helper error after {time.monotonic() - started:.1f}s | {exc}")
            return {}
        if not lines:
            log(f"alt scan | no text after {time.monotonic() - started:.1f}s")
            return {}
        clustered = cluster_lines(lines)
        blocks = [block for block in clustered if plausible_block(block["text"])]
        dropped = len(clustered) - len(blocks)
        assigned = resolve_border_assignment(points, blocks)
        # Tooltips render well outward from their own segment: measured against
        # a correct 12/12 scan, the gap between a segment and its own tooltip
        # ran from 0.5x to 2.3x the spacing between segments. So only flag the
        # gross mismatches - a block picked up from the far side of the board
        # sits many multiples out - and let the hover pass settle those rather
        # than reporting a confident wrong modifier.
        limit = 3.5 * _border_spacing(points)
        result: dict[int, str] = {}
        for index, block_index in enumerate(assigned):
            if block_index is None:
                result[index] = "OCR ERROR: no tooltip found near this border."
                continue
            block = blocks[block_index]
            centre = ((block["x"] + block["r"]) / 2, (block["y"] + block["b"]) / 2)
            distance = math.hypot(centre[0] - points[index][0], centre[1] - points[index][1])
            if distance > limit:
                result[index] = "OCR ERROR: nearest tooltip is too far from this border."
            else:
                result[index] = block["text"]
        log(
            f"alt scan | {len(blocks)} tooltip blocks"
            + (f" ({dropped} noise dropped)" if dropped else "")
            + f" in {time.monotonic() - started:.1f}s"
        )
        return result

    def scan_borders_hover(self, only: list[int] | None = None) -> str:
        """
        The slow, certain path: hover one border at a time so its tooltip is the
        only lavender text on screen, then OCR the whole window.
        """
        log(f"hover scan | {'rescanning ' + str(len(only)) + ' suspect(s)' if only else 'all 12'}")
        window = self.screen.find_window(POE_WIN_TITLE)
        if window is None:
            return ""
        _, _, win_w, win_h = self.screen.window_rect(window)
        result = ""
        for index, point in enumerate(self.calibration.border_points(), start=1):
            if only and index not in only:
                continue
            text = ""
            started = time.monotonic()
            for attempt in range(1, BORDER_OCR_ATTEMPTS + 1):
                self.ui.status(
                    f"Moving to board border {index}/12..."
                    + ("\nRetrying empty OCR scan..." if attempt > 1 else "")
                )
                self.screen.warp(*point)
                self.sleep(BORDER_HOVER_DELAY + (attempt - 1) * 0.2)
                shot = self.screen.capture(window, win_w, win_h)
                try:
                    shot.save(TEMP_DIR / f"voyage-diag-border-{index - 1}.png")
                except OSError:
                    pass
                try:
                    text = self.ocr().read_lines(shot)
                    break
                except OcrError as exc:
                    text = f"OCR ERROR: {exc}"
            elapsed = (time.monotonic() - started) * 1000
            if "OCR ERROR" in text:
                log(f"hover border {index} | {elapsed:.0f}ms | {text.replace(chr(10), ' / ')[:250]}")
            elif elapsed > 8000:
                log(f"hover border {index} | slow: {elapsed:.0f}ms")
            result += add_block(index - 1, text)
        return result

    # ---- phase 3 ----
    def deliver(self, payload: str, copied: int) -> bool:
        """One clipboard write, one switch, one paste."""
        if not set_clipboard(payload):
            self.ui.flash(
                "Couldn't reach a clipboard tool - install wl-clipboard or xclip.", 6000
            )
            return False
        browser = self.screen.find_window(BROWSER_WIN_TITLE)
        if browser is None:
            # A native-Wayland browser is invisible to X, and that is normal on
            # a Wayland desktop - the payload is still on the clipboard.
            self.ui.flash(
                f"Copied {copied} charts. Couldn't find the solver window on X"
                " - switch to the solver tab and press Ctrl+V yourself.",
                9000,
            )
            log("paste | solver window not found on X - payload left on the clipboard")
            return False
        self.screen.activate(browser)
        if not self.screen.wait_active(browser, 2.0):
            self.ui.flash(
                f"Copied {copied} charts but couldn't focus the browser"
                " - switch to the solver tab and press Ctrl+V yourself.",
                9000,
            )
            return False
        self.sleep(ACTIVATE_DELAY)
        self.screen.send_combo("ctrl+v")
        self.sleep(PASTE_DELAY)
        return True

    # ---- entry points ----
    def run_sweep(self) -> None:
        if not self.calibration.grid_calibrated:
            self.ui.alert("Not calibrated yet. Open the Setup wizard first.")
            return
        poe = self.screen.find_window(POE_WIN_TITLE)
        if poe is None:
            self.ui.alert(f"Can't find the PoE window ({POE_WIN_TITLE}).")
            return

        self.running = True
        blob, border_blob = "", ""
        pasted = False
        stats = {"copied": 0, "skipped": 0, "non_chart": 0, "identical": True}
        try:
            self.screen.activate(poe)
            if not self.screen.wait_active(poe, 2.0):
                self.ui.flash("Couldn't focus PoE.", 3000)
                return
            self.sleep(ACTIVATE_DELAY)

            blob, stats = self.copy_charts()
            log(f"sweep phase 1 | copied {stats['copied']} | skipped {stats['skipped']} "
                f"| nonChart {stats['non_chart']} | mouse-disturbed {self.disturbed}")
            save_diag_text("charts", blob)

            warning = self.calibration_warning(stats)
            if warning:
                blob = ""
                log(f"sweep warning | {warning}")

            if self.calibration.board_calibrated:
                self.ui.status(
                    "Reading 12 board borders with Tesseract..."
                    "\nThis can take 15-30 seconds on a 4K screen."
                )
                # Phase 1 has already cost the player a minute of sweeping, so
                # a border scan that dies - missing language data being the
                # likely one - must not take the charts down with it.
                try:
                    border_blob = self.scan_borders()
                except (OcrError, MissingDependency) as exc:
                    log(f"border scan failed | {exc}")
                    self.ui.alert(f"The charts were copied, but the border scan failed:\n\n{exc}")

            if blob or border_blob:
                payload = "\n".join(part for part in (blob, border_blob) if part)
                pasted = self.deliver(payload, stats["copied"])
        except Aborted:
            return
        finally:
            self.running = False
            self.screen.release_modifiers()
            self.ui.status("")

        log(
            f"sweep done | sent {stats['copied']} charts | borders "
            + ("sent" if border_blob else ("FAILED" if self.calibration.board_calibrated else "skipped"))
        )
        self.report(stats, border_blob, warning, pasted)

    def calibration_warning(self, stats: dict) -> str:
        """
        Calibration sanity guards: distinct physical Charts always differ in
        their rolled values, and a sweep that copies NOTHING almost always means
        the keystrokes never reached the game or the grid is over the wrong panel.
        """
        # a hand on the mouse explains a bad sweep better than any calibration
        # theory, so say that first rather than sending the player to the wizard
        if self.disturbed >= 3:
            return (
                f"The mouse was moved during the sweep ({self.disturbed} cells were"
                " pointing somewhere else when the copy fired), so the results are"
                " unreliable. Start it and then keep your hands off until it finishes."
            )
        if stats["copied"] >= 5 and stats["identical"]:
            return (
                "Every grid cell copied the SAME chart, so none were sent - your grid"
                " calibration looks wrong (or PoE's window moved). Re-run the Setup"
                " wizard and set the grid corners again."
            )
        if stats["copied"] == 0:
            if stats["non_chart"] > 0:
                return (
                    f"Copied {stats['non_chart']} item(s) that aren't Charts - the grid corners"
                    " are probably calibrated over the wrong panel. Open the Voyage chart"
                    " panel and re-run the Setup wizard."
                )
            return (
                "Nothing was ever copied - Ctrl+C isn't reaching the game, or the grid"
                " isn't over your charts. Usual causes: the grid corners were set on the"
                " big 3x3 Voyage board instead of the chart INVENTORY squares on the right"
                " (re-run the wizard), controller input mode (switch to mouse+keyboard),"
                " or exclusive Fullscreen (use Windowed)."
                " (If the chart inventory is genuinely empty, ignore this.)"
            )
        return ""

    def report(self, stats: dict, border_blob: str, warning: str, pasted: bool) -> None:
        if warning:
            self.ui.flash(
                warning + (" (The border scans WERE sent.)" if border_blob else ""), 10000
            )
            return
        # deliver() already explained any paste failure; this runs after it and
        # would bury that explanation under a cheerful "Done", leaving the
        # player believing an import happened when the payload is still only on
        # their clipboard. So when nothing was pasted, deliver's message stands.
        if not pasted and (stats["copied"] or border_blob):
            return
        if self.calibration.board_calibrated:
            read = sum(
                1 for text in parse_border_blocks(border_blob).values() if "OCR ERROR" not in text
            )
            border_note = f" + {read} border OCR scans" if read else " (border OCR failed)"
        else:
            border_note = " (borders skipped: run the Setup wizard)"
        page_note = (
            " from 2 pages"
            if self.calibration.pages_calibrated
            else " (2-page chart panel? Rerun the Setup wizard to add the page tabs)"
        )
        self.ui.flash(
            f"Done. Sent {stats['copied']} charts{page_note}{border_note};"
            f" skipped {stats['skipped']} empty/non-chart cells.",
            6000,
        )

    def run_borders_only(self) -> None:
        if not self.calibration.board_calibrated:
            self.ui.alert("The board borders aren't calibrated yet. Open the Setup wizard first.")
            return
        poe = self.screen.find_window(POE_WIN_TITLE)
        if poe is None:
            self.ui.alert(f"Can't find the PoE window ({POE_WIN_TITLE}).")
            return
        self.running = True
        border_blob = ""
        pasted = False
        try:
            self.screen.activate(poe)
            if not self.screen.wait_active(poe, 2.0):
                self.ui.flash("Couldn't focus PoE.", 3000)
                return
            self.sleep(ACTIVATE_DELAY)
            self.ui.status("Reading 12 board borders with Tesseract...")
            border_blob = self.scan_borders()
            if border_blob:
                pasted = self.deliver(border_blob, 0)
        except (OcrError, MissingDependency) as exc:
            log(f"border scan failed | {exc}")
            self.ui.alert(f"The border scan failed:\n\n{exc}")
            return
        except Aborted:
            return
        finally:
            self.running = False
            self.screen.release_modifiers()
            self.ui.status("")
        read = sum(1 for text in parse_border_blocks(border_blob).values() if "OCR ERROR" not in text)
        log(f"borders-only done | {read}/12 read | {'pasted' if pasted else 'left on clipboard'}")
        if not border_blob:
            self.ui.flash("Border OCR failed - see voyage-import.log.", 5000)
        elif pasted:
            self.ui.flash(f"Sent {read} of 12 board borders.", 5000)

    def preview_borders(self) -> None:
        """Visit all 12 border points slowly - no OCR, no clipboard, just a dry run."""
        if not self.calibration.board_calibrated:
            self.ui.alert("The board borders aren't calibrated yet.")
            return
        poe = self.screen.find_window(POE_WIN_TITLE)
        if poe is not None:
            self.screen.activate(poe)
            self.screen.wait_active(poe, 2.0)
        self.running = True
        try:
            for index, point in enumerate(self.calibration.border_points(), start=1):
                self.screen.warp(*point)
                self.ui.status(f"Preview {index}/12 - {BORDER_LABELS[index - 1]}")
                self.sleep(BORDER_PREVIEW_DELAY)
        except Aborted:
            return
        finally:
            self.running = False
            self.ui.status("")
        self.ui.flash("Preview done. Any point that missed its pill? Redo the border step.", 6000)


# ---------------- DIAGNOSTIC BUNDLE ----------------
# One click -> a zip in your home directory you can drag straight into a
# GitHub issue: version + system info, the calibration ini, the activity log,
# the last OCR / chart text, and - only after an explicit yes - the last scan
# screenshots (they show the PoE window, so they're opt-in).
def save_diagnostics(screen: Screen | None, calibration: Calibration, include_shots: bool) -> Path:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    target = Path.home() / f"voyage-import-diagnostics-{stamp}.zip"
    info = [
        f"script version : {SCRIPT_VERSION}",
        f"python         : {sys.version.split()[0]}",
        f"platform       : {platform.platform()}",
        f"session type   : {os.environ.get('XDG_SESSION_TYPE', 'unknown')}"
        f" / {os.environ.get('XDG_CURRENT_DESKTOP', 'unknown')}",
        f"DISPLAY        : {os.environ.get('DISPLAY', '')}",
        f"WAYLAND_DISPLAY: {os.environ.get('WAYLAND_DISPLAY', '')}",
        f"tesseract      : {shutil.which('tesseract') or 'MISSING'}",
        f"grid           : {calibration.tl} -> {calibration.br}",
        f"pages          : {calibration.page1_tab} / {calibration.page2_tab}",
        f"board          : {calibration.border_tl} -> {calibration.border_br}",
        f"exact borders  : {len(calibration.exact_points)}",
    ]
    if screen is not None:
        poe = screen.find_window(POE_WIN_TITLE)
        info.append(f"PoE window     : {screen.window_rect(poe) if poe else 'NOT FOUND'}")
        browser = screen.find_window(BROWSER_WIN_TITLE)
        info.append(f"solver window  : {'found' if browser else 'NOT FOUND on X'}")
    try:
        langs = subprocess.run(
            ["tesseract", "--list-langs"], capture_output=True, text=True, timeout=20
        ).stdout.splitlines()[1:]
        info.append(f"tesseract langs: {' '.join(line.strip() for line in langs)}")
    except (OSError, subprocess.SubprocessError, IndexError):
        info.append("tesseract langs: unavailable")

    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as bundle:
        bundle.writestr("system.txt", "\n".join(info))
        for path in (INI_FILE, LOG_FILE):
            if path.exists():
                bundle.write(path, path.name)
        for path in sorted(TEMP_DIR.glob("voyage-diag-*.txt")):
            bundle.write(path, path.name)
        if include_shots:
            for path in sorted(TEMP_DIR.glob("voyage-diag-*.png")):
                bundle.write(path, path.name)
    log(f"diagnostics written to {target} (screenshots: {include_shots})")
    return target


# ---------------- KEYBINDS ----------------
KEY_DEFS = [
    ("RunSweep", "F9", "Run import (charts + border OCR)"),
    ("BordersOnly", "shift+F9", "Import borders only (OCR, no charts)"),
    ("Abort", "F10", "Abort"),
    ("WizardSet", "F7", "Set the current wizard point (wizard only)"),
]


def load_keys(settings: Settings) -> dict[str, str]:
    return {name: settings.get("keys", name, default) for name, default, _ in KEY_DEFS}


def key_label(spec: str) -> str:
    """Turn 'shift+F9' or the AutoHotkey '+F9' into something a human reads."""
    text = spec.strip()
    parts = []
    ahk = {"^": "Ctrl", "!": "Alt", "+": "Shift"}
    while text and text[0] in ahk:
        parts.append(ahk[text[0]])
        text = text[1:]
    for chunk in re.split(r"[+\-]", text):
        if not chunk:
            continue
        parts.append(chunk.capitalize() if chunk.lower() in ("ctrl", "alt", "shift", "super") else chunk)
    return "+".join(parts) if parts else spec


# ---------------- USER INTERFACE ----------------
# Qt gives the tray icon, the always-on-top wizard and the keybind editor -
# the same furniture the AutoHotkey build has. Without Qt everything still
# works from a terminal, with desktop notifications standing in for the
# on-screen flashes.
def _load_qt():
    for module in ("PyQt6", "PySide6"):
        try:
            widgets = __import__(f"{module}.QtWidgets", fromlist=["QtWidgets"])
            gui = __import__(f"{module}.QtGui", fromlist=["QtGui"])
            core = __import__(f"{module}.QtCore", fromlist=["QtCore"])
            return widgets, gui, core
        except ImportError:
            continue
    return None


class Ui:
    """Headless base: prints to the terminal and, if available, notifies."""

    def __init__(self):
        self.app = None
        self._last_status = ""

    def pump(self) -> None:
        pass

    def status(self, text: str) -> None:
        if text and text != self._last_status:
            self._last_status = text
            print(text.replace("\n", " | "), flush=True)

    def flash(self, text: str, ms: int = 1400) -> None:
        print(f"\n>>> {text}\n", flush=True)
        self.notify(text)

    def alert(self, text: str) -> None:
        print(f"\n!!! {text}\n", flush=True)
        self.notify(text)

    def notify(self, text: str) -> None:
        if shutil.which("notify-send"):
            try:
                subprocess.Popen(
                    ["notify-send", "-a", "Voyage Importer", "Voyage Importer", text],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
            except OSError:
                pass

    def confirm(self, text: str) -> bool:
        try:
            return input(f"{text} [y/N] ").strip().lower().startswith("y")
        except EOFError:
            return False

    def ask_int(self, text: str, current: int) -> int | None:
        try:
            raw = input(f"{text} (current {current}): ").strip()
        except EOFError:
            return None
        try:
            return int(raw)
        except ValueError:
            return None


class QtUi(Ui):
    def __init__(self, app_state: "AppState"):
        super().__init__()
        # Run the UI on X11, not Wayland. PoE is an Xwayland client, so a
        # native-Wayland overlay can never stack above it - and Wayland also
        # refuses to map a parentless popup at all, which is what an
        # always-on-top status window looks like to it. Same display server as
        # the game is both the only thing that stacks and the only thing that
        # maps. Must be set before the QApplication exists.
        os.environ.setdefault("QT_QPA_PLATFORM", "xcb")
        toolkit = _load_qt()
        if toolkit is None:
            raise MissingDependency("Qt is not installed.")
        widgets, gui, core = toolkit
        self.widgets, self.gui, self.core = widgets, gui, core
        self.state = app_state
        self.app = widgets.QApplication.instance() or widgets.QApplication(sys.argv)
        self.app.setQuitOnLastWindowClosed(False)
        self.toast = self._build_toast()
        self.wizard: QtWizard | None = None
        self.tray = self._build_tray()

    # ---- chrome ----
    def _icon(self):
        gui, core = self.gui, self.core
        pixmap = gui.QPixmap(64, 64)
        pixmap.fill(gui.QColor(0, 0, 0, 0))
        painter = gui.QPainter(pixmap)
        painter.setRenderHint(gui.QPainter.RenderHint.Antialiasing)
        painter.setBrush(gui.QColor("#1d1a14"))
        painter.setPen(gui.QPen(gui.QColor("#c9a227"), 5))
        painter.drawRoundedRect(core.QRectF(5, 5, 54, 54), 10, 10)
        painter.setPen(gui.QPen(gui.QColor("#e7d7ab"), 6))
        for offset in (20, 32, 44):
            painter.drawLine(16, offset, 48, offset)
        painter.end()
        return gui.QIcon(pixmap)

    def _build_toast(self):
        widgets, gui, core = self.widgets, self.gui, self.core
        label = widgets.QLabel()
        # Tool, not ToolTip: a ToolTip is a popup, and a parentless popup is
        # unmappable on Wayland and unmanaged on X. Tool is a real toplevel the
        # window manager will honour WindowStaysOnTopHint for.
        label.setWindowFlags(
            core.Qt.WindowType.Tool
            | core.Qt.WindowType.FramelessWindowHint
            | core.Qt.WindowType.WindowStaysOnTopHint
            | core.Qt.WindowType.WindowDoesNotAcceptFocus
        )
        label.setStyleSheet(
            "background:#16130e; color:#e7d7ab; border:1px solid #c9a227;"
            "padding:10px 14px; font-size:12pt;"
        )
        label.setWordWrap(True)
        label.setMaximumWidth(760)
        self._toast_timer = core.QTimer()
        self._toast_timer.setSingleShot(True)
        self._toast_timer.timeout.connect(label.hide)
        return label

    def _build_tray(self):
        widgets = self.widgets
        tray = widgets.QSystemTrayIcon(self._icon())
        tray.setToolTip("Allflame Voyage importer")
        menu = widgets.QMenu()
        menu.addAction("Run import (charts + borders)", self.state.run_sweep)
        menu.addAction("Import borders only", self.state.run_borders_only)
        menu.addSeparator()
        menu.addAction("Setup wizard...", self.state.open_wizard)
        menu.addAction("Keybinds...", self.open_keybinds)
        menu.addAction("Preview border aim", self.state.preview_borders)
        menu.addSeparator()
        menu.addAction("Save diagnostics...", self.state.save_diagnostics)
        menu.addAction("Quit", self.state.quit)
        tray.setContextMenu(menu)
        tray.activated.connect(lambda reason: self.open_keybinds()
                               if reason == widgets.QSystemTrayIcon.ActivationReason.DoubleClick
                               else None)
        tray.show()
        return tray

    # ---- Ui contract ----
    def pump(self) -> None:
        self.app.processEvents()

    def status(self, text: str) -> None:
        if not text:
            self.toast.hide()
            return
        self._show_toast(text, 0)

    def flash(self, text: str, ms: int = 1400) -> None:
        self._show_toast(text, ms)
        log(f"flash | {text}")

    def alert(self, text: str) -> None:
        self.widgets.QMessageBox.information(None, "Voyage Importer", text)

    def confirm(self, text: str) -> bool:
        buttons = self.widgets.QMessageBox.StandardButton
        answer = self.widgets.QMessageBox.question(
            None, "Voyage Importer", text, buttons.Yes | buttons.No
        )
        return answer == buttons.Yes

    def ask_int(self, text: str, current: int) -> int | None:
        value, ok = self.widgets.QInputDialog.getInt(None, "Voyage Importer", text, current, 0, 20)
        return value if ok else None

    def _show_toast(self, text: str, ms: int) -> None:
        screen = self.app.primaryScreen().availableGeometry()
        self.toast.setText(text)
        self.toast.adjustSize()
        self.toast.move(
            screen.left() + (screen.width() - self.toast.width()) // 2,
            screen.top() + 60,
        )
        self.toast.show()
        self._toast_timer.stop()
        if ms:
            self._toast_timer.start(ms)
        self.app.processEvents()

    # ---- keybind editor ----
    def open_keybinds(self) -> None:
        widgets, core = self.widgets, self.core
        dialog = widgets.QDialog()
        dialog.setWindowTitle("Voyage Importer - Keybinds")
        layout = widgets.QFormLayout(dialog)
        note = widgets.QLabel(
            "Type a key name the way X calls it: F9, F10, shift+F9, ctrl+F4.\n"
            "These are grabbed from the X server, so PoE never sees them."
        )
        note.setWordWrap(True)
        layout.addRow(note)
        fields = {}
        for name, _, description in KEY_DEFS:
            field = widgets.QLineEdit(self.state.keys[name])
            fields[name] = field
            layout.addRow(description, field)
        buttons = widgets.QDialogButtonBox(
            widgets.QDialogButtonBox.StandardButton.Save
            | widgets.QDialogButtonBox.StandardButton.Cancel
        )
        layout.addRow(buttons)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        if dialog.exec() != widgets.QDialog.DialogCode.Accepted:
            return
        for name, field in fields.items():
            spec = field.text().strip()
            if not spec:
                continue
            try:
                self.state.screen.parse_hotkey(spec)
            except ValueError as exc:
                self.alert(f"'{spec}' isn't a key this X server knows ({exc}). Left it unchanged.")
                continue
            self.state.keys[name] = spec
            self.state.settings.set("keys", name, spec)
        self.state.apply_keybinds()
        self.flash("Keybinds saved.", 2500)


# ---------------- SETUP WIZARD ----------------
# The same one-key flow as the AutoHotkey wizard: hover what it asks for and
# press the calibration key. It auto-advances when a step is satisfied.
WIZARD_STEPS = [
    {
        "id": "welcome", "wait": "", "title": "Welcome aboard!",
        "body": (
            "This one-time setup teaches the importer where things sit on YOUR screen."
            " It takes about a minute.\n\nBefore we start:\n"
            "  - Path of Exile in Windowed or Windowed Fullscreen\n"
            "  - The Voyage board open, chart panel visible, not scrolled\n"
            "  - The solver site open in your browser (click the page once)\n\n"
            "This window stays on top - drag it anywhere out of the way."
        ),
    },
    {
        "id": "grid-tl", "wait": "GridTL", "title": "Chart grid - corner 1 of 2",
        "body": (
            "In PoE, hover your mouse over the CENTRE of the TOP-LEFT chart in the chart"
            " INVENTORY (the small chart squares on the right side of the Voyage screen"
            " - NOT the big 3x3 board in the middle).\n\nThen press {set} (keep the mouse still)."
        ),
    },
    {
        "id": "grid-br", "wait": "GridBR", "title": "Chart grid - corner 2 of 2",
        "body": (
            "Now hover the CENTRE of the BOTTOM-RIGHT cell of the chart grid - the far"
            " corner of the 6-wide grid, even if that slot is empty.\n\nThen press {set}."
        ),
    },
    {
        "id": "page-tab-1", "wait": "PageTab1", "title": "Chart pages - Page 1 tab",
        "body": (
            "The chart panel now has TWO pages. The sweep clicks between them"
            " automatically.\n\nHover the PAGE 1 tab button and press {set}.\n\n"
            "(No page tabs on your panel? Click Skip - the sweep just does one page.)"
        ),
    },
    {
        "id": "page-tab-2", "wait": "PageTab2", "title": "Chart pages - Page 2 tab",
        "body": "Now hover the PAGE 2 tab button and press {set}.",
    },
    {
        "id": "sweep-skip", "wait": "EmptySkip", "title": "Sweep speed - blank rows",
        "body": (
            "Charts usually pack from the top, so after enough fully blank rows the sweep"
            " skips the rest of the page instead of waiting on every empty slot.\n\n"
            "Press {set} to change it - set 0 if you keep charts parked at the bottom of"
            " a page. Or click Skip to keep it."
        ),
    },
    {
        "id": "border-exact", "wait": "ExactDone", "title": "Board borders - all 12 points",
        "body": (
            "Now teach it exactly where each of the 12 border modifiers sits.\n\n"
            "Recording starts automatically.\n\n"
            "Hover the modifier named below and press {set}."
            " The script names each of the 12 in turn."
        ),
    },
    {
        "id": "preview", "wait": "BorderPreview", "title": "Optional: preview the aim",
        "body": (
            "Press {set} to watch the mouse visit all 12 border points slowly - no OCR,"
            " no clipboard, just a dry run.\n\nIf a point misses its pill, redo the border"
            " step.\n\nOr just click Skip."
        ),
    },
    {
        "id": "done", "wait": "", "title": "You're set!",
        "body": (
            "Daily use:\n"
            "  - {run}  =  full import (charts + border OCR)\n"
            "  - {borders}  =  rescan just the 12 borders\n"
            "  - {abort}  =  abort anything\n\n"
            "Tray icon -> Keybinds... to rebind any of these.\n"
            "Tray icon -> Setup wizard... to run this again."
        ),
    },
]


class Wizard:
    """Calibration state machine, shared by the Qt window and the terminal flow."""

    def __init__(self, state: "AppState"):
        self.state = state
        self.index = 0
        self.exact_next = 0
        self.active = True

    def step(self) -> dict:
        return WIZARD_STEPS[self.index]

    def body(self) -> str:
        keys = self.state.keys
        return self.step()["body"].format(
            set=key_label(keys["WizardSet"]),
            run=key_label(keys["RunSweep"]),
            borders=key_label(keys["BordersOnly"]),
            abort=key_label(keys["Abort"]),
        )

    def status(self) -> str:
        """Live feedback under the instructions - what is set, what is still missing."""
        calibration = self.state.calibration
        step = self.step()["id"]
        if step == "grid-tl":
            return f"Top-left set to {calibration.tl}" if any(calibration.tl) else "Not set yet."
        if step == "grid-br":
            return f"Bottom-right set to {calibration.br}" if any(calibration.br) else "Not set yet."
        if step == "page-tab-1":
            return f"Page 1 tab at {calibration.page1_tab}" if any(calibration.page1_tab) else "Not set yet."
        if step == "page-tab-2":
            return f"Page 2 tab at {calibration.page2_tab}" if any(calibration.page2_tab) else "Not set yet."
        if step == "sweep-skip":
            rows = calibration.empty_skip_rows
            return f"Skip after {rows} blank row{'' if rows == 1 else 's'}" + (
                " (never skip)" if rows == 0 else ""
            )
        if step == "border-exact":
            if calibration.exact_borders_calibrated and self.exact_next == 0:
                return "All 12 recorded. Press Next, or press the key again to redo them."
            return (
                f"Hover: {BORDER_LABELS[self.exact_next]}   "
                f"({self.exact_next + 1}/12)"
            )
        if step == "preview":
            return "Optional."
        return ""

    def move(self, delta: int) -> None:
        target = self.index + delta
        if target < 0 or target >= len(WIZARD_STEPS):
            return
        self.index = target
        if self.step()["id"] == "border-exact":
            self.exact_next = 0

    def set_pressed(self) -> None:
        """One key does every wizard 'set': what it sets depends on the current step."""
        state = self.state
        settings = state.settings
        step = self.step()["id"]
        pointer = state.screen.root.query_pointer()
        x, y = pointer.root_x, pointer.root_y
        if step == "grid-tl":
            settings.set("grid", "TLx", x)
            settings.set("grid", "TLy", y)
        elif step == "grid-br":
            settings.set("grid", "BRx", x)
            settings.set("grid", "BRy", y)
        elif step == "page-tab-1":
            settings.set("pages", "Tab1X", x)
            settings.set("pages", "Tab1Y", y)
        elif step == "page-tab-2":
            settings.set("pages", "Tab2X", x)
            settings.set("pages", "Tab2Y", y)
        elif step == "sweep-skip":
            value = state.ui.ask_int("Skip the rest of a page after how many blank rows?",
                                     state.calibration.empty_skip_rows)
            if value is None:
                return
            settings.set("sweep", "EmptySkipRows", max(0, value))
        elif step == "border-exact":
            if self.exact_next == 0:
                state.calibration.clear_exact_borders()
            settings.set("board-exact", f"Point{self.exact_next + 1}X", x)
            settings.set("board-exact", f"Point{self.exact_next + 1}Y", y)
            self.exact_next += 1
            state.calibration.reload()
            if self.exact_next >= 12:
                self.exact_next = 0
                log(f"wizard | 12 exact border points recorded")
                state.calibration.reload()
                self.move(1)
                return
            return
        elif step == "preview":
            state.calibration.reload()
            state.importer.preview_borders()
            return
        else:
            return
        state.calibration.reload()
        self.move(1)

    def finish(self, completed: bool) -> None:
        self.active = False
        self.state.settings.set("wizard", "Seen", 1)
        self.state.calibration.reload()
        self.state.apply_keybinds()
        log(f"wizard closed | completed {completed}")


class QtWizard:
    """Always-on-top overlay that renders the Wizard state machine."""

    def __init__(self, ui: QtUi, wizard: Wizard):
        widgets, gui, core = ui.widgets, ui.gui, ui.core
        self.ui = ui
        self.wizard = wizard
        self.window = widgets.QWidget()
        self.window.setWindowTitle("Voyage Importer - Setup")
        self.window.setWindowFlags(core.Qt.WindowType.WindowStaysOnTopHint)
        self.window.setStyleSheet("background:#16130e; color:#d8cbb0;")
        layout = widgets.QVBoxLayout(self.window)

        self.progress = widgets.QLabel()
        self.progress.setStyleSheet("color:#9a8f76;")
        self.title = widgets.QLabel()
        self.title.setStyleSheet("color:#e7d7ab; font-size:15pt; font-weight:bold;")
        self.body = widgets.QLabel()
        self.body.setWordWrap(True)
        self.body.setMinimumHeight(190)
        self.body.setAlignment(core.Qt.AlignmentFlag.AlignTop)
        self.hint = widgets.QLabel()
        self.hint.setWordWrap(True)
        self.hint.setStyleSheet("color:#7fd98f;")
        for widget in (self.progress, self.title, self.body, self.hint):
            layout.addWidget(widget)

        buttons = widgets.QHBoxLayout()
        self.back = widgets.QPushButton("Back")
        self.next = widgets.QPushButton("Next")
        self.skip = widgets.QPushButton("Skip")
        close = widgets.QPushButton("Close")
        for button in (self.back, self.next, self.skip, close):
            buttons.addWidget(button)
        layout.addLayout(buttons)
        self.back.clicked.connect(lambda: self.step(-1))
        self.next.clicked.connect(self.advance)
        self.skip.clicked.connect(lambda: self.step(1))
        close.clicked.connect(self.close)

        self.window.resize(520, 430)
        self.window.move(40, 40)
        self.render()
        self.window.show()

    def step(self, delta: int) -> None:
        self.wizard.move(delta)
        self.render()

    def advance(self) -> None:
        """Next doubles as Finish on the last step - one handler, no rebinding."""
        if self.wizard.index == len(WIZARD_STEPS) - 1:
            self.finish()
        else:
            self.step(1)

    def close(self) -> None:
        self.wizard.finish(False)
        self.window.close()

    def render(self) -> None:
        total = len(WIZARD_STEPS)
        self.progress.setText(f"Step {self.wizard.index + 1} of {total}")
        self.title.setText(self.wizard.step()["title"])
        self.body.setText(self.wizard.body())
        self.hint.setText(self.wizard.status())
        self.back.setEnabled(self.wizard.index > 0)
        last = self.wizard.index == total - 1
        self.next.setText("Finish" if last else "Next")
        self.skip.setVisible(bool(self.wizard.step()["wait"]) and not last)

    def finish(self) -> None:
        self.wizard.finish(True)
        self.window.close()


def run_terminal_wizard(state: "AppState") -> None:
    """The no-Qt path: same steps, printed, driven by the same calibration hotkey."""
    wizard = Wizard(state)
    state.wizard = wizard
    state.apply_keybinds()
    last_render = None
    print("\n=== Voyage Importer setup ===")
    print("Hover the target in PoE and press "
          f"{key_label(state.keys['WizardSet'])}. Ctrl+C here to close the wizard.\n")
    try:
        while wizard.active:
            marker = (wizard.index, wizard.exact_next, wizard.status())
            if marker != last_render:
                last_render = marker
                step = wizard.step()
                print(f"\n--- Step {wizard.index + 1}/{len(WIZARD_STEPS)}: {step['title']} ---")
                print(wizard.body())
                status = wizard.status()
                if status:
                    print(f"  > {status}")
                if not step["wait"]:
                    if wizard.index == len(WIZARD_STEPS) - 1:
                        wizard.finish(True)
                        break
                    wizard.move(1)
                    continue
            state.pump()
            time.sleep(0.03)
    except KeyboardInterrupt:
        wizard.finish(False)
    state.wizard = None
    state.apply_keybinds()
    print("\nWizard closed.\n")


# ---------------- APPLICATION ----------------
class AppState:
    def __init__(self, use_gui: bool = True):
        self.settings = Settings()
        self.calibration = Calibration(self.settings)
        self.keys = load_keys(self.settings)
        self.screen = Screen()
        self.wizard: Wizard | None = None
        self.qt_wizard: QtWizard | None = None
        self.alive = True
        self.ui: Ui = QtUi(self) if (use_gui and _load_qt()) else Ui()
        self.importer = Importer(self.screen, self.calibration, self.ui)
        self.apply_keybinds()

    # ---- hotkeys ----
    def apply_keybinds(self) -> None:
        """The calibration key exists only while the wizard is open - day to day
        the script holds just Run / Borders-only / Abort."""
        self.screen.ungrab_all()
        for name in ("RunSweep", "BordersOnly", "Abort", "WizardSet"):
            if name == "WizardSet" and (self.wizard is None or not self.wizard.active):
                continue
            spec = self.keys[name]
            try:
                keycode, modmask = self.screen.parse_hotkey(spec)
            except ValueError as exc:
                log(f"keybind {name} '{spec}' rejected | {exc}")
                continue
            try:
                self.screen.grab_hotkey(keycode, modmask, name)
            except Exception as exc:  # noqa: BLE001 - another app may hold the grab
                log(f"keybind {name} '{spec}' could not be grabbed | {exc}")
                self.ui.flash(
                    f"Couldn't grab {key_label(spec)} - another app already owns it."
                    " Pick a different key in Keybinds...",
                    6000,
                )

    def dispatch(self, action: str) -> None:
        if action == "RunSweep":
            self.run_sweep()
        elif action == "BordersOnly":
            self.run_borders_only()
        elif action == "Abort":
            self.importer.abort()
        elif action == "WizardSet" and self.wizard is not None:
            self.wizard.set_pressed()
            if self.qt_wizard is not None:
                self.qt_wizard.render()

    # ---- actions ----
    def run_sweep(self) -> None:
        if self.importer.running:
            return
        self.calibration.reload()
        try:
            self.importer.run_sweep()
        except MissingDependency as exc:
            self.ui.alert(str(exc))

    def run_borders_only(self) -> None:
        if self.importer.running:
            return
        self.calibration.reload()
        try:
            self.importer.run_borders_only()
        except MissingDependency as exc:
            self.ui.alert(str(exc))

    def preview_borders(self) -> None:
        if self.importer.running:
            return
        self.calibration.reload()
        self.importer.preview_borders()

    def open_wizard(self) -> None:
        if isinstance(self.ui, QtUi):
            if self.qt_wizard is not None and self.qt_wizard.window.isVisible():
                self.qt_wizard.window.raise_()
                return
            self.wizard = Wizard(self)
            self.qt_wizard = QtWizard(self.ui, self.wizard)
            self.apply_keybinds()
        else:
            run_terminal_wizard(self)

    def save_diagnostics(self) -> None:
        include = self.ui.confirm(
            "Include the last scan screenshots? They show your PoE window."
        )
        target = save_diagnostics(self.screen, self.calibration, include)
        self.ui.alert(f"Diagnostics written to\n{target}")

    def quit(self) -> None:
        self.alive = False

    # ---- main loop ----
    def pump(self) -> None:
        """One loop drives Qt, the X hotkeys and our clipboard duties."""
        self.ui.pump()
        if self.qt_wizard is not None and self.wizard is not None and not self.wizard.active:
            self.qt_wizard = None
            self.apply_keybinds()
        while self.screen.display.pending_events():
            self.screen.handle_event(self.screen.display.next_event())
        for action in self.screen.take_hotkeys():
            self.dispatch(action)

    def run(self) -> None:
        keys = ", ".join(
            f"{key_label(self.keys[name])} {description.lower()}"
            for name, _, description in KEY_DEFS[:3]
        )
        print(f"Voyage importer {SCRIPT_VERSION} running. {keys}.")
        if not isinstance(self.ui, QtUi):
            print("(No Qt found - running headless. Ctrl+C to quit.)")
        try:
            while self.alive:
                self.pump()
                time.sleep(0.02)
        except KeyboardInterrupt:
            pass
        finally:
            self.screen.ungrab_all()
            self.screen.release_modifiers()


# ---------------- SELF TEST ----------------
def self_test() -> int:
    """Offline checks for the parts that don't need PoE, X or a screenshot."""
    failures = []

    def check(name: str, condition: bool) -> None:
        print(f"  {'ok  ' if condition else 'FAIL'}  {name}")
        if not condition:
            failures.append(name)

    print("border block round-trip")
    blob = add_block(0, "Rare Monsters") + add_block(11, "Extra Scarab")
    parsed = parse_border_blocks(blob)
    check("two blocks parsed", set(parsed) == {0, 11})
    check("text preserved", parsed[0] == "Rare Monsters")

    print("line clustering")
    lines = [
        {"text": "Rare", "x": 10, "y": 10, "r": 60, "b": 24},
        {"text": "Monsters", "x": 12, "y": 26, "r": 70, "b": 40},
        {"text": "Far away", "x": 400, "y": 300, "r": 470, "b": 314},
    ]
    blocks = cluster_lines(lines)
    check("two tooltips", len(blocks) == 2)
    check("stacked lines joined", blocks[0]["text"] == "Rare\nMonsters")

    print("noise blocks are rejected before assignment")
    check("a lone glyph is not a tooltip", not plausible_block("#"))
    check("two short words are not a tooltip", not plausible_block("L:83 L:83"))
    check("a real modifier survives", plausible_block(
        "32% increased Pack Size in adjacent Areas"))
    check("a wrapped modifier survives", plausible_block(
        "Rare Monsters in adjacent Areas drop Dead Man's\nSulphur"))
    # the reported failure: a stray "#" claimed TOP-left and displaced its real
    # tooltip onto LEFT-top. Dropping the noise leaves the corner pair correct.
    corner = [(100.0, 0.0), (0.0, 100.0)]
    with_noise = [
        {"text": "#", "x": 95, "y": -5, "r": 105, "b": 5},
        {"text": "32% increased Pack Size in adjacent Areas", "x": 90, "y": -10, "r": 190, "b": 10},
    ]
    kept = [block for block in with_noise if plausible_block(block["text"])]
    check("noise dropped", len(kept) == 1)
    check("real tooltip keeps its own corner",
          resolve_border_assignment(corner, kept)[0] == 0)

    print("global border assignment (2-opt beats greedy)")
    # two points whose individually-nearest block is the other's - greedy alone
    # swaps them, the 2-opt pass must put them back.
    points = [(0.0, 0.0), (100.0, 0.0)]
    swapped = [
        {"x": 90, "y": -5, "r": 110, "b": 5},   # belongs to point 1
        {"x": -10, "y": -5, "r": 10, "b": 5},   # belongs to point 0
    ]
    check("assignment is a permutation", sorted(
        value for value in resolve_border_assignment(points, swapped) if value is not None
    ) == [0, 1])
    check("nearest block wins", resolve_border_assignment(points, swapped) == [1, 0])

    print("calibration geometry")
    settings = Settings(Path(tempfile.mkdtemp()) / "voyage-import.ini")
    for section, key, value in (
        ("grid", "TLx", 100), ("grid", "TLy", 200),
        ("grid", "BRx", 600), ("grid", "BRy", 700),
        ("board", "TopLeftX", 30), ("board", "TopY", 30),
        ("board", "BottomRightX", 330), ("board", "BottomY", 330),
    ):
        settings.set(section, key, value)
    calibration = Calibration(settings)
    check("grid calibrated", calibration.grid_calibrated)
    check("top-left cell", calibration.cell_pos(0, 0) == (100, 200))
    check("bottom-right cell", calibration.cell_pos(GRID_ROWS - 1, GRID_COLS - 1) == (600, 700))
    points = calibration.border_points()
    check("12 border points", len(points) == 12)
    check("top-middle centred", points[1] == (180, 30))
    check("right-middle on the edge", points[4] == (330, 180))

    print("a failed sweep must not lie about what happened")

    class _StubScreen:
        def find_window(self, title):
            return object()

        def activate(self, window):
            pass

        def wait_active(self, window, timeout=2.0):
            return True

        def release_modifiers(self):
            pass

    class _RecordingUi(Ui):
        def __init__(self):
            super().__init__()
            self.messages: list[str] = []

        def flash(self, text: str, ms: int = 1400) -> None:
            self.messages.append(text)

        def alert(self, text: str) -> None:
            self.messages.append(text)

        def status(self, text: str) -> None:
            pass

    def _sweep(scan, deliver):
        ui = _RecordingUi()
        importer = Importer(_StubScreen(), calibration, ui)  # type: ignore[arg-type]
        importer.sleep = lambda seconds: None  # type: ignore[assignment]
        importer.pump = lambda: None  # type: ignore[assignment]
        importer.copy_charts = lambda: (  # type: ignore[assignment]
            "Item Class: Chart",
            {"copied": 98, "skipped": 0, "non_chart": 0, "identical": False},
        )
        importer.scan_borders = scan  # type: ignore[assignment]
        sent: list[int] = []
        importer.deliver = lambda payload, copied: (  # type: ignore[assignment]
            sent.append(len(payload)) or deliver
        )
        importer.run_sweep()
        return sent, ui.messages

    def _boom():
        raise MissingDependency("Tesseract has no 'eng' language data.")

    # a border scan that dies must not discard a minute of chart copying
    sent, messages = _sweep(_boom, True)
    check("charts survive a failed border scan", bool(sent))
    check("the failure is explained", any("border scan failed" in m for m in messages))

    # deliver() explains a paste failure; a later "Done" would bury it and
    # leave the player believing an import happened
    _, messages = _sweep(lambda: add_block(0, "32% increased Pack Size in adjacent Areas"), False)
    check("no cheerful Done over a failed paste", not any("Done." in m for m in messages))

    twelve = "".join(add_block(i, "32% increased Pack Size in adjacent Areas") for i in range(12))
    _, messages = _sweep(lambda: twelve, True)
    check("a good sweep reports success", any("Done." in m for m in messages))
    check("border count is counted, not assumed",
          any("12 border OCR scans" in m for m in messages))

    one_good = add_block(0, "32% increased Pack Size in adjacent Areas") + add_block(
        1, "OCR ERROR: no tooltip found near this border.")
    _, messages = _sweep(lambda: one_good, True)
    check("errored borders are not counted as read",
          any("1 border OCR scans" in m for m in messages))

    print("hotkey label parsing")
    check("AHK shift form", key_label("+F9") == "Shift+F9")
    check("linux form", key_label("shift+F9") == "Shift+F9")

    print("lavender mask")
    try:
        Image, _, _ = _import_pillow()
        source = Image.new("RGB", (40, 20), (30, 28, 26))
        for x in range(5, 35):
            source.putpixel((x, 10), (170, 168, 235))  # lavender modifier text
            source.putpixel((x, 4), (250, 250, 250))   # white UI text that must go
        masked, scale = prepare(source)
        colours = masked.getcolors()
        check("mask is bilevel", set(value for _, value in colours) <= {0, 255})
        black = sum(count for count, value in colours if value == 0)
        check("lavender kept", black > 0)
        check("white UI text dropped", black <= 30 * round(scale) ** 2 + 4 * 30)
        check("padded", masked.width == round(40 * scale) + 2 * PREPARE_PADDING)
    except MissingDependency as exc:
        check(f"Pillow available ({exc})", False)

    print()
    if failures:
        print(f"{len(failures)} check(s) FAILED: {', '.join(failures)}")
        return 1
    print("all checks passed")
    return 0


# ---------------- ENTRY POINT ----------------
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Bulk-import Voyage charts and board borders into the Allflame solver.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--wizard", action="store_true", help="open the calibration wizard and exit")
    parser.add_argument("--run", action="store_true", help="run one import sweep and exit")
    parser.add_argument("--borders", action="store_true", help="scan the 12 borders only and exit")
    parser.add_argument("--preview", action="store_true", help="dry-run the border aim and exit")
    parser.add_argument("--diagnostics", action="store_true", help="write a diagnostic zip and exit")
    parser.add_argument("--ocr-file", metavar="IMAGE", help="developer smoke test: OCR one image")
    parser.add_argument("--lang", default="", help="Tesseract language (default eng, Korean client kor)")
    parser.add_argument("--no-gui", action="store_true", help="never use Qt, even if it is installed")
    parser.add_argument("--self-test", action="store_true", help="run the offline checks and exit")
    parser.add_argument("--version", action="version", version=SCRIPT_VERSION)
    args = parser.parse_args(argv)

    if args.self_test:
        return self_test()

    if args.ocr_file:
        Image, _, _ = _import_pillow()
        ocr = Ocr(args.lang)
        print(ocr.read_lines(Image.open(args.ocr_file)))
        return 0

    state = AppState(use_gui=not args.no_gui)
    if args.lang:
        state.settings.set("sweep", "Lang", args.lang)
        state.calibration.reload()

    if args.diagnostics:
        print(save_diagnostics(state.screen, state.calibration, include_shots=False))
        return 0
    if args.wizard:
        state.open_wizard()
        if isinstance(state.ui, QtUi):
            while state.wizard is not None and state.wizard.active:
                state.pump()
                time.sleep(0.02)
        return 0
    if args.run:
        state.run_sweep()
        return 0
    if args.borders:
        state.run_borders_only()
        return 0
    if args.preview:
        state.preview_borders()
        return 0

    # The wizard must be seen once - even with calibration already in the ini.
    if not state.settings.get_int("wizard", "Seen"):
        state.open_wizard()
    state.run()
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except MissingDependency as exc:
        print(f"\nvoyage-import: {exc}\n", file=sys.stderr)
        sys.exit(2)
