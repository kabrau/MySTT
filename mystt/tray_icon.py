"""Ícone na bandeja do sistema (system tray) para o MyStt."""

from __future__ import annotations

import locale
import sys
import threading
from typing import Callable

try:
    import pystray
    from PIL import Image, ImageDraw
except Exception:  # pragma: no cover - dependências opcionais
    pystray = None
    Image = None
    ImageDraw = None

if sys.platform.startswith("linux"):
    # O GTK (usado pelo pystray) ativa o locale do usuário; com vírgula decimal
    # o Tk passa a recusar medidas como "2.4".
    locale.setlocale(locale.LC_NUMERIC, "C")

STATE_COLORS = {
    "idle": "#2563EB",
    "recording": "#DC2626",
    "processing": "#D97706",
    "success": "#10B981",
    "error": "#B91C1C",
}

STATE_LABELS = {
    "idle": "pronto",
    "recording": "gravando",
    "processing": "transcrevendo",
    "success": "copiado",
    "error": "erro",
}


def available() -> bool:
    return pystray is not None and Image is not None


def build_image(color: str, size: int = 64):
    """Desenha (com Pillow) a bolinha com microfone usada no tray e na janela."""
    if Image is None:
        return None
    scale = size / 64.0
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)

    def s(*values: float) -> tuple[float, ...]:
        return tuple(value * scale for value in values)

    draw.ellipse(s(2, 2, 62, 62), fill=color)
    # corpo do microfone
    draw.rounded_rectangle(s(27, 13, 37, 36), radius=max(2, int(5 * scale)), fill="white")
    # arco do suporte
    draw.arc(s(20, 21, 44, 45), start=0, end=180, fill="white", width=max(2, int(3 * scale)))
    # haste e base
    draw.line(s(32, 45, 32, 51), fill="white", width=max(2, int(3 * scale)))
    draw.line(s(25, 52, 39, 52), fill="white", width=max(2, int(3 * scale)))
    return image


class TrayIcon:
    """Envolve o pystray rodando numa thread própria (nunca chama o Tk direto)."""

    def __init__(
        self,
        *,
        on_show: Callable[[], None],
        on_toggle: Callable[[], None],
        on_settings: Callable[[], None],
        on_copy: Callable[[], None],
        on_quit: Callable[[], None],
        state_provider: Callable[[], str],
        hotkey_label: str = "",
    ) -> None:
        self._on_show = on_show
        self._on_toggle = on_toggle
        self._on_settings = on_settings
        self._on_copy = on_copy
        self._on_quit = on_quit
        self._state_provider = state_provider
        self._hotkey_label = hotkey_label

        self._icon: "pystray.Icon | None" = None
        self._thread: threading.Thread | None = None
        self._images: dict[str, object] = {}
        self.state = "idle"

        for name, color in STATE_COLORS.items():
            image = build_image(color)
            if image is not None:
                self._images[name] = image

    # ------------------------------------------------------------------ menu
    def _toggle_text(self, _item=None) -> str:
        if self._state_provider() == "recording":
            return "Parar gravação"
        extra = f" ({self._hotkey_label})" if self._hotkey_label else ""
        return f"Gravar{extra}"

    def _build_menu(self):
        item = pystray.MenuItem
        return pystray.Menu(
            item("Abrir painel", lambda *_: self._on_show(), default=True),
            item(self._toggle_text, lambda *_: self._on_toggle()),
            pystray.Menu.SEPARATOR,
            item("Configurações…", lambda *_: self._on_settings()),
            item("Copiar último texto", lambda *_: self._on_copy()),
            pystray.Menu.SEPARATOR,
            item("Sair", lambda *_: self._on_quit()),
        )

    # ----------------------------------------------------------------- ciclo
    def start(self) -> bool:
        if not available():
            return False
        if self._icon is not None:
            return True
        self._icon = pystray.Icon(
            "MyStt",
            icon=self._images.get("idle"),
            title="MyStt — pronto",
            menu=self._build_menu(),
        )
        self._thread = threading.Thread(
            target=self._run, name="mystt-tray", daemon=True
        )
        self._thread.start()
        return True

    def _run(self) -> None:
        try:
            assert self._icon is not None
            self._icon.run()
        except Exception:
            self._icon = None

    def set_state(self, state: str) -> None:
        self.state = state
        icon = self._icon
        if icon is None:
            return
        image = self._images.get(state) or self._images.get("idle")
        try:
            if image is not None:
                icon.icon = image
            icon.title = f"MyStt — {STATE_LABELS.get(state, state)}"
            icon.update_menu()
        except Exception:
            pass

    def set_hotkey_label(self, label: str) -> None:
        self._hotkey_label = label
        if self._icon is not None:
            try:
                self._icon.update_menu()
            except Exception:
                pass

    def stop(self) -> None:
        icon = self._icon
        self._icon = None
        if icon is not None:
            try:
                icon.stop()
            except Exception:
                pass
