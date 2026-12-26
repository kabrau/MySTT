#!/usr/bin/env bash
# Remove o início automático e o atalho do menu (mantém a pasta e as configurações)
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"

rm -f "${XDG_CONFIG_HOME:-$HOME/.config}/autostart/mystt.desktop" \
      "${XDG_DATA_HOME:-$HOME/.local/share}/applications/mystt.desktop"
echo "Pronto! O MyStt não vai mais abrir junto com o sistema."
