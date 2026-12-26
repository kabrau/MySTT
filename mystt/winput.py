from __future__ import annotations

import sys
import time

if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    _user32.GetForegroundWindow.restype = wintypes.HWND
    _user32.IsWindow.argtypes = [wintypes.HWND]
    _user32.IsWindow.restype = wintypes.BOOL
    _user32.IsIconic.argtypes = [wintypes.HWND]
    _user32.IsIconic.restype = wintypes.BOOL
    _user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    _user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    _user32.BringWindowToTop.argtypes = [wintypes.HWND]
    _user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    _user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    _user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
    _kernel32.GetCurrentThreadId.restype = wintypes.DWORD

    ULONG_PTR = ctypes.c_ulonglong if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_ulong

    class _KEYBDINPUT(ctypes.Structure):
        _fields_ = [
            ("wVk", wintypes.WORD),
            ("wScan", wintypes.WORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ULONG_PTR),
        ]

    class _MOUSEINPUT(ctypes.Structure):
        _fields_ = [
            ("dx", wintypes.LONG),
            ("dy", wintypes.LONG),
            ("mouseData", wintypes.DWORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ULONG_PTR),
        ]

    class _HARDWAREINPUT(ctypes.Structure):
        _fields_ = [
            ("uMsg", wintypes.DWORD),
            ("wParamL", wintypes.WORD),
            ("wParamH", wintypes.WORD),
        ]

    class _INPUTUNION(ctypes.Union):
        _fields_ = [("ki", _KEYBDINPUT), ("mi", _MOUSEINPUT), ("hi", _HARDWAREINPUT)]

    class _INPUT(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]

    _user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(_INPUT), ctypes.c_int]
    _user32.SendInput.restype = wintypes.UINT

    INPUT_KEYBOARD = 1
    KEYEVENTF_KEYUP = 0x0002
    VK_CONTROL = 0x11
    VK_V = 0x56
    SW_RESTORE = 9
else:
    _user32 = None
    _kernel32 = None
    SW_RESTORE = 9

_x11 = None
if sys.platform.startswith("linux"):
    try:
        from . import x11 as _x11
    except Exception:  # python-xlib ausente
        _x11 = None


def get_foreground_window() -> int:
    if _x11 is not None:
        return _x11.get_foreground_window()
    if _user32 is None:
        return 0
    try:
        return int(_user32.GetForegroundWindow() or 0)
    except Exception:
        return 0


def is_window(hwnd: int) -> bool:
    if _x11 is not None:
        return bool(hwnd) and _x11.is_window(hwnd)
    if _user32 is None or not hwnd:
        return False
    try:
        return bool(_user32.IsWindow(wintypes.HWND(hwnd)))
    except Exception:
        return False


def window_process_id(hwnd: int) -> int:
    if _x11 is not None:
        return _x11.window_process_id(hwnd) if hwnd else 0
    if _user32 is None or not hwnd:
        return 0
    pid = wintypes.DWORD(0)
    try:
        _user32.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(pid))
    except Exception:
        return 0
    return int(pid.value)


def is_from_our_process(hwnd: int) -> bool:
    import os

    pid = window_process_id(hwnd)
    return bool(pid) and pid == os.getpid()


def activate_window(hwnd: int) -> bool:
    if _x11 is not None:
        return is_window(hwnd) and _x11.activate_window(hwnd)
    if _user32 is None or not is_window(hwnd):
        return False
    try:
        if _user32.IsIconic(wintypes.HWND(hwnd)):
            _user32.ShowWindow(wintypes.HWND(hwnd), SW_RESTORE)
        if int(_user32.GetForegroundWindow() or 0) == hwnd:
            return True

        _user32.SetForegroundWindow(wintypes.HWND(hwnd))
        if int(_user32.GetForegroundWindow() or 0) == hwnd:
            return True

        # Fallback: o Windows bloqueia SetForegroundWindow de processos em segundo plano.
        fg = get_foreground_window()
        current_thread = _kernel32.GetCurrentThreadId()
        fg_thread = _user32.GetWindowThreadProcessId(wintypes.HWND(fg), None) if fg else 0
        attached = False
        try:
            if fg_thread and fg_thread != current_thread:
                attached = bool(_user32.AttachThreadInput(current_thread, fg_thread, True))
            _user32.BringWindowToTop(wintypes.HWND(hwnd))
            _user32.SetForegroundWindow(wintypes.HWND(hwnd))
        finally:
            if attached:
                _user32.AttachThreadInput(current_thread, fg_thread, False)

        return int(_user32.GetForegroundWindow() or 0) == hwnd
    except Exception:
        return False


def _key_event(vk: int, keyup: bool) -> "_INPUT":
    inp = _INPUT()
    inp.type = INPUT_KEYBOARD
    inp.u.ki.wVk = vk
    inp.u.ki.wScan = 0
    inp.u.ki.dwFlags = KEYEVENTF_KEYUP if keyup else 0
    inp.u.ki.time = 0
    inp.u.ki.dwExtraInfo = 0
    return inp


def send_ctrl_v(hwnd: int = 0) -> bool:
    if _x11 is not None:
        return _x11.send_paste(hwnd)
    if _user32 is None:
        return False
    try:
        events = (_INPUT * 4)()
        events[0] = _key_event(VK_CONTROL, False)
        events[1] = _key_event(VK_V, False)
        events[2] = _key_event(VK_V, True)
        events[3] = _key_event(VK_CONTROL, True)
        sent = _user32.SendInput(4, events, ctypes.sizeof(_INPUT))
        return int(sent) == 4
    except Exception:
        return False


def paste_into_window(hwnd: int, attempts: int = 3) -> bool:
    """Traz a janela de destino para frente e envia Ctrl+V nela."""
    if (_user32 is None and _x11 is None) or not hwnd:
        return False
    for attempt in range(attempts):
        if activate_window(hwnd):
            time.sleep(0.18)
            if send_ctrl_v(hwnd):
                return True
        time.sleep(0.12 + 0.1 * attempt)
    return False
