from __future__ import annotations

import os
import sys
from pathlib import Path

from .config import APP_DIR

if sys.platform == "win32":
    import winreg
else:  # pragma: no cover
    winreg = None

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE_NAME = "MyStt"

IS_LINUX = sys.platform.startswith("linux")


def _desktop_file() -> Path:
    config_home = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(config_home) / "autostart" / "mystt.desktop"


def _quote_exec(path: Path) -> str:
    """Aspas e escapes exigidos pelo campo Exec dos arquivos .desktop."""
    text = str(path).replace("%", "%%")
    for char in ("\\", '"', "`", "$"):
        text = text.replace(char, "\\" + char)
    # o valor passa por uma segunda rodada de escapes ao ser lido como string
    return '"' + text.replace("\\", "\\\\") + '"'


def desktop_entry() -> str:
    """Conteúdo do atalho usado no menu de aplicativos e no início automático."""
    return (
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=MyStt\n"
        "Comment=Ditado por voz com Whisper e revisão por IA\n"
        f"Exec={launch_command()}\n"
        "Icon=audio-input-microphone\n"
        "Terminal=false\n"
        "Categories=Utility;\n"
    )


def launch_command() -> str:
    """Comando de início (no Windows usa o VBS, que já resolve o pythonw certo)."""
    if IS_LINUX:
        python = APP_DIR / ".venv" / "bin" / "python"
        return f"{_quote_exec(python)} {_quote_exec(APP_DIR / 'main.py')}"
    vbs = APP_DIR / "MyStt.vbs"
    return f'wscript.exe "{vbs}"'


def current_command() -> str | None:
    """Retorna o comando configurado, ou None se o início automático está desligado."""
    if IS_LINUX:
        try:
            for line in _desktop_file().read_text(encoding="utf-8").splitlines():
                if line.startswith("Exec="):
                    return line[len("Exec="):]
        except OSError:
            pass
        return None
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
    if IS_LINUX:
        path = _desktop_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(desktop_entry(), encoding="utf-8")
        return
    if winreg is None:
        raise OSError("Início automático não é suportado neste sistema.")
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, VALUE_NAME, 0, winreg.REG_SZ, launch_command())


def disable() -> None:
    if IS_LINUX:
        _desktop_file().unlink(missing_ok=True)
        return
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
