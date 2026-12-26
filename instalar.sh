#!/usr/bin/env bash
# Instala o MyStt no Linux: pacotes do sistema (pede sudo só se faltar algum) + instalar.py
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"

if command -v apt-get >/dev/null; then
    packages=(python3-tk python3-venv python3-gi gir1.2-ayatanaappindicator3-0.1 libportaudio2 xclip)
    missing=()
    for package in "${packages[@]}"; do
        dpkg-query -W -f='${Status}' "$package" 2>/dev/null | grep -q "install ok installed" \
            || missing+=("$package")
    done
    if ((${#missing[@]})); then
        echo "Pacotes do sistema que faltam: ${missing[*]}"
        sudo apt-get install -y "${missing[@]}"
    fi
else
    echo "Aviso: esta distribuição não usa apt. Instale antes, pelo gerenciador dela:"
    echo "  Tk para Python, PortAudio, PyGObject, AyatanaAppIndicator3 e xclip."
fi

# Precisa ser o Python do sistema: é ele que enxerga o Tk e o PyGObject acima
/usr/bin/python3 instalar.py

setsid .venv/bin/python main.py >/dev/null 2>&1 </dev/null &
echo "MyStt iniciado."
