from __future__ import annotations

import ctypes
import sys
import threading
from ctypes import wintypes

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

WM_HOTKEY = 0x0312
WM_QUIT = 0x0012

MODIFIER_ORDER = ("win", "ctrl", "alt", "shift")

_VK_NAMED = {
    "space": 0x20,
    "tab": 0x09,
    "enter": 0x0D,
    "backspace": 0x08,
    "esc": 0x1B,
    "escape": 0x1B,
    "insert": 0x2D,
    "delete": 0x2E,
    "home": 0x24,
    "end": 0x23,
    "pageup": 0x21,
    "pagedown": 0x22,
    "left": 0x25,
    "up": 0x26,
    "right": 0x27,
    "down": 0x28,
    "`": 0xC0,
    "-": 0xBD,
    "=": 0xBB,
    "[": 0xDB,
    "]": 0xDD,
    "\\": 0xDC,
    ";": 0xBA,
    "'": 0xDE,
    ",": 0xBC,
    ".": 0xBE,
    "/": 0xBF,
}

_VK_TO_NAME = {v: k for k, v in _VK_NAMED.items()}
_VK_TO_NAME[0x1B] = "esc"

# Nomes amigáveis para exibição
_DISPLAY = {
    "win": "Win",
    "ctrl": "Ctrl",
    "alt": "Alt",
    "shift": "Shift",
    "space": "Espaço",
    "tab": "Tab",
    "enter": "Enter",
    "backspace": "Backspace",
    "esc": "Esc",
    "insert": "Insert",
    "delete": "Delete",
    "home": "Home",
    "end": "End",
    "pageup": "PageUp",
    "pagedown": "PageDown",
    "left": "←",
    "up": "↑",
    "right": "→",
    "down": "↓",
    "`": "`",
    "-": "-",
    "=": "=",
    "[": "[",
    "]": "]",
    "\\": "\\",
    ";": ";",
    "'": "'",
    ",": ",",
    ".": ".",
    "/": "/",
}


class HotkeyError(ValueError):
    pass


def vk_to_name(vk: int) -> str | None:
    if 0x41 <= vk <= 0x5A:  # A-Z
        return chr(vk).lower()
    if 0x30 <= vk <= 0x39:  # 0-9
        return chr(vk)
    if 0x70 <= vk <= 0x87:  # F1-F24
        return f"f{vk - 0x6F}"
    return _VK_TO_NAME.get(vk)


def parse_hotkey(combo: str) -> tuple[int, int]:
    """Converte 'win+shift+space' em (modificadores, virtual key)."""
    if not combo or not combo.strip():
        raise HotkeyError("Nenhum atalho definido.")

    mods = 0
    key: str | None = None
    for raw_part in combo.lower().replace(" ", "").split("+"):
        part = raw_part.strip()
        if not part:
            continue
        if part in ("win", "windows", "super"):
            mods |= MOD_WIN
        elif part in ("ctrl", "control"):
            mods |= MOD_CONTROL
        elif part == "alt":
            mods |= MOD_ALT
        elif part == "shift":
            mods |= MOD_SHIFT
        else:
            if key is not None:
                raise HotkeyError(f"Atalho inválido: '{combo}'.")
            key = part

    if key is None:
        raise HotkeyError("Falta a tecla principal do atalho (ex: space, m, f9).")

    if key in _VK_NAMED:
        vk = _VK_NAMED[key]
    elif len(key) == 1 and key.isalnum():
        vk = ord(key.upper())
    elif key.startswith("f") and key[1:].isdigit() and 1 <= int(key[1:]) <= 24:
        vk = 0x6F + int(key[1:])
    else:
        raise HotkeyError(f"Tecla desconhecida no atalho: '{key}'.")

    if not mods and not key.startswith("f"):
        raise HotkeyError("Use pelo menos um modificador (Win, Ctrl, Alt ou Shift).")

    return mods, vk


def format_hotkey(combo: str) -> str:
    try:
        mods, vk = parse_hotkey(combo)
    except HotkeyError:
        return combo
    parts = []
    for name, flag in (
        ("win", MOD_WIN),
        ("ctrl", MOD_CONTROL),
        ("alt", MOD_ALT),
        ("shift", MOD_SHIFT),
    ):
        if mods & flag:
            parts.append(_DISPLAY.get(name, name))
    key_name = vk_to_name(vk) or "?"
    if key_name in _DISPLAY:
        parts.append(_DISPLAY[key_name])
    else:
        parts.append(key_name.upper())
    return "+".join(parts)


class _Win32:
    def __init__(self) -> None:
        self.user32 = ctypes.WinDLL("user32", use_last_error=True)
        self.user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
        self.user32.RegisterHotKey.restype = wintypes.BOOL
        self.user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
        self.user32.UnregisterHotKey.restype = wintypes.BOOL
        self.user32.GetMessageW.argtypes = [
            ctypes.POINTER(wintypes.MSG),
            wintypes.HWND,
            wintypes.UINT,
            wintypes.UINT,
        ]
        self.user32.GetMessageW.restype = ctypes.c_int
        self.user32.PostThreadMessageW.argtypes = [
            wintypes.DWORD,
            wintypes.UINT,
            wintypes.WPARAM,
            wintypes.LPARAM,
        ]
        self.user32.PostThreadMessageW.restype = wintypes.BOOL
        self.kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self.kernel32.GetCurrentThreadId.restype = wintypes.DWORD


_win32: _Win32 | None = None
if sys.platform == "win32":
    try:
        _win32 = _Win32()
    except Exception:  # pragma: no cover
        _win32 = None

_x11 = None
if sys.platform.startswith("linux"):
    try:
        from . import x11 as _x11
    except Exception:  # python-xlib ausente
        _x11 = None


class HotkeyManager:
    """Registra um atalho global (funciona mesmo com o app sem foco)."""

    HOTKEY_ID = 0xA17B

    def __init__(self, on_activate) -> None:
        self._on_activate = on_activate
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._thread_id = 0
        self._listener = None  # Linux: x11.HotkeyListener
        self.ok = True
        self.error = ""
        self.combo = ""

    @property
    def supported(self) -> bool:
        return _win32 is not None or _x11 is not None

    def register(self, combo: str) -> tuple[bool, str]:
        self.unregister()

        if not self.supported:
            self.ok, self.error = False, "Atalho global indisponível neste sistema."
            return self.ok, self.error

        try:
            mods, vk = parse_hotkey(combo)
        except HotkeyError as exc:
            self.ok, self.error, self.combo = False, str(exc), combo
            return self.ok, self.error

        if _x11 is not None:
            return self._register_x11(combo, mods, vk)

        ready = threading.Event()
        result: dict = {}

        thread = threading.Thread(
            target=self._run,
            args=(mods | MOD_NOREPEAT, vk, ready, result),
            name="mystt-hotkey",
            daemon=True,
        )
        with self._lock:
            self._thread = thread
        thread.start()
        ready.wait(timeout=2.5)

        self.combo = combo
        self.ok = bool(result.get("ok"))
        self.error = str(result.get("error", "")) if not self.ok else ""
        return self.ok, self.error

    def _register_x11(self, combo: str, mods: int, vk: int) -> tuple[bool, str]:
        self.combo = combo
        if _x11.is_wayland():
            self.ok, self.error = False, "o Wayland não permite atalho global; use uma sessão X11"
            return self.ok, self.error

        mask = 0
        for name, flag in (("win", MOD_WIN), ("ctrl", MOD_CONTROL),
                           ("alt", MOD_ALT), ("shift", MOD_SHIFT)):
            if mods & flag:
                mask |= _x11.MODIFIER_MASKS[name]

        listener = _x11.HotkeyListener(mask, vk_to_name(vk) or "", self._on_activate)
        self.error = listener.start()
        self.ok = not self.error
        if self.ok:
            self._listener = listener
        return self.ok, self.error

    def _run(self, mods: int, vk: int, ready: threading.Event, result: dict) -> None:
        assert _win32 is not None
        user32 = _win32.user32
        with self._lock:
            self._thread_id = int(_win32.kernel32.GetCurrentThreadId())

        registered = bool(user32.RegisterHotKey(wintypes.HWND(0), self.HOTKEY_ID, mods, vk))
        if not registered:
            err_code = ctypes.get_last_error()
            if err_code == 1409:
                message = "Esse atalho já está em uso por outro programa. Escolha outro."
            else:
                message = f"O Windows recusou o atalho (código {err_code}). Escolha outro."
            result["ok"] = False
            result["error"] = message
            ready.set()
            return

        result["ok"] = True
        ready.set()

        msg = wintypes.MSG()
        try:
            while user32.GetMessageW(ctypes.byref(msg), wintypes.HWND(0), 0, 0) > 0:
                if msg.message == WM_HOTKEY and int(msg.wParam) == self.HOTKEY_ID:
                    try:
                        self._on_activate()
                    except Exception:
                        pass
        finally:
            user32.UnregisterHotKey(wintypes.HWND(0), self.HOTKEY_ID)

    def unregister(self) -> None:
        listener, self._listener = self._listener, None
        if listener is not None:
            listener.stop()

        with self._lock:
            thread = self._thread
            thread_id = self._thread_id
            self._thread = None
            self._thread_id = 0

        if thread is None:
            return
        if thread_id and _win32 is not None:
            try:
                _win32.user32.PostThreadMessageW(thread_id, WM_QUIT, 0, 0)
            except Exception:
                pass
        thread.join(timeout=2.0)
