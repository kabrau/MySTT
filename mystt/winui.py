"""Ajustes visuais nativos do Windows (barra de título escura, sem botão na barra de tarefas)."""

from __future__ import annotations

import ctypes
import sys
import tkinter as tk


def enable_dark_title_bar(window: tk.Misc) -> None:
    """Deixa a barra de título no tema escuro (Windows 10 20H1+ / Windows 11)."""
    if sys.platform != "win32":
        return
    try:
        window.update_idletasks()
        hwnd = ctypes.windll.user32.GetAncestor(int(window.winfo_id()), 2)  # GA_ROOT
        if not hwnd:
            hwnd = int(window.winfo_id())
        dwmapi = ctypes.WinDLL("dwmapi")
        value = ctypes.c_int(1)
        for attribute in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE (novo / antigo)
            result = dwmapi.DwmSetWindowAttribute(
                ctypes.c_void_p(hwnd),
                ctypes.c_int(attribute),
                ctypes.byref(value),
                ctypes.sizeof(value),
            )
            if result == 0:
                break
    except Exception:
        pass


def hide_from_taskbar(window: tk.Misc) -> None:
    """Marca a janela como 'tool window': sem botão na barra de tarefas nem no Alt+Tab."""
    if sys.platform != "win32":
        return
    try:
        window.attributes("-toolwindow", True)
    except tk.TclError:
        pass


def focus_window_handle(window: tk.Misc) -> int:
    if sys.platform != "win32":
        return 0
    try:
        return int(ctypes.windll.user32.GetAncestor(int(window.winfo_id()), 2) or 0)
    except Exception:
        return 0
