from __future__ import annotations

import sys

from .config import APP_DIR

if sys.platform == "win32":
    import winreg
else:  # pragma: no cover
    winreg = None

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE_NAME = "MyStt"


def launch_command() -> str:
    """Comando registrado no Windows (usa o VBS, que já resolve o pythonw certo)."""
    vbs = APP_DIR / "MyStt.vbs"
    return f'wscript.exe "{vbs}"'


def current_command() -> str | None:
    """Retorna o comando configurado no Windows, ou None se o início automático está desligado."""
    if winreg is None:
        return None
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_READ) as key:
            value, _kind = winreg.QueryValueEx(key, VALUE_NAME)
            return str(value)
    except OSError:
        return None


def is_enabled() -> bool:
    return current_command() is not None


def enable() -> None:
    if winreg is None:
        raise OSError("Início automático só é suportado no Windows.")
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, VALUE_NAME, 0, winreg.REG_SZ, launch_command())


def disable() -> None:
    if winreg is None:
        return
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, VALUE_NAME)
    except OSError:
        pass


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    action = args[0] if args else "--status"

    if action == "--enable":
        enable()
        print(f"Início automático ATIVADO:\n  {launch_command()}")
        return 0
    if action == "--disable":
        disable()
        print("Início automático DESATIVADO.")
        return 0
    if action == "--status":
        cmd = current_command()
        if cmd:
            print(f"Início automático ATIVADO:\n  {cmd}")
        else:
            print("Início automático DESATIVADO.")
        return 0

    print("Uso: python -m mystt.autostart [--enable | --disable | --status]")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
