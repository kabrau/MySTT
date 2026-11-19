"""Prepara o ambiente do MyStt e registra o início automático com o Windows.

Uso:  python instalar.py

Cria/atualiza a pasta .venv, garante o pip, instala as dependências e
adiciona o MyStt na inicialização do Windows (por usuário, sem admin).
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV_DIR = ROOT / ".venv"
VENV_PY = VENV_DIR / "Scripts" / "python.exe"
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


def main() -> int:
    if sys.platform != "win32":
        print("[ERRO] O MyStt é feito para Windows.")
        return 1
    if sys.version_info < (3, 10):
        print(f"[ERRO] Python 3.10+ é necessário (atual: {sys.version.split()[0]}).")
        return 1

    print("[1/4] Verificando o ambiente virtual (.venv)...")
    if not VENV_PY.exists():
        print("  Criando .venv ...")
        result = _run([sys.executable, "-m", "venv", str(VENV_DIR)])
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

    print("[4/4] Registrando o MyStt para iniciar com o Windows...")
    result = _run([str(VENV_PY), "-m", "mystt.autostart", "--enable"])
    if result.returncode != 0:
        print("[ERRO] Falha ao registrar o início automático.")
        return 1

    print("")
    print("Instalação concluída!")
    print("  - O MyStt vai abrir junto com o Windows.")
    print("  - Procure o microfone no canto inferior direito da tela.")
    print("  - Na primeira vez, cole sua API Key da OpenRouter.")
    print("")
    print("Para desfazer: python -m mystt.autostart --disable  (ou Desinstalar.bat)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
