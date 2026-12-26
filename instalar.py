"""Prepara o ambiente do MyStt e registra o início automático.

Uso:  python instalar.py

Cria/atualiza a pasta .venv, garante o pip, instala as dependências e
adiciona o MyStt na inicialização do sistema (por usuário, sem admin).
No Linux, use ./instalar.sh, que antes instala os pacotes do sistema.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV_DIR = ROOT / ".venv"
IS_WINDOWS = sys.platform == "win32"
VENV_PY = VENV_DIR / ("Scripts/python.exe" if IS_WINDOWS else "bin/python")
REQUIREMENTS = ROOT / "requirements.txt"


def _run(cmd: list[str], **kwargs) -> subprocess.CompletedProcess:
    printable = " ".join(str(part) for part in cmd)
    print(f"  > {printable}", flush=True)
    return subprocess.run(cmd, cwd=str(ROOT), **kwargs)


def _has_pip() -> bool:
    return (
        _run([str(VENV_PY), "-m", "pip", "--version"],
             capture_output=True, text=True).returncode == 0
    )


def _create_menu_entry() -> None:
    """Linux: coloca o MyStt no menu de aplicativos."""
    from mystt.autostart import desktop_entry

    data_home = os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share"
    path = Path(data_home) / "applications" / "mystt.desktop"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(desktop_entry(), encoding="utf-8")
    print(f"  Atalho criado no menu de aplicativos: {path}")


def main() -> int:
    if not IS_WINDOWS and not sys.platform.startswith("linux"):
        print("[ERRO] O MyStt funciona no Windows e no Linux.")
        return 1
    if sys.version_info < (3, 10):
        print(f"[ERRO] Python 3.10+ é necessário (atual: {sys.version.split()[0]}).")
        return 1

    print("[1/4] Verificando o ambiente virtual (.venv)...")
    if not VENV_PY.exists():
        print("  Criando .venv ...")
        cmd = [sys.executable, "-m", "venv", str(VENV_DIR)]
        if not IS_WINDOWS:
            # o ícone da bandeja usa o PyGObject (python3-gi) do sistema
            cmd.append("--system-site-packages")
        result = _run(cmd)
        if result.returncode != 0 or not VENV_PY.exists():
            print("[ERRO] Não foi possível criar o ambiente virtual.")
            return 1
    else:
        print(f"  Já existe: {VENV_PY}")

    print("[2/4] Garantindo o pip dentro do .venv...")
    if not _has_pip():
        _run([str(VENV_PY), "-m", "ensurepip", "--upgrade"])
    if not _has_pip():
        print("[ERRO] Não foi possível preparar o pip.")
        return 1
    print("  pip pronto.")

    print("[3/4] Instalando dependências (pode levar 1-2 minutos na primeira vez)...")
    result = _run([
        str(VENV_PY), "-m", "pip", "install",
        "--disable-pip-version-check", "--upgrade", "--quiet",
        "-r", str(REQUIREMENTS),
    ])
    if result.returncode != 0:
        print("[ERRO] Falha ao instalar as dependências.")
        return 1
    print("  Dependências instaladas.")

    print("[4/4] Registrando o MyStt para iniciar com o sistema...")
    result = _run([str(VENV_PY), "-m", "mystt.autostart", "--enable"])
    if result.returncode != 0:
        print("[ERRO] Falha ao registrar o início automático.")
        return 1
    if not IS_WINDOWS:
        _create_menu_entry()

    print("")
    print("Instalação concluída!")
    print("  - O MyStt vai abrir junto com o sistema.")
    print("  - Procure o microfone no canto inferior direito da tela.")
    print("  - Na primeira vez, cole sua API Key da OpenRouter.")
    print("")
    if IS_WINDOWS:
        print("Para desfazer: python -m mystt.autostart --disable  (ou Desinstalar.bat)")
    else:
        print("Para desfazer: ./desinstalar.sh")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
