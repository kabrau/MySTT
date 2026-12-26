from __future__ import annotations

import ctypes
import os
import sys
import traceback
from pathlib import Path

LOG_PATH = Path(__file__).resolve().parent / "mystt_error.log"
MUTEX_NAME = "Local\\MyStt.SingleInstance"
ERROR_ALREADY_EXISTS = 183

_mutex_handle = None


def _report_startup_failure(details: str) -> None:
    try:
        LOG_PATH.write_text(details, encoding="utf-8")
    except OSError:
        pass
    try:
        import tkinter as tk
        from tkinter import messagebox

        root = tk.Tk()
        root.withdraw()
        messagebox.showerror(
            "MyStt — erro ao iniciar",
            "O MyStt não conseguiu iniciar.\n\n"
            f"{details.strip().splitlines()[-1]}\n\n"
            f"Detalhes completos em:\n{LOG_PATH}",
        )
        root.destroy()
    except Exception:
        pass


def _notify_already_running() -> None:
    """Avisa (sem abrir o Tk inteiro) que o MyStt já está rodando."""
    if sys.platform != "win32":
        try:
            import tkinter as tk
            from tkinter import messagebox

            root = tk.Tk()
            root.withdraw()
            messagebox.showinfo(
                "MyStt",
                "O MyStt já está em execução.\n\n"
                "Procure o microfone no canto inferior direito da tela "
                "ou use o atalho global para gravar.",
            )
            root.destroy()
        except Exception:
            pass
        return
    try:
        ctypes.windll.user32.MessageBoxW(
            None,
            "O MyStt já está em execução.\n\n"
            "Procure o microfone no canto inferior direito da tela "
            "ou use o atalho global para gravar.",
            "MyStt",
            0x00000040,  # MB_ICONINFORMATION
        )
    except Exception:
        pass


def _acquire_lock_file() -> bool:
    """Instância única fora do Windows; o sistema solta a trava quando o processo termina."""
    global _mutex_handle
    import fcntl
    import tempfile

    folder = os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir()
    try:
        _mutex_handle = open(Path(folder) / f"mystt-{os.getuid()}.lock", "w")
    except OSError:
        return True
    try:
        fcntl.flock(_mutex_handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


def _acquire_single_instance() -> bool:
    """Garante uma única instância (evita dois atalhos globais brigando)."""
    global _mutex_handle
    if sys.platform != "win32":
        return _acquire_lock_file()
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateMutexW.restype = ctypes.c_void_p
        kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
        _mutex_handle = kernel32.CreateMutexW(None, False, MUTEX_NAME)
        return ctypes.get_last_error() != ERROR_ALREADY_EXISTS
    except Exception:
        return True


def main() -> None:
    if not _acquire_single_instance():
        _notify_already_running()
        return

    try:
        from mystt.app import MySttApp

        MySttApp().run()
    except Exception:
        _report_startup_failure(traceback.format_exc())
        sys.exit(1)


if __name__ == "__main__":
    main()
