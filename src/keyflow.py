"""
KeyFlow v3.0 · by CrazyMan
━━━━━━━━━━━━━━━━━━━━━━━━
  Windows keyboard hook engine
  Adaptive directional-key auto-reverse
  Obsidian · Neon UI
━━━━━━━━━━━━━━━━━━━━━━━━
        crafted by CrazyMan
"""
import ctypes
import hashlib
import math
import os
import queue
import random
import sys
import threading
import time
import tkinter as tk
from ctypes import POINTER, Union, sizeof
from ctypes.wintypes import (DWORD, LONG, ULONG, USHORT, WORD,
                              WPARAM, LPARAM, UINT)
LRESULT = ctypes.c_longlong
from tkinter import messagebox

# ── Windows API constants ─────────────────────────────────
INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_SCANCODE = 0x0008

# ── Application config ────────────────────────────────────
class C:
    APP_TITLE = "KeyFlow v3.0 · by CrazyMan"
    WINDOW_SIZE = "560x660"
    TITLE_BAR_H = 36
    DELAY_MIN, DELAY_MAX, DELAY_DEFAULT = 20, 200, 50
    DELAY_CLAMP_MIN, DELAY_CLAMP_MAX = 0.02, 0.20
    WHEEL_SUPPRESS_DURATION = 1.5
    AXIS_COOLDOWN = 0.25
    AXIS_DECAY_RATE = 0.5
    AXIS_DECAY_MIN = 0.125
    RT_DEBOUNCE = 0.030          # Rapid-trigger debounce window
    MIN_KEY_HOLD = 0.045         # Minimum hold duration to trigger
    RT_INTERRUPT_GRACE = 0.060   # Interrupt grace period
    STRAFE_WINDOW = 0.200        # Rapid-alternation detection window
    STRAFE_HOLD_FRAC = 0.25      # Delay fraction during rapid alternation
    STRAFE_RESET = 0.400         # Exit rapid-alternation mode timeout
    HOLD_SCALE_MIN = 0.40        # Short-press delay scale
    HOLD_SCALE_MAX = 1.60        # Long-press delay scale
    HOLD_REF_MS = 100.0          # Reference hold duration (ms)
    IDLE_SLEEP = 0.01

    # ── Obsidian · Neon color scheme ──
    BG_DEEP      = "#040408"
    BG_TITLEBAR  = "#080812"
    BG_CARD      = "#0c0c18"
    BG_INPUT     = "#141428"
    BG_SLIDER_TRACK = "#1a1a30"

    ACCENT_CYAN    = "#00e5ff"
    ACCENT_CYAN_DIM  = "#006678"
    ACCENT_PURPLE  = "#b44dff"
    ACCENT_GREEN   = "#00ff88"
    ACCENT_GREEN_DIM = "#005533"
    ACCENT_RED     = "#ff3366"
    ACCENT_RED_DIM   = "#551122"
    ACCENT_AMBER   = "#ffb347"
    ACCENT_AMBER_DIM = "#554000"

    TEXT_PRIME  = "#e8e8f0"
    TEXT_DIM    = "#8888a0"
    TEXT_MUTED  = "#555570"
    BORDER      = "#1e1e38"
    BORDER_GLOW = "#2a2a4a"

    F_TITLE    = ("Microsoft YaHei UI", 14, "bold")
    F_TITLE_SM = ("Microsoft YaHei UI", 10, "bold")
    F_SUBTITLE = ("Microsoft YaHei UI", 9)
    F_SECTION  = ("Microsoft YaHei UI", 10, "bold")
    F_STATUS   = ("Microsoft YaHei UI", 11, "bold")
    F_BODY     = ("Microsoft YaHei UI", 10)
    F_BUTTON   = ("Microsoft YaHei UI", 12, "bold")
    F_MONO     = ("Cascadia Code", 11, "bold")
    F_MONO_BOLD = ("Cascadia Code", 14, "bold")
    F_MONO_SM  = ("Cascadia Code", 7)


# ── Windows API structures ────────────────────────────────
class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", WORD), ("wScan", WORD), ("dwFlags", DWORD),
        ("time", DWORD), ("dwExtraInfo", ctypes.POINTER(ULONG)),
    ]

class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", LONG), ("dy", LONG), ("mouseData", DWORD),
        ("dwFlags", DWORD), ("time", DWORD),
        ("dwExtraInfo", ctypes.POINTER(ULONG)),
    ]

class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", DWORD), ("wParamL", WORD), ("wParamH", WORD)]

class INPUT_UNION(Union):
    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT), ("hi", HARDWAREINPUT)]

class INPUT(ctypes.Structure):
    _pack_ = 1
    _fields_ = [("type", DWORD), ("union", INPUT_UNION)]


# ── Application state ─────────────────────────────────────
class AppState:
    __slots__ = (
        "is_active", "f8_disabled", "delay_ms",
        "key_w", "key_s", "key_a", "key_d",
        "key_space", "key_shift", "key_ctrl", "key_alt",
        "var_main", "var_f8", "var_suppress", "var_wheel", "var_keys",
        "label_delay", "btn_start", "btn_stop",
        "_wheel_suppress", "_executing", "_exec_lock",
        "_ignore_synthetic", "_physical_press", "_synthetic_held",
        "_tap_gen", "_kb_stop_event",
        "_axis_last_trigger", "_axis_decay", "_axis_lock",
        "_key_press_time", "_rt_suppress_until", "_strafe_start",
        "_last_any_trigger", "_strafe_active",
        "_trigger_queue",
    )
    def __init__(self):
        self.is_active = False
        self.f8_disabled = False
        self.delay_ms = C.DELAY_DEFAULT
        self.key_w = self.key_s = self.key_a = self.key_d = False
        self.key_space = self.key_shift = self.key_ctrl = self.key_alt = False
        self._wheel_suppress = False
        self._executing: set[str] = set()
        self._exec_lock = threading.Lock()
        self._ignore_synthetic: set[str] = set()
        self._physical_press: dict[str, bool] = {"w": False, "a": False, "s": False, "d": False}
        self._synthetic_held: dict[str, bool] = {}
        self._tap_gen: dict[str, int] = {"w": 0, "a": 0, "s": 0, "d": 0}
        self._axis_last_trigger: dict[str, float] = {}
        self._axis_decay: dict[str, float] = {}
        self._axis_lock = threading.Lock()
        self._key_press_time: dict[str, float] = {"w": 0, "a": 0, "s": 0, "d": 0}
        self._rt_suppress_until: dict[str, float] = {"w": 0, "a": 0, "s": 0, "d": 0}
        self._strafe_start: dict[str, float] = {"w": 0, "a": 0, "s": 0, "d": 0}
        self._last_any_trigger: float = 0
        self._strafe_active: bool = False
        self._trigger_queue: queue.SimpleQueue = queue.SimpleQueue()
        self._kb_stop_event = threading.Event()
        self.var_main: tk.StringVar | None = None
        self.var_f8: tk.StringVar | None = None
        self.var_suppress: tk.StringVar | None = None
        self.var_wheel: tk.StringVar | None = None
        self.var_keys: tk.StringVar | None = None
        self.label_delay: tk.Label | None = None
        self.btn_start: tk.Button | None = None
        self.btn_stop: tk.Button | None = None

    @property
    def movement_held(self) -> bool:
        return self.key_w or self.key_s or self.key_a or self.key_d
    @property
    def modifier_held(self) -> bool:
        return self.key_space or self.key_shift or self.key_ctrl or self.key_alt
    @property
    def suppressed(self) -> bool:
        return self.movement_held or self.modifier_held or self._wheel_suppress

    def suppress_text(self) -> str:
        if self.modifier_held:
            p = []
            if self.key_space: p.append("Space")
            if self.key_shift: p.append("Shift")
            if self.key_ctrl: p.append("Ctrl")
            if self.key_alt: p.append("Alt")
            return f"Modifier({'+'.join(p)})"
        if self.movement_held: return "Key Held"
        if self._wheel_suppress: return "Wheel"
        return "None"

    def keys_display(self) -> str:
        def c(b, t, f=" "): return t if b else f
        return (f"W[{c(self.key_w,'W')}]  A[{c(self.key_a,'A')}]  "
                f"S[{c(self.key_s,'S')}]  D[{c(self.key_d,'D')}]  "
                f"SPC[{c(self.key_space,'.',' ')}]  "
                f"SHF[{c(self.key_shift,'.',' ')}]  "
                f"CTL[{c(self.key_ctrl,'.',' ')}]  "
                f"ALT[{c(self.key_alt,'.',' ')}]")

    @property
    def wheel_suppressed(self) -> bool: return self._wheel_suppress
    @wheel_suppressed.setter
    def wheel_suppressed(self, v: bool): self._wheel_suppress = v
    def is_executing(self, target_key: str) -> bool:
        with self._exec_lock:
            return target_key in self._executing

    def mark_executing(self, target_key: str) -> bool:
        with self._exec_lock:
            if target_key in self._executing:
                return False
            self._executing.add(target_key)
            return True

    def unmark_executing(self, target_key: str):
        with self._exec_lock:
            self._executing.discard(target_key)


# ── Key sender ─────────────────────────────────────────────
class KeySender:
    """Send key events via keyboard library, with physical-key conflict detection"""

    _KEY_VK = {"w": 0x57, "s": 0x53, "a": 0x41, "d": 0x44}

    def __init__(self, state: AppState):
        self._s = state
        self._user32 = ctypes.windll.user32
        self._user32.SendInput.argtypes = [UINT, POINTER(INPUT), ctypes.c_int]
        self._user32.SendInput.restype = UINT
        self._inp = INPUT()
        self._inp.type = INPUT_KEYBOARD
        self._inp.union.ki.wScan = 0
        self._inp.union.ki.time = 0
        self._inp.union.ki.dwExtraInfo = None

    def quick_tap(self, key: str, hold: float):
        """
        Press and release a key with physical-key conflict detection.
        If the user physically presses the key during the hold,
        skip the release to avoid canceling real input.
        Uses generation counters to prevent stale taps from conflicting.
        """
        import keyboard
        s = self._s

        s._tap_gen[key] += 1
        my_gen = s._tap_gen[key]

        jitter = random.uniform(-0.005, 0.005)
        actual_hold = max(0.001, hold + jitter)

        s._physical_press[key] = False
        s._ignore_synthetic.add(key)
        keyboard.press(key)
        s._synthetic_held[key] = True
        time.sleep(0.005)
        s._ignore_synthetic.discard(key)

        remainder = max(0, actual_hold - 0.005)
        time.sleep(remainder)

        if s._tap_gen[key] != my_gen:
            return
        if s._physical_press[key]:
            s._synthetic_held[key] = False
            return

        s._ignore_synthetic.add(key)
        keyboard.release(key)
        time.sleep(0.005)
        s._ignore_synthetic.discard(key)
        s._synthetic_held[key] = False


# ── Auto-reverse processor ─────────────────────────────────
class QuickStopProcessor:
    OPPOSITE = {"w": "s", "s": "w", "a": "d", "d": "a"}
    AXIS = {"a": "ad", "d": "ad", "w": "ws", "s": "ws"}

    def __init__(self, state: AppState, keysender: KeySender):
        self._s = state
        self._ks = keysender

    def _compute_delay(self, released: str) -> float:
        """Compute delay with axis bounce decay + rapid-alternation detection + hold-duration scaling."""
        s = self._s
        base = min(max(s.delay_ms / 1000.0, C.DELAY_CLAMP_MIN), C.DELAY_CLAMP_MAX)
        axis = self.AXIS[released]
        now = time.monotonic()

        # ── Hold-duration scaling: longer hold → stronger reverse ──
        hold_ms = (now - s._key_press_time.get(released, now)) * 1000.0
        hold_scale = C.HOLD_SCALE_MIN + (C.HOLD_SCALE_MAX - C.HOLD_SCALE_MIN) * min(1.0, max(0.0, (hold_ms - C.HOLD_REF_MS) / 400.0))

        with s._axis_lock:
            # ── Cross-axis rapid-alternation detection ──
            cross_elapsed = now - s._last_any_trigger
            if cross_elapsed < C.STRAFE_WINDOW:
                s._strafe_active = True
            elif cross_elapsed > C.STRAFE_RESET:
                s._strafe_active = False
            s._last_any_trigger = now

            if s._strafe_active:
                s._axis_decay[axis] = 1.0
                s._axis_last_trigger[axis] = now
                return base * C.STRAFE_HOLD_FRAC * hold_scale

            # ── Same-axis bounce decay ──
            elapsed = now - s._axis_last_trigger.get(axis, 0.0)
            if elapsed < C.AXIS_COOLDOWN:
                cur = s._axis_decay.get(axis, 1.0)
                s._axis_decay[axis] = max(C.AXIS_DECAY_MIN, cur * C.AXIS_DECAY_RATE)
            else:
                s._axis_decay[axis] = 1.0
            s._axis_last_trigger[axis] = now
            decay = s._axis_decay[axis]

        return base * decay * hold_scale

    def handle(self, released: str):
        s = self._s
        if s.f8_disabled or not s.is_active:
            return
        target = self.OPPOSITE[released]
        if getattr(s, f"key_{target}") and not s._synthetic_held.get(target, False):
            return
        if getattr(s, f"key_{released}"):
            return
        if s.modifier_held or s.wheel_suppressed:
            return

        if s._synthetic_held.get(target, False):
            import keyboard
            s._tap_gen[target] += 1
            s._ignore_synthetic.add(target)
            keyboard.release(target)
            s._synthetic_held[target] = False
            with s._exec_lock:
                s._executing.discard(target)
            time.sleep(0.005)
            s._ignore_synthetic.discard(target)

        if not s.mark_executing(target):
            return

        delay = self._compute_delay(released)
        try:
            s._strafe_start[target] = time.monotonic()
            self._ks.quick_tap(target, delay)
        finally:
            s.unmark_executing(target)


# ── Utility functions ──────────────────────────────────────
def _hex_to_rgb(hex_color: str):
    h = hex_color.lstrip("#")
    return tuple(int(h[i:i+2], 16) for i in (0, 2, 4))

def _interp_rgb(c1, c2, t: float):
    """Linear interpolation between two RGB tuples, t in [0,1]"""
    return tuple(int(a + (b - a) * t) for a, b in zip(c1, c2))

def _rgb_hex(rgb) -> str:
    return "#{:02x}{:02x}{:02x}".format(*rgb)

def _lerp_color(hex1, hex2, t: float) -> str:
    return _rgb_hex(_interp_rgb(_hex_to_rgb(hex1), _hex_to_rgb(hex2), max(0, min(1, t))))


# ══════════════════════════════════════════════════════════════
#  Main application — Obsidian · Neon UI
# ══════════════════════════════════════════════════════════════
class KeyFlowApp:
    """KeyFlow v3.0 · by CrazyMan"""

    def __init__(self, root: tk.Tk):
        self.root = root
        self.state = AppState()
        self.keysender = KeySender(self.state)
        self.processor = QuickStopProcessor(self.state, self.keysender)

        # UI state
        self._canvases: dict[str, tk.Canvas] = {}
        self._canvas_ids: dict[str, int] = {}
        self._breath_phase = 0.0
        self._breath_anim_id: str | None = None
        self._toggle_hover = False
        self._btn_hover: dict[str, bool] = {}
        self._btn_press: dict[str, bool] = {}
        self._slider_dragging = False
        self._slider_hover = False
        self._drag_x = 0
        self._drag_y = 0

        self._setup_window()
        self._build_title_bar()
        self._build_body()
        self._start_breath_anim()
        try:
            self._register_hotkeys()
        except Exception:
            pass

    # ────── Window ─────────────────────────────────────────
    def _setup_window(self):
        root = self.root
        root.overrideredirect(True)
        root.configure(bg=C.BG_DEEP)
        root.resizable(False, False)

        w, h = 560, 660
        sw = root.winfo_screenwidth()
        sh = root.winfo_screenheight()
        x = (sw - w) // 2
        y = (sh - h) // 2
        root.geometry(f"{w}x{h}+{x}+{y}")

        root.update_idletasks()
        self._fix_taskbar()
        self._apply_rounded_corners()

    def _fix_taskbar(self):
        """Re-register frameless window in the taskbar for Alt+Tab visibility"""
        try:
            GWL_EXSTYLE = -20
            WS_EX_APPWINDOW = 0x00040000
            WS_EX_TOOLWINDOW = 0x00000080
            hwnd = ctypes.windll.user32.GetParent(self.root.winfo_id())
            style = ctypes.windll.user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            style = style | WS_EX_APPWINDOW
            style = style & ~WS_EX_TOOLWINDOW
            ctypes.windll.user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style)
            ctypes.windll.user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, 0x0002 | 0x0001)
        except Exception:
            pass

    def _apply_rounded_corners(self):
        """Win11 DWM rounded corners + dark mode"""
        try:
            hwnd = ctypes.windll.user32.GetParent(self.root.winfo_id())
            DWMWA_USE_IMMERSIVE_DARK_MODE = 20
            DWMWA_WINDOW_CORNER_PREFERENCE = 33
            DWMWCP_ROUND = 3
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                ctypes.wintypes.HWND(hwnd),
                DWMWA_WINDOW_CORNER_PREFERENCE,
                ctypes.byref(ctypes.c_int(DWMWCP_ROUND)),
                ctypes.sizeof(ctypes.c_int))
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                ctypes.wintypes.HWND(hwnd),
                DWMWA_USE_IMMERSIVE_DARK_MODE,
                ctypes.byref(ctypes.c_int(1)),
                ctypes.sizeof(ctypes.c_int))
        except Exception:
            pass

    def _on_drag_start(self, event):
        self._drag_x = event.x_root - self.root.winfo_x()
        self._drag_y = event.y_root - self.root.winfo_y()

    def _on_drag_move(self, event):
        if self._btn_press.get("close") or self._btn_press.get("min"):
            return
        self.root.geometry(f"+{event.x_root - self._drag_x}+{event.y_root - self._drag_y}")

    def _close_app(self):
        self._stop()
        self.root.destroy()

    # ────── Title bar ──────────────────────────────────────
    def _build_title_bar(self):
        bar = tk.Frame(self.root, bg=C.BG_TITLEBAR, height=C.TITLE_BAR_H,
                       cursor="fleur")
        bar.pack(fill="x")
        bar.pack_propagate(False)

        for w in (bar,):
            w.bind("<Button-1>", self._on_drag_start)
            w.bind("<B1-Motion>", self._on_drag_move)

        left = tk.Frame(bar, bg=C.BG_TITLEBAR)
        left.pack(side="left", padx=(14, 0))
        tk.Label(left, text="◆", font=("Segoe UI", 10),
                 fg=C.ACCENT_CYAN, bg=C.BG_TITLEBAR).pack(side="left", pady=10)
        tk.Label(left, text=" KeyFlow", font=C.F_TITLE_SM,
                 fg=C.TEXT_PRIME, bg=C.BG_TITLEBAR).pack(side="left", pady=10)
        tk.Label(left, text=" v3.0", font=("Microsoft YaHei UI", 8),
                 fg=C.ACCENT_PURPLE, bg=C.BG_TITLEBAR).pack(side="left", pady=10)

        right = tk.Frame(bar, bg=C.BG_TITLEBAR)
        right.pack(side="right", padx=2)

        min_c = tk.Canvas(right, width=36, height=32, bg=C.BG_TITLEBAR,
                          highlightthickness=0, cursor="hand2")
        min_c.pack(side="left", padx=(0, 2))
        min_c.bind("<Enter>", lambda e: self._title_btn_hover("min", True))
        min_c.bind("<Leave>", lambda e: self._title_btn_hover("min", False))
        min_c.bind("<Button-1>", lambda e: self._title_btn_press("min"))
        self._canvases["min"] = min_c
        self._draw_title_btn("min", False, False)

        close_c = tk.Canvas(right, width=40, height=32, bg=C.BG_TITLEBAR,
                            highlightthickness=0, cursor="hand2")
        close_c.pack(side="left")
        close_c.bind("<Enter>", lambda e: self._title_btn_hover("close", True))
        close_c.bind("<Leave>", lambda e: self._title_btn_hover("close", False))
        close_c.bind("<Button-1>", lambda e: self._title_btn_press("close"))
        self._canvases["close"] = close_c
        self._draw_title_btn("close", False, False)

        self.root.bind("<ButtonRelease-1>", self._on_global_release)

        sep = tk.Frame(self.root, height=1, bg=C.ACCENT_CYAN_DIM)
        sep.pack(fill="x")

    def _draw_title_btn(self, kind: str, hover: bool, pressed: bool):
        c = self._canvases.get(kind)
        if not c: return
        c.delete("all")
        w, h = 36 if kind == "min" else 40, 32
        if kind == "close" and pressed:
            bg = C.ACCENT_RED
            fg = "#ffffff"
        elif kind == "close" and hover:
            bg = C.ACCENT_RED_DIM
            fg = C.ACCENT_RED
        elif hover:
            bg = C.BG_INPUT
            fg = C.TEXT_PRIME
        else:
            bg = C.BG_TITLEBAR
            fg = C.TEXT_DIM

        c.configure(bg=bg)
        ch = "─" if kind == "min" else "✕"
        font_size = 11 if kind == "min" else 12
        c.create_text(w // 2, h // 2, text=ch,
                      font=("Segoe UI", font_size), fill=fg,
                      anchor="center")

    def _on_global_release(self, event):
        for kind in ("min", "close"):
            if self._btn_press.get(kind):
                self._title_btn_release(kind)
                return

    def _title_btn_hover(self, kind: str, enter: bool):
        self._btn_hover[kind] = enter
        self._draw_title_btn(kind, enter, self._btn_press.get(kind, False))

    def _title_btn_press(self, kind: str):
        self._btn_press[kind] = True
        self._draw_title_btn(kind, self._btn_hover.get(kind, False), True)

    def _title_btn_release(self, kind: str):
        self._btn_press[kind] = False
        self._draw_title_btn(kind, self._btn_hover.get(kind, False), False)
        if kind == "close":
            self._close_app()
        elif kind == "min":
            self.root.iconify()

    # ────── Layout ─────────────────────────────────────────
    def _build_body(self):
        body = tk.Frame(self.root, bg=C.BG_DEEP)
        body.pack(fill="both", expand=True, padx=18, pady=(14, 10))

        self._build_status_card(body)
        self._build_keys_card(body)
        self._build_delay_card(body)
        self._build_control_card(body)
        self._build_info_card(body)
        self._build_footer(body)

    def _card_frame(self, parent, **kw) -> tk.Frame:
        f = tk.Frame(parent, bg=C.BG_CARD, highlightthickness=1,
                     highlightbackground=C.BORDER)
        f.pack(fill="x", pady=5, **kw)
        return f

    def _card_header(self, parent, text: str, accent: str):
        hf = tk.Frame(parent, bg=C.BG_CARD, height=28)
        hf.pack(fill="x")
        hf.pack_propagate(False)
        tk.Frame(hf, bg=accent, width=3).pack(side="left", fill="y", padx=(12, 8))
        tk.Label(hf, text=text, font=C.F_SECTION, fg=C.TEXT_PRIME,
                 bg=C.BG_CARD).pack(side="left", pady=4)
        return hf

    # ────── Status card ────────────────────────────────────
    def _build_status_card(self, parent):
        card = self._card_frame(parent)
        self._card_header(card, "System Status", C.ACCENT_CYAN)

        inner = tk.Frame(card, bg=C.BG_CARD)
        inner.pack(fill="x", padx=16, pady=(6, 12))

        left = tk.Frame(inner, bg=C.BG_CARD)
        left.pack(side="left")

        breath_row = tk.Frame(left, bg=C.BG_CARD)
        breath_row.pack(anchor="w")
        breath_c = tk.Canvas(breath_row, width=22, height=22, bg=C.BG_CARD,
                             highlightthickness=0)
        breath_c.pack(side="left", padx=(0, 8))
        self._canvases["breath"] = breath_c

        self.state.var_main = tk.StringVar(value=" Stopped — Press F9 to start")
        tk.Label(breath_row, textvariable=self.state.var_main, font=C.F_STATUS,
                 fg=C.TEXT_PRIME, bg=C.BG_CARD).pack(side="left")

        mid = tk.Frame(inner, bg=C.BG_CARD)
        mid.pack(side="left", padx=(20, 0))

        self.state.var_suppress = tk.StringVar(value="Suppress None")
        self._suppress_chip = tk.Frame(mid, bg=C.BG_CARD)
        self._suppress_chip.pack()
        self._suppress_chip_c = tk.Canvas(mid, width=110, height=22, bg=C.BG_CARD,
                                          highlightthickness=0)
        self._suppress_chip_c.pack()

        right = tk.Frame(inner, bg=C.BG_CARD)
        right.pack(side="right")
        self.state.var_f8 = tk.StringVar(value="F8 ON")
        tk.Label(right, textvariable=self.state.var_f8, font=C.F_SUBTITLE,
                 fg=C.ACCENT_GREEN, bg=C.BG_CARD, width=8, anchor="e").pack(side="top")

        self.state.var_wheel = tk.StringVar(value="Wheel ON")
        tk.Label(right, textvariable=self.state.var_wheel, font=C.F_SUBTITLE,
                 fg=C.ACCENT_GREEN, bg=C.BG_CARD, width=8, anchor="e").pack(side="top")

    # ────── Key indicators card ────────────────────────────
    def _build_keys_card(self, parent):
        card = self._card_frame(parent)
        self._card_header(card, "Key Monitor", C.ACCENT_PURPLE)

        keys_c = tk.Canvas(card, width=500, height=82, bg=C.BG_CARD,
                           highlightthickness=0)
        keys_c.pack(padx=16, pady=(6, 12))
        self._canvases["keys"] = keys_c
        self._draw_key_indicators()

    def _draw_key_indicators(self):
        c = self._canvases.get("keys")
        if not c: return
        c.delete("all")
        s = self.state

        keys_data = [
            ("W", "w", 110, 22, s.key_w),
            ("A", "a", 55, 42, s.key_a),
            ("S", "s", 110, 42, s.key_s),
            ("D", "d", 165, 42, s.key_d),
        ]
        for label, k, cx, cy, pressed in keys_data:
            self._draw_key_circle(c, cx, cy, 18, label, pressed)

        mods_data = [
            ("SPC", s.key_space, 260, 22),
            ("SHF", s.key_shift, 320, 22),
            ("CTL", s.key_ctrl, 260, 42),
            ("ALT", s.key_alt, 320, 42),
        ]
        for label, pressed, mx, my in mods_data:
            self._draw_mod_chip(c, mx, my, label, pressed)

    def _draw_key_circle(self, c: tk.Canvas, cx, cy, r, label, pressed):
        if pressed:
            glow_r = r + 6
            c.create_oval(cx - glow_r, cy - glow_r, cx + glow_r, cy + glow_r,
                          fill="", outline=C.ACCENT_CYAN, width=2,
                          stipple="gray25")
            c.create_oval(cx - r, cy - r, cx + r, cy + r,
                          fill=C.ACCENT_CYAN, outline=C.ACCENT_CYAN)
            c.create_text(cx, cy, text=label, font=C.F_MONO,
                          fill=C.BG_DEEP, anchor="center")
        else:
            c.create_oval(cx - r, cy - r, cx + r, cy + r,
                          fill=C.BG_INPUT, outline=C.BORDER, width=2)
            c.create_text(cx, cy, text=label, font=C.F_MONO,
                          fill=C.TEXT_MUTED, anchor="center")

    def _draw_mod_chip(self, c: tk.Canvas, x, y, label, pressed):
        w_chip, h_chip = 42, 14
        rx = 7
        if pressed:
            fill_color = C.ACCENT_CYAN
            text_color = C.BG_DEEP
        else:
            fill_color = C.BG_INPUT
            text_color = C.TEXT_MUTED

        c.create_oval(x, y, x + rx * 2, y + h_chip,
                      fill=fill_color, outline="")
        c.create_oval(x + w_chip - rx * 2, y, x + w_chip, y + h_chip,
                      fill=fill_color, outline="")
        c.create_rectangle(x + rx, y, x + w_chip - rx, y + h_chip,
                           fill=fill_color, outline="")
        c.create_text(x + w_chip // 2, y + h_chip // 2, text=label,
                      font=C.F_MONO_SM, fill=text_color, anchor="center")

    # ────── Delay slider card ──────────────────────────────
    def _build_delay_card(self, parent):
        card = self._card_frame(parent)
        self._card_header(card, "Response Delay", C.ACCENT_AMBER)

        inner = tk.Frame(card, bg=C.BG_CARD)
        inner.pack(fill="x", padx=16, pady=(8, 12))

        slider_c = tk.Canvas(inner, width=420, height=44, bg=C.BG_CARD,
                             highlightthickness=0, cursor="hand2")
        slider_c.pack(side="left")
        slider_c.bind("<Button-1>", self._on_slider_click)
        slider_c.bind("<B1-Motion>", self._on_slider_drag)
        slider_c.bind("<ButtonRelease-1>", self._on_slider_release)
        slider_c.bind("<Enter>", lambda e: setattr(self, "_slider_hover", True))
        slider_c.bind("<Leave>", lambda e: (setattr(self, "_slider_hover", False),
                                            setattr(self, "_slider_dragging", False)))
        self._canvases["slider"] = slider_c

        self.state.label_delay = tk.Label(inner, text=f"{self.state.delay_ms}ms",
                                          width=5, font=C.F_MONO_BOLD,
                                          fg=C.ACCENT_AMBER, bg=C.BG_CARD)
        self.state.label_delay.pack(side="left", padx=(10, 6))

        range_row = tk.Frame(card, bg=C.BG_CARD)
        range_row.pack(fill="x", padx=20, pady=(0, 8))
        tk.Label(range_row, text="20ms Fast", font=C.F_SUBTITLE,
                 fg=C.TEXT_MUTED, bg=C.BG_CARD).pack(side="left")
        tk.Label(range_row, text="200ms Strong", font=C.F_SUBTITLE,
                 fg=C.TEXT_MUTED, bg=C.BG_CARD).pack(side="right")

        self._draw_slider(self.state.delay_ms)

    def _draw_slider(self, value_ms: int):
        c = self._canvases.get("slider")
        if not c: return
        c.delete("all")
        w = 420
        h = 44
        margin = 14
        track_y = h // 2
        track_w = w - margin * 2

        c.create_rectangle(margin, track_y - 2, margin + track_w, track_y + 2,
                           fill=C.BG_SLIDER_TRACK, outline="", tags="track")

        frac = (value_ms - C.DELAY_MIN) / (C.DELAY_MAX - C.DELAY_MIN)
        fill_end = margin + int(track_w * frac)

        segs = 20
        for i in range(segs):
            seg_start = margin + int(track_w * i / segs)
            seg_end = margin + int(track_w * (i + 1) / segs)
            if seg_start >= fill_end:
                break
            seg_end = min(seg_end, fill_end)
            t_val = (i + 0.5) / segs
            clr = _lerp_color(C.ACCENT_GREEN, C.ACCENT_AMBER, t_val)
            c.create_rectangle(seg_start, track_y - 2, seg_end, track_y + 2,
                               fill=clr, outline="")

        handle_x = fill_end
        handle_r = 9 if self._slider_hover or self._slider_dragging else 7
        c.create_oval(handle_x - handle_r, track_y - handle_r,
                      handle_x + handle_r, track_y + handle_r,
                      fill=C.ACCENT_AMBER if self._slider_dragging else (
                          C.ACCENT_CYAN if self._slider_hover else C.TEXT_PRIME),
                      outline=C.BG_CARD, width=2, tags="handle")
        c.create_oval(handle_x - handle_r - 4, track_y - handle_r - 4,
                      handle_x + handle_r + 4, track_y + handle_r + 4,
                      fill="", outline=C.ACCENT_CYAN, width=1,
                      stipple="gray50", tags="glow")

    def _slider_from_x(self, c: tk.Canvas, click_x) -> int:
        w = 420
        margin = 14
        track_w = w - margin * 2
        frac = max(0, min(1, (click_x - margin) / track_w))
        val = C.DELAY_MIN + int(frac * (C.DELAY_MAX - C.DELAY_MIN))
        return max(C.DELAY_MIN, min(C.DELAY_MAX, val))

    def _on_slider_click(self, event):
        self._slider_dragging = True
        val = self._slider_from_x(event.widget, event.x)
        self.state.delay_ms = val
        self.state.label_delay.config(text=f"{val}ms")
        self._draw_slider(val)

    def _on_slider_drag(self, event):
        if not self._slider_dragging:
            return
        val = self._slider_from_x(event.widget, event.x)
        self.state.delay_ms = val
        self.state.label_delay.config(text=f"{val}ms")
        self._draw_slider(val)

    def _on_slider_release(self, event):
        self._slider_dragging = False
        self._draw_slider(self.state.delay_ms)

    # ────── Control buttons card ───────────────────────────
    def _build_control_card(self, parent):
        card = self._card_frame(parent)
        self._card_header(card, "Control", C.ACCENT_GREEN)

        inner = tk.Frame(card, bg=C.BG_CARD)
        inner.pack(pady=(10, 14), padx=16, fill="x")

        btn_w, btn_h = 210, 44
        start_c = tk.Canvas(inner, width=btn_w, height=btn_h, bg=C.BG_CARD,
                            highlightthickness=0, cursor="hand2")
        start_c.pack(side="left", padx=(0, 8))
        start_c.bind("<Enter>", lambda e: self._btn_hover_enter("start"))
        start_c.bind("<Leave>", lambda e: self._btn_hover_enter("start", False))
        start_c.bind("<Button-1>", lambda e: self._btn_press_down("start"))
        start_c.bind("<ButtonRelease-1>", lambda e: self._btn_click("start"))
        self._canvases["btn_start"] = start_c

        stop_c = tk.Canvas(inner, width=btn_w, height=btn_h, bg=C.BG_CARD,
                           highlightthickness=0, cursor="hand2")
        stop_c.pack(side="right")
        stop_c.bind("<Enter>", lambda e: self._btn_hover_enter("stop"))
        stop_c.bind("<Leave>", lambda e: self._btn_hover_enter("stop", False))
        stop_c.bind("<Button-1>", lambda e: self._btn_press_down("stop"))
        stop_c.bind("<ButtonRelease-1>", lambda e: self._btn_click("stop"))
        self._canvases["btn_stop"] = stop_c

        self._draw_buttons()

    def _draw_buttons(self):
        s = self.state
        self._draw_single_btn("btn_start", "▶  START  (F9)",
                              C.ACCENT_GREEN, C.ACCENT_GREEN_DIM,
                              active=s.is_active)
        self._draw_single_btn("btn_stop", "■  STOP  (F9)",
                              C.ACCENT_RED, C.ACCENT_RED_DIM,
                              active=not s.is_active)

    def _draw_single_btn(self, canvas_key, text, accent, accent_dim, active):
        c = self._canvases.get(canvas_key)
        if not c: return
        c.delete("all")
        w, h = 210, 44
        r = 10

        hover = self._btn_hover.get(canvas_key, False)
        pressed = self._btn_press.get(canvas_key, False)

        if not active:
            bg = C.BG_INPUT
            fg = C.TEXT_MUTED
            border = C.BORDER
        elif pressed:
            bg = accent_dim
            fg = C.BG_DEEP
            border = accent
        elif hover:
            bg = _lerp_color(accent_dim, "#000000", 0.3)
            fg = accent
            border = accent
        else:
            bg = "#000000"
            fg = accent
            border = accent_dim

        c.create_oval(0, 0, r * 2, r * 2, fill=bg, outline="", tags="bg")
        c.create_oval(w - r * 2, 0, w, r * 2, fill=bg, outline="", tags="bg")
        c.create_oval(0, h - r * 2, r * 2, h, fill=bg, outline="", tags="bg")
        c.create_oval(w - r * 2, h - r * 2, w, h, fill=bg, outline="", tags="bg")
        c.create_rectangle(r, 0, w - r, h, fill=bg, outline="", tags="bg")
        c.create_rectangle(0, r, w, h - r, fill=bg, outline="", tags="bg")

        c.create_oval(1, 1, r * 2 - 1, r * 2 - 1, fill="", outline=border, width=1, tags="border")
        c.create_oval(w - r * 2 + 1, 1, w - 1, r * 2 - 1, fill="", outline=border, width=1, tags="border")
        c.create_oval(1, h - r * 2 + 1, r * 2 - 1, h - 1, fill="", outline=border, width=1, tags="border")
        c.create_oval(w - r * 2 + 1, h - r * 2 + 1, w - 1, h - 1, fill="", outline=border, width=1, tags="border")
        c.create_line(r, 1, w - r, 1, fill=border, tags="border")
        c.create_line(r, h - 1, w - r, h - 1, fill=border, tags="border")
        c.create_line(1, r, 1, h - r, fill=border, tags="border")
        c.create_line(w - 1, r, w - 1, h - r, fill=border, tags="border")

        y_offset = 1 if pressed else 0
        c.create_text(w // 2, h // 2 + y_offset, text=text,
                      font=C.F_BUTTON, fill=fg, anchor="center")

    def _btn_hover_enter(self, kind: str, enter: bool = True):
        self._btn_hover[kind] = enter
        self._draw_buttons()

    def _btn_press_down(self, kind: str):
        self._btn_press[kind] = True
        self._draw_buttons()

    def _btn_click(self, kind: str):
        self._btn_press[kind] = False
        self._draw_buttons()
        if kind == "start" and not self.state.is_active:
            self._start()
        elif kind == "stop" and self.state.is_active:
            self._stop()

    # ────── Info card ──────────────────────────────────────
    def _build_info_card(self, parent):
        card = self._card_frame(parent)
        self._card_header(card, "Quick Guide", C.ACCENT_PURPLE)

        inner = tk.Frame(card, bg=C.BG_CARD)
        inner.pack(fill="x", padx=16, pady=(6, 10))

        tips = [
            ("▸", "Release W/A/S/D → auto-press opposite direction key"),
            ("▸", "Hold movement / Space / Shift / Ctrl → suppress trigger"),
            ("▸", "F8 toggle  |  F9 start/stop  |  Scroll up → suppress"),
        ]
        for icon, txt in tips:
            row = tk.Frame(inner, bg=C.BG_CARD)
            row.pack(anchor="w", pady=3)
            tk.Label(row, text=f"  {icon}  ", font=("Microsoft YaHei UI", 9),
                     fg=C.ACCENT_GREEN, bg=C.BG_CARD).pack(side="left")
            tk.Label(row, text=txt, font=("Microsoft YaHei UI", 10),
                     fg=C.TEXT_PRIME, bg=C.BG_CARD).pack(side="left")

    # ────── Footer ─────────────────────────────────────────
    def _build_footer(self, parent):
        uid = hashlib.md5((os.getlogin() + sys.platform).encode()).hexdigest()[:6]
        footer = tk.Frame(self.root, bg=C.BG_DEEP, height=26)
        footer.pack(side="bottom", fill="x", pady=(0, 6))
        footer.pack_propagate(False)
        tk.Label(footer, text=f"(c) 2026 CrazyMan  ·  v3.0  ·  ID:{uid}",
                 font=C.F_MONO_SM, fg=C.TEXT_MUTED, bg=C.BG_DEEP).pack()

    # ────── Breath animation ───────────────────────────────
    def _start_breath_anim(self):
        self._breath_anim_tick()

    def _breath_anim_tick(self):
        self._breath_phase += 0.05
        if self._breath_phase > 2 * math.pi:
            self._breath_phase -= 2 * math.pi

        c = self._canvases.get("breath")
        if c:
            c.delete("all")
            cx, cy = 11, 11
            active = self.state.is_active

            if active:
                brightness = 0.4 + 0.6 * (math.sin(self._breath_phase) + 1) / 2
                glow_r = 9
                glow_color = _lerp_color(C.BG_DEEP, C.ACCENT_GREEN, brightness * 0.3)
                c.create_oval(cx - glow_r, cy - glow_r, cx + glow_r, cy + glow_r,
                              fill=glow_color, outline="")
                r = 5
                core_color = _lerp_color(C.ACCENT_GREEN_DIM, C.ACCENT_GREEN, brightness)
                c.create_oval(cx - r, cy - r, cx + r, cy + r,
                              fill=core_color, outline="")
            else:
                r = 5
                c.create_oval(cx - r, cy - r, cx + r, cy + r,
                              fill=C.TEXT_MUTED, outline="")

        self._breath_anim_id = self.root.after(50, self._breath_anim_tick)

    # ────── Hotkeys ────────────────────────────────────────
    def _register_hotkeys(self):
        import keyboard
        keyboard.add_hotkey("F9", self._toggle)
        keyboard.add_hotkey("F8", self._toggle_f8)

    def _toggle_f8(self):
        s = self.state
        s.f8_disabled = not s.f8_disabled
        m = "F8 OFF" if s.f8_disabled else "F8 ON"
        c = C.ACCENT_RED if s.f8_disabled else C.ACCENT_GREEN
        self._ui(lambda: s.var_f8.set(m))
        s.var_f8.config(fg=c) if hasattr(s.var_f8, 'config') else None
        self._refresh_status()

    # ────── Start / Stop ───────────────────────────────────
    def _toggle(self):
        self._stop() if self.state.is_active else self._start()

    def _start(self):
        s = self.state
        if s.is_active: return

        if hasattr(self, '_kb_thread') and self._kb_thread and self._kb_thread.is_alive():
            s._kb_stop_event.set()
            self._kb_thread.join(timeout=1.0)

        while not s._trigger_queue.empty():
            try: s._trigger_queue.get(block=False)
            except: break

        s.is_active = True
        self._refresh_status()
        self._draw_buttons()
        self._draw_key_indicators()

        self._trigger_worker = threading.Thread(target=self._trigger_loop, daemon=True)
        self._trigger_worker.start()

        self._kb_thread = threading.Thread(target=self._keyboard_loop, daemon=True)
        self._kb_thread.start()
        threading.Thread(target=self._mouse_loop, daemon=True).start()

    def _stop(self):
        s = self.state
        if not s.is_active: return
        s.is_active = False
        s._kb_stop_event.set()

        if hasattr(self, '_wheel_timer') and self._wheel_timer:
            self._wheel_timer.cancel()
            self._wheel_timer = None

        if hasattr(self, '_mouse_listener') and self._mouse_listener:
            try:
                self._mouse_listener.stop()
            except Exception:
                pass
            self._mouse_listener = None

        self._refresh_status()
        self._draw_buttons()
        self._draw_key_indicators()

    def _refresh_status(self):
        s = self.state
        base = " Running — Active" if s.is_active else " Stopped — Press F9 to start"
        if s.f8_disabled: base += "  [!] F8 Disabled"
        self._ui(lambda: s.var_main.set(base))
        self._ui(lambda: self._draw_suppress_chip())

    def _draw_suppress_chip(self):
        c = self._suppress_chip_c
        if not c: return
        c.delete("all")
        s = self.state
        text = s.suppress_text()
        if text == "None":
            bg = C.BG_CARD
            fg = C.TEXT_MUTED
            accent = C.BORDER
        elif "Modifier" in text:
            bg = C.BG_INPUT
            fg = C.ACCENT_CYAN
            accent = C.ACCENT_CYAN
        elif "Key" in text:
            bg = C.BG_INPUT
            fg = C.ACCENT_AMBER
            accent = C.ACCENT_AMBER
        else:
            bg = C.BG_INPUT
            fg = C.ACCENT_GREEN
            accent = C.ACCENT_GREEN

        w, h = 110, 22
        r = 6
        c.create_oval(0, 0, r * 2, r * 2, fill=bg, outline=accent, width=1)
        c.create_oval(w - r * 2, 0, w, r * 2, fill=bg, outline=accent, width=1)
        c.create_oval(0, h - r * 2, r * 2, h, fill=bg, outline=accent, width=1)
        c.create_oval(w - r * 2, h - r * 2, w, h, fill=bg, outline=accent, width=1)
        c.create_rectangle(r, 0, w - r, h, fill=bg, outline="")
        c.create_rectangle(0, r, w, h - r, fill=bg, outline="")
        c.create_text(w // 2, h // 2, text=text, font=C.F_SUBTITLE,
                      fill=fg, anchor="center")

    # ────── UI thread-safe callback ─────────────────────────
    def _ui(self, fn):
        try:
            self.root.after(0, fn)
        except Exception:
            pass

    # ────── Consumer thread ────────────────────────────────
    def _trigger_loop(self):
        """Pre-created consumer thread: processes trigger queue with zero per-event thread overhead"""
        s = self.state
        proc = self.processor
        while s.is_active and not s._kb_stop_event.is_set():
            try:
                key = s._trigger_queue.get(timeout=0.05)
                proc.handle(key)
            except queue.Empty:
                continue
            except Exception:
                pass

    # ────── Keyboard listener ─────────────────────────────
    def _keyboard_loop(self):
        import keyboard
        keyboard.unhook_all()
        s = self.state
        proc = self.processor
        s._kb_stop_event.clear()

        keyboard.add_hotkey("F9", self._toggle)
        keyboard.add_hotkey("F8", self._toggle_f8)

        MODMAP = {
            "space": "key_space",
            "shift": "key_shift", "left shift": "key_shift", "right shift": "key_shift",
            "ctrl": "key_ctrl", "left ctrl": "key_ctrl", "right ctrl": "key_ctrl",
            "alt": "key_alt", "left alt": "key_alt", "right alt": "key_alt",
            "w": "key_w", "a": "key_a", "s": "key_s", "d": "key_d",
        }
        TRIGGER_KEYS = frozenset({"w", "a", "s", "d"})

        def on_event(e):
            n = e.name.lower()
            is_down = e.event_type == keyboard.KEY_DOWN
            attr = MODMAP.get(n)
            if attr:
                setattr(s, attr, is_down)

            # ── Rapid-trigger debounce: record press timestamp ──
            if is_down and n in TRIGGER_KEYS:
                s._key_press_time[n] = time.monotonic()
                s._rt_suppress_until[n] = 0

                # Interrupt active reverse if grace period expired
                opp = QuickStopProcessor.OPPOSITE[n]
                if s._synthetic_held.get(opp, False):
                    elapsed = time.monotonic() - s._strafe_start.get(opp, 0)
                    if elapsed >= C.RT_INTERRUPT_GRACE:
                        s._tap_gen[opp] += 1
                        s._ignore_synthetic.add(opp)
                        keyboard.release(opp)
                        time.sleep(0.005)
                        s._ignore_synthetic.discard(opp)
                        s._synthetic_held[opp] = False
                        with s._exec_lock:
                            s._executing.discard(opp)

            if is_down and n in s._physical_press:
                if n in s._ignore_synthetic:
                    s._ignore_synthetic.discard(n)
                else:
                    s._physical_press[n] = True

            if e.event_type == keyboard.KEY_UP and n in TRIGGER_KEYS:
                if n in s._ignore_synthetic:
                    s._ignore_synthetic.discard(n)
                else:
                    now = time.monotonic()
                    hold_duration = now - s._key_press_time.get(n, 0)
                    if hold_duration < C.MIN_KEY_HOLD:
                        s._rt_suppress_until[n] = now + C.RT_DEBOUNCE
                        return
                    if now < s._rt_suppress_until.get(n, 0):
                        return
                    try:
                        s._trigger_queue.put(n, block=False)
                    except queue.Full:
                        pass

        hid = keyboard.hook(on_event)
        try:
            while s.is_active and not s._kb_stop_event.is_set():
                self._ui(lambda: s.var_keys.set(s.keys_display()))
                self._ui(self._draw_key_indicators)
                self._ui(self._draw_suppress_chip)
                s._kb_stop_event.wait(0.05)
        finally:
            keyboard.unhook(hid)

    # ────── Mouse listener ─────────────────────────────────
    def _mouse_loop(self):
        try:
            import pynput.mouse
        except ImportError:
            return
        s = self.state
        timer = [None]

        def on_scroll(x, y, dx, dy):
            if not s.is_active or dy <= 0: return
            if s.movement_held:
                s.wheel_suppressed = True
                self._ui(lambda: s.var_wheel.set("Wheel PAUSE"))
                if timer[0]: timer[0].cancel()
                timer[0] = threading.Timer(C.WHEEL_SUPPRESS_DURATION, self._release_wheel)
                timer[0].daemon = True
                timer[0].start()
                self._wheel_timer = timer[0]
            else:
                self._ui(lambda: s.var_wheel.set("Wheel ON"))

        self._mouse_listener = pynput.mouse.Listener(on_scroll=on_scroll)
        self._mouse_listener.start()
        self._mouse_listener.wait()

    def _release_wheel(self):
        self.state.wheel_suppressed = False
        self._wheel_timer = None
        self._ui(lambda: self.state.var_wheel.set("Wheel ON"))

    def show_welcome(self):
        messagebox.showinfo(
            "Welcome",
            "KeyFlow v3.0\n"
            "━━━━ by CrazyMan ━━━━\n\n"
            "Keyboard input automation tool\n"
            "Adaptive directional-key auto-reverse\n"
            "Modifier-key suppression\n"
            "F8 toggle  |  F9 start/stop\n\n"
            "Run as Administrator required")


# ── Entry point ──
def is_admin() -> bool:
    try: return ctypes.windll.shell32.IsUserAnAdmin()
    except: return False

def main():
    if not is_admin():
        root = tk.Tk()
        root.withdraw()
        threading.Thread(target=lambda: messagebox.showwarning(
            "Permission Required",
            "Must run as Administrator!\n"
            "Required for keyboard hook access.\n\n"
            "Right-click → Run as Administrator"), daemon=True).start()
        root.mainloop()
        sys.exit(1)

    root = tk.Tk()
    app = KeyFlowApp(root)
    app.show_welcome()
    root.mainloop()

if __name__ == "__main__":
    main()
