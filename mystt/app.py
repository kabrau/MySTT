from __future__ import annotations

import ctypes
import io
import base64
import queue
import sys
import threading
import time
import tkinter as tk
import traceback
from tkinter import messagebox, ttk

import pyperclip

from . import tray_icon, winput
from .autostart import disable as autostart_disable
from .autostart import enable as autostart_enable
from .autostart import is_enabled as autostart_is_enabled
from .config import (
    DATA_DIR,
    DEFAULT_REFINE_PROMPT,
    LANGUAGE_CODES,
    REFINE_MODELS,
    STT_MODELS,
    AppConfig,
    load_config,
    normalize_language,
    save_config,
)
from .floating import FloatingButton
from .hotkey import HotkeyError, HotkeyManager, format_hotkey, parse_hotkey, vk_to_name
from .model_picker import ModelPickerDialog
from .model_stats import latencies as measured_latencies
from .openrouter import (
    OpenRouterError,
    fetch_stt_models,
    fetch_text_catalog,
    refine_text,
    transcribe_audio,
)
from .recorder import AudioRecorder, list_input_devices, play_tone
from .theme import (
    AMBER,
    BG,
    BLUE,
    BLUE_HOVER,
    BORDER,
    CARD,
    CARD_ALT,
    GRAY_BTN,
    GRAY_BTN_HOVER,
    GREEN,
    MUTED,
    RED,
    RED_HOVER,
    TEXT,
    UI_FONT,
)
from .winui import enable_dark_title_bar, grab_modal, hide_from_taskbar, make_borderless

if sys.platform == "win32":
    import winsound
    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    _user32.GetAsyncKeyState.restype = ctypes.c_short
else:
    winsound = None
    _user32 = None

if sys.platform.startswith("linux"):
    from . import x11
else:
    x11 = None

# Paleta escura minimalista (definida em theme.py)

HOTKEY_FALLBACKS = ("ctrl+alt+space", "win+alt+space", "win+shift+g")

LOG_PATH = DATA_DIR / "mystt_error.log"

# Ícones da fonte Segoe MDL2 Assets (presente no Windows 10/11)
ICON_MIC = "\uE720"
ICON_STOP = "\uE71A"
ICON_SPIN = "\uE895"
ICON_CANCEL = "\uE711"
ICON_MINIMIZE = "\uE921"
ICON_PIN = "\uE718"
ICON_PINNED = "\uE840"
ICON_SETTINGS = "\uE713"
ICON_FONT = "Segoe MDL2 Assets"
if sys.platform != "win32":
    # Símbolos Unicode comuns: a fonte de ícones da Microsoft não existe aqui
    ICON_MIC = "●"
    ICON_STOP = "■"
    ICON_SPIN = "↻"
    ICON_CANCEL = "✕"
    ICON_MINIMIZE = "–"
    ICON_PIN = "△"
    ICON_PINNED = "▲"
    ICON_SETTINGS = "⚙"
    ICON_FONT = "DejaVu Sans"

SYSTEM_NAME = "Windows" if sys.platform == "win32" else "sistema"


class ActionButton(tk.Frame):
    """Botão grande com ícone vetorial + texto, com estados de cor e hover."""

    def __init__(self, parent: tk.Widget, icon: str, text: str, command, color: str = BLUE,
                 hover: str = BLUE_HOVER, width: int = 250, height: int = 50) -> None:
        super().__init__(parent, bg=color, highlightthickness=0, bd=0, cursor="hand2",
                         width=width, height=height)
        self.pack_propagate(False)

        self._command = command
        self._color = color
        self._hover = hover
        self._enabled = True

        inner = tk.Frame(self, bg=color)
        inner.place(relx=0.5, rely=0.5, anchor="center")

        self._icon = tk.Label(inner, text=icon, bg=color, fg=TEXT,
                              font=(ICON_FONT, 16))
        self._icon.pack(side="left", padx=(0, 9))
        self._label = tk.Label(inner, text=text, bg=color, fg=TEXT,
                               font=(UI_FONT, 11, "bold"))
        self._label.pack(side="left")

        self._inner = inner
        for widget in (self, inner, self._icon, self._label):
            widget.bind("<Button-1>", self._on_click)
            widget.bind("<Enter>", self._on_enter)
            widget.bind("<Leave>", self._on_leave)

    def _paint(self, color: str) -> None:
        self.configure(bg=color)
        self._inner.configure(bg=color)
        self._icon.configure(bg=color)
        self._label.configure(bg=color)

    def _on_click(self, _event: tk.Event) -> None:
        if self._enabled:
            self._command()

    def _on_enter(self, _event: tk.Event) -> None:
        if self._enabled:
            self._paint(self._hover)

    def _on_leave(self, _event: tk.Event) -> None:
        self._paint(self._color)

    def apply(self, icon: str | None = None, text: str | None = None,
              color: str | None = None, hover: str | None = None,
              enabled: bool | None = None) -> None:
        if icon is not None:
            self._icon.configure(text=icon)
        if text is not None:
            self._label.configure(text=text)
        if color is not None:
            self._color = color
        if hover is not None:
            self._hover = hover
        if enabled is not None:
            self._enabled = enabled
            self.configure(cursor="hand2" if enabled else "arrow")
            fg = TEXT if enabled else "#CBD5E1"
            self._icon.configure(fg=fg)
            self._label.configure(fg=fg)
        self._paint(self._color)


def _enable_windows_dpi_awareness() -> None:
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def _enable_dark_title_bar(window: tk.Misc) -> None:
    """Barra de título escura (delegado para winui)."""
    enable_dark_title_bar(window)

def _beep_async(freq: int, duration_ms: int, volume: float = 0.3) -> None:
    def _run() -> None:
        try:
            if winsound is not None:
                winsound.Beep(freq, duration_ms)
            else:
                play_tone(freq, duration_ms, volume)
        except Exception:
            pass

    threading.Thread(target=_run, daemon=True).start()


def _log_exception(context: str) -> None:
    try:
        with LOG_PATH.open("a", encoding="utf-8") as fh:
            fh.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {context}\n")
            traceback.print_exc(file=fh)
    except Exception:
        pass


def _key_down(vk: int) -> bool:
    if _user32 is None:
        return False
    try:
        return bool(_user32.GetAsyncKeyState(vk) & 0x8000)
    except Exception:
        return False


class HotkeyCaptureDialog(tk.Toplevel):
    """Pequena janela que captura a combinação de teclas pressionada."""

    def __init__(self, parent: tk.Toplevel | tk.Tk, initial: str, parent_app: "MySttApp") -> None:
        super().__init__(parent)
        self.parent_app = parent_app
        self.result: str | None = None
        self._combo: str | None = None

        self.title("Capturar atalho — MyStt")
        self.configure(bg=BG)
        self.resizable(False, False)
        self.attributes("-topmost", True)

        box = tk.Frame(self, bg=BG, padx=20, pady=16)
        box.pack(fill="both", expand=True)

        tk.Label(
            box,
            text="Pressione a combinação desejada",
            bg=BG,
            fg=TEXT,
            font=(UI_FONT, 11, "bold"),
        ).pack(anchor="w")

        tk.Label(
            box,
            text="Ex.: Win + Shift + Espaço, ou Ctrl + Alt + M. Precisa ter ao menos\n"
                 "um modificador (Win, Ctrl, Alt, Shift). Esc cancela.",
            bg=BG,
            fg=MUTED,
            font=(UI_FONT, 9),
            justify="left",
        ).pack(anchor="w", pady=(4, 10))

        self.preview = tk.Label(
            box,
            text=format_hotkey(initial),
            bg=CARD,
            fg=TEXT,
            font=(UI_FONT, 13, "bold"),
            padx=14,
            pady=10,
        )
        self.preview.pack(fill="x")

        self.hint = tk.Label(
            box,
            text="Aguardando…",
            bg=BG,
            fg=MUTED,
            font=(UI_FONT, 8),
        )
        self.hint.pack(anchor="w", pady=(6, 12))

        buttons = tk.Frame(box, bg=BG)
        buttons.pack(fill="x")

        tk.Button(
            buttons,
            text="Cancelar",
            command=lambda: self._close(None),
            bg=GRAY_BTN,
            fg=TEXT,
            activebackground=GRAY_BTN_HOVER,
            activeforeground=TEXT,
            relief="flat",
            padx=14,
            pady=5,
            cursor="hand2",
            font=(UI_FONT, 9),
        ).pack(side="right", padx=(8, 0))

        self.ok_btn = tk.Button(
            buttons,
            text="Usar este atalho",
            command=self._confirm,
            bg=BLUE,
            fg=TEXT,
            activebackground=BLUE_HOVER,
            activeforeground=TEXT,
            relief="flat",
            padx=14,
            pady=5,
            cursor="hand2",
            font=(UI_FONT, 9, "bold"),
            state="disabled",
        )
        self.ok_btn.pack(side="right")

        self.bind("<KeyPress>", self._on_key)
        self.bind("<Escape>", lambda _e: self._close(None))
        self.bind("<Return>", lambda _e: self._confirm())

        self.update_idletasks()
        px = parent.winfo_rootx()
        py = parent.winfo_rooty()
        self.geometry(f"+{px + 60}+{py + 120}")

        # Garante que o atalho global atual não engula a combinação digitada
        self.parent_app.suspend_hotkey()
        grab_modal(self)
        self.after(120, self._grab_focus)
        self.after(140, lambda: _enable_dark_title_bar(self))

    def _grab_focus(self) -> None:
        try:
            self.focus_force()
        except Exception:
            pass

    def _on_key(self, event: tk.Event) -> None:
        code = int(event.keycode)
        name = x11.key_name(code) if x11 is not None else vk_to_name(code)
        if name is None:
            return  # tecla modificadora isolada

        mods: list[str] = []
        if x11 is not None:
            mods = x11.modifiers_from_state(int(event.state))
        else:
            if _key_down(0x5B) or _key_down(0x5C):
                mods.append("win")
            if _key_down(0x11):
                mods.append("ctrl")
            if _key_down(0x12):
                mods.append("alt")
            if _key_down(0x10):
                mods.append("shift")
        if x11 is not None and not mods and name in ("esc", "enter"):
            return  # tratadas pelos binds de cancelar/confirmar

        if not mods and not name.startswith("f"):
            self.hint.configure(
                text="Use pelo menos um modificador (Win, Ctrl, Alt ou Shift).",
                fg=AMBER,
            )
            return

        combo = "+".join(mods + [name])
        try:
            parse_hotkey(combo)
        except HotkeyError as exc:
            self.hint.configure(text=str(exc), fg=AMBER)
            return

        self._combo = combo
        self.preview.configure(text=format_hotkey(combo), fg=GREEN)
        self.hint.configure(text="Combinação capturada. Pressione Enter ou clique em Usar.",
                            fg=MUTED)
        self.ok_btn.configure(state="normal")

    def _confirm(self) -> None:
        if self._combo:
            self._close(self._combo)

    def _close(self, result: str | None) -> None:
        self.result = result
        try:
            self.grab_release()
        except Exception:
            pass
        try:
            self.parent_app.resume_hotkey()
        except Exception:
            pass
        self.destroy()


class SettingsDialog(tk.Toplevel):
    def __init__(self, parent: MySttApp) -> None:
        super().__init__(parent.root)
        self.parent_app = parent
        self.config_obj = parent.config

        self.title("Configurações — MyStt")
        self.configure(bg=BG)
        self.resizable(False, False)
        self.attributes("-topmost", True)
        hide_from_taskbar(self)

        if parent.root.winfo_viewable():
            self.transient(parent.root)

        self.devices = list_input_devices()
        self._models_queue: queue.Queue = queue.Queue()
        self._fetching_models = False
        self._price_map: dict[str, tuple[float, float]] = {}
        self._latency: dict[str, float] = measured_latencies()
        parent._modal_open = True
        self._build_ui()
        self.after(80, self._finish_open)
        self.after(400, self._refresh_models)
        self.bind("<Destroy>", self._on_destroy_event)

    def _on_destroy_event(self, event: tk.Event) -> None:
        if event.widget is self:
            try:
                self.parent_app._modal_open = False
            except Exception:
                pass

    def destroy(self) -> None:
        try:
            self.parent_app._modal_open = False
        except Exception:
            pass
        super().destroy()

    def _finish_open(self) -> None:
        grab_modal(self)
        self._center()
        self.focus_force()
        _enable_dark_title_bar(self)

    def _center(self) -> None:
        self.update_idletasks()
        w = self.winfo_width()
        h = self.winfo_height()
        if self.parent_app.root.winfo_viewable():
            px = self.parent_app.root.winfo_rootx()
            py = self.parent_app.root.winfo_rooty()
            pw = self.parent_app.root.winfo_width()
            ph = self.parent_app.root.winfo_height()
            x = max(20, px + (pw - w) // 2)
            y = max(20, py + (ph - h) // 2)
        else:
            x = max(20, (self.winfo_screenwidth() - w) // 2)
            y = max(20, (self.winfo_screenheight() - h) // 2)
        self.geometry(f"+{x}+{y}")

    # ------------------------------------------------------------------ utils
    def _label(self, parent: tk.Widget, text: str) -> tk.Label:
        return tk.Label(parent, text=text, bg=BG, fg=MUTED, font=(UI_FONT, 9))

    def _section(self, parent: tk.Widget, text: str) -> tk.Label:
        return tk.Label(parent, text=text.upper(), bg=BG, fg="#6B7280",
                        font=(UI_FONT, 8, "bold"))

    def _check(self, parent: tk.Widget, text: str, var: tk.BooleanVar) -> tk.Checkbutton:
        return tk.Checkbutton(
            parent,
            text=text,
            variable=var,
            bg=BG,
            fg=TEXT,
            selectcolor=CARD,
            activebackground=BG,
            activeforeground=TEXT,
            font=(UI_FONT, 9),
            anchor="w",
            cursor="hand2",
        )

    def _entry(self, parent: tk.Widget, var: tk.StringVar, **kw) -> tk.Entry:
        return tk.Entry(
            parent,
            textvariable=var,
            bg=CARD,
            fg=TEXT,
            insertbackground=TEXT,
            readonlybackground=CARD,
            relief="flat",
            highlightthickness=1,
            highlightbackground=BORDER,
            highlightcolor=BLUE,
            disabledbackground=CARD,
            disabledforeground=MUTED,
            font=(UI_FONT, 10),
            **kw,
        )

    def _combo(self, parent: tk.Widget, var: tk.StringVar, values, **kw) -> ttk.Combobox:
        return ttk.Combobox(
            parent,
            textvariable=var,
            values=list(values),
            style="Dark.TCombobox",
            font=(UI_FONT, 9),
            **kw,
        )

    def _link_button(self, parent: tk.Widget, text: str, command) -> tk.Button:
        return tk.Button(
            parent,
            text=text,
            command=command,
            bg=BG,
            fg="#60A5FA",
            activebackground=BG,
            activeforeground="#93C5FD",
            relief="flat",
            bd=0,
            cursor="hand2",
            font=(UI_FONT, 8, "underline"),
        )

    # ------------------------------------------------------ lista de modelos
    def _refresh_models(self) -> None:
        if self._fetching_models:
            return
        self._fetching_models = True
        self.model_hint.configure(text="Buscando a lista atual de modelos na OpenRouter…",
                                  fg=AMBER)
        current_refine = self.refine_model_var.get().strip()
        threading.Thread(
            target=self._fetch_models_worker,
            args=(current_refine, self._max_price()),
            daemon=True,
        ).start()
        self._poll_models()

    def _max_price(self) -> float:
        raw = self.max_price_var.get().strip().replace(",", ".")
        try:
            value = float(raw)
        except ValueError:
            return 0.0
        return max(0.0, value)

    def _fetch_models_worker(self, current_refine: str, max_price: float) -> None:
        stt: list[str] | None = None
        text: list[str] | None = None
        prices: dict[str, tuple[float, float]] = {}
        error = ""
        try:
            stt = fetch_stt_models()
        except OpenRouterError as exc:
            error = str(exc)
        try:
            text, prices = fetch_text_catalog(
                limit=80,
                include=[current_refine] + list(REFINE_MODELS),
                max_input_price=max_price if max_price > 0 else None,
            )
        except OpenRouterError as exc:
            error = error or str(exc)
        self._models_queue.put((stt, text, prices, error))

    def _poll_models(self) -> None:
        if not self.winfo_exists():
            return
        try:
            stt, text, prices, error = self._models_queue.get_nowait()
        except queue.Empty:
            self.after(150, self._poll_models)
            return
        self._apply_models(stt, text, prices, error)

    def _apply_models(self, stt: list[str] | None, text: list[str] | None,
                      prices: dict[str, tuple[float, float]], error: str) -> None:
        self._fetching_models = False
        if not self.winfo_exists():
            return

        current_stt = self.stt_model_var.get().strip()
        current_refine = self.refine_model_var.get().strip()

        if prices:
            self._price_map = prices

        if stt:
            values = list(stt)
            if current_stt and current_stt not in values:
                values.insert(0, current_stt)
            self.stt_combo.configure(values=values)
        if text:
            values = list(text)
            if current_refine and current_refine not in values:
                # Só coloca o modelo atual na lista se ele respeitar o teto de preço
                price = self._price_map.get(current_refine)
                limite = self._max_price()
                if price is not None and (limite <= 0 or price[0] <= limite):
                    values.insert(0, current_refine)
            self.refine_combo.configure(values=values)

        if stt and text:
            limite = self._max_price()
            filtro = (
                f" Mostrando só modelos até US$ {limite:.2f}/M de entrada.".replace(".", ",")
                if limite > 0 else ""
            )
            self.model_hint.configure(
                text=f"{len(stt)} modelos de transcrição e {len(text)} de texto carregados."
                     f"{filtro} Pode digitar qualquer ID, mesmo os que não estão na lista.",
                fg=GREEN,
            )
        elif error:
            self.model_hint.configure(
                text=f"Não consegui atualizar a lista ({error}). "
                     "Você ainda pode digitar o ID do modelo manualmente.",
                fg=AMBER,
            )
        self._update_price_hint()

    def _open_model_picker(self) -> None:
        dialog = ModelPickerDialog(
            self,
            api_key=self.api_key_var.get().strip(),
            max_price=self._max_price(),
            current=self.refine_model_var.get().strip(),
            on_choose=self._set_refine_model,
        )
        self.wait_window(dialog)
        self._latency = measured_latencies()
        self._update_price_hint()

    def _set_refine_model(self, model: str) -> None:
        self.refine_model_var.set(model)
        self._update_price_hint()

    def _update_price_hint(self, _event=None) -> None:
        if not hasattr(self, "refine_price_label"):
            return
        model = self.refine_model_var.get().strip()
        if not model or not self._price_map:
            self.refine_price_label.configure(text="")
            return

        price = self._price_map.get(model)
        if price is None:
            self.refine_price_label.configure(
                text=f"Esse ID não está no catálogo da OpenRouter — confira antes de salvar.",
                fg=AMBER,
            )
            return

        pin, pout = price
        if pin == 0 and pout == 0:
            self.refine_price_label.configure(
                text="Modelo gratuito (pode ter limite de uso/velocidade).", fg="#6B7280"
            )
            return

        pin_txt = f"{pin:.2f}".replace(".", ",")
        pout_txt = f"{pout:.2f}".replace(".", ",")
        text = (
            f"Custo deste modelo: US$ {pin_txt} / milhão de tokens de entrada e "
            f"US$ {pout_txt} de saída — uma revisão custa fração de centavo."
        )

        limite = self._max_price()
        if limite > 0 and pin > limite:
            limite_txt = f"{limite:.2f}".replace(".", ",")
            self.refine_price_label.configure(
                text=f"{text}  (Acima do seu limite de US$ {limite_txt}/M.)",
                fg=AMBER,
            )
            return

        ms = self._latency.get(model)
        if ms:
            text += f"  Latência medida: {ms:.0f} ms."
        self.refine_price_label.configure(text=text, fg="#6B7280")

    # --------------------------------------------------------------------- UI
    def _build_ui(self) -> None:
        container = tk.Frame(self, bg=BG, padx=16, pady=12)
        container.pack(fill="both", expand=True)

        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure(
            "Dark.TCombobox",
            fieldbackground=CARD,
            background=CARD_ALT,
            foreground=TEXT,
            arrowcolor=TEXT,
            bordercolor=BORDER,
            lightcolor=BORDER,
            darkcolor=BORDER,
            selectbackground=CARD,
            selectforeground=TEXT,
            padding=3,
        )
        style.map(
            "Dark.TCombobox",
            fieldbackground=[("readonly", CARD), ("disabled", CARD)],
            foreground=[("readonly", TEXT), ("disabled", MUTED)],
            selectbackground=[("readonly", CARD)],
            selectforeground=[("readonly", TEXT)],
            background=[("readonly", CARD_ALT), ("active", CARD_ALT)],
            arrowcolor=[("readonly", TEXT), ("disabled", MUTED)],
        )
        self.option_add("*TCombobox*Listbox.background", CARD)
        self.option_add("*TCombobox*Listbox.foreground", TEXT)
        self.option_add("*TCombobox*Listbox.selectBackground", BLUE)
        self.option_add("*TCombobox*Listbox.selectForeground", TEXT)

        # ---------------------------------------------------------- API Key
        self._label(container, "API Key da OpenRouter").pack(anchor="w")
        key_row = tk.Frame(container, bg=BG)
        key_row.pack(fill="x", pady=(4, 9))

        self.api_key_var = tk.StringVar(value=self.config_obj.api_key)
        self.api_entry = self._entry(key_row, self.api_key_var, show="•", width=40)
        self.api_entry.pack(side="left", fill="x", expand=True, ipady=4)

        self.show_key_var = tk.BooleanVar(value=False)
        tk.Checkbutton(
            key_row,
            text="Mostrar",
            variable=self.show_key_var,
            command=self._toggle_key_visibility,
            bg=BG,
            fg=MUTED,
            selectcolor=CARD,
            activebackground=BG,
            activeforeground=TEXT,
            font=(UI_FONT, 9),
            cursor="hand2",
        ).pack(side="left", padx=(8, 0))

        # ---------------------------------------------------------- Microfone
        self._label(container, "Microfone").pack(anchor="w")
        device_labels = [name for _, name in self.devices]
        selected_device_label = device_labels[0]
        for dev_id, name in self.devices:
            if dev_id == self.config_obj.input_device:
                selected_device_label = name
                break
        self.device_var = tk.StringVar(value=selected_device_label)
        self._combo(container, self.device_var, device_labels, state="readonly").pack(
            fill="x", pady=(4, 9)
        )

        # -------------------------------------------------- Transcrição (modelo)
        model_header = tk.Frame(container, bg=BG)
        model_header.pack(fill="x")
        self._label(model_header, "Modelo de transcrição (OpenRouter)").pack(side="left")
        self._link_button(model_header, "Atualizar lista", self._refresh_models).pack(side="right")

        row_stt = tk.Frame(container, bg=BG)
        row_stt.pack(fill="x", pady=(4, 4))

        col_model = tk.Frame(row_stt, bg=BG)
        col_model.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self.stt_model_var = tk.StringVar(value=self.config_obj.stt_model)
        self.stt_combo = self._combo(col_model, self.stt_model_var, STT_MODELS)
        self.stt_combo.pack(fill="x")

        col_lang = tk.Frame(row_stt, bg=BG)
        col_lang.pack(side="left")
        self._label(col_lang, "Idioma").pack(anchor="w", pady=(0, 2))
        self.lang_var = tk.StringVar(value=self.config_obj.language or "auto")
        self._combo(col_lang, self.lang_var, LANGUAGE_CODES, width=10).pack()

        self.model_hint = tk.Label(
            container,
            text="Pode digitar qualquer ID de modelo da OpenRouter. "
                 "Idioma: código ISO (pt, en, es…) ou 'auto'. "
                 "'Atualizar lista' busca o catálogo atual direto da OpenRouter.",
            bg=BG,
            fg="#6B7280",
            font=(UI_FONT, 8),
            anchor="w",
            justify="left",
            wraplength=490,
        )
        self.model_hint.pack(fill="x", pady=(0, 9))

        # ---------------------------------------------------------- Ajuste IA
        self.enable_refine_var = tk.BooleanVar(value=self.config_obj.enable_refine)
        self._check(container, "Ajustar pontuação e limpar vícios de fala com IA",
                    self.enable_refine_var).pack(fill="x", pady=(0, 4))

        prompt_header = tk.Frame(container, bg=BG)
        prompt_header.pack(fill="x", pady=(2, 0))
        self._label(prompt_header, "Modelo de ajuste (LLM) e instruções").pack(side="left")
        self._link_button(prompt_header, "Restaurar padrão", self._reset_prompt).pack(side="right")
        self._link_button(prompt_header, "Atualizar lista  ·  ",
                          self._refresh_models).pack(side="right")

        self.refine_model_var = tk.StringVar(value=self.config_obj.refine_model)
        refine_row = tk.Frame(container, bg=BG)
        refine_row.pack(fill="x", pady=(4, 2))
        self.refine_combo = self._combo(refine_row, self.refine_model_var, REFINE_MODELS)
        self.refine_combo.pack(side="left", fill="x", expand=True)
        tk.Button(
            refine_row,
            text="Preços e latência…",
            command=self._open_model_picker,
            bg=CARD_ALT,
            fg=TEXT,
            activebackground=GRAY_BTN_HOVER,
            activeforeground=TEXT,
            relief="flat",
            padx=10,
            pady=3,
            cursor="hand2",
            font=(UI_FONT, 8),
        ).pack(side="left", padx=(6, 0))

        self.refine_price_label = tk.Label(
            container,
            text="",
            bg=BG,
            fg="#6B7280",
            font=(UI_FONT, 8),
            anchor="w",
            justify="left",
            wraplength=490,
        )
        self.refine_price_label.pack(fill="x", pady=(0, 2))
        self.refine_combo.bind("<<ComboboxSelected>>", self._update_price_hint)
        self.refine_combo.bind("<KeyRelease>", self._update_price_hint)

        limit_row = tk.Frame(container, bg=BG)
        limit_row.pack(fill="x", pady=(0, 6))

        self._label(limit_row, "Na lista, mostrar só modelos até").pack(side="left")
        self.max_price_var = tk.StringVar(
            value=f"{self.config_obj.max_refine_price:.2f}".replace(".", ",")
        )
        price_entry = self._entry(limit_row, self.max_price_var, width=6)
        price_entry.pack(side="left", padx=(6, 4), ipady=1)
        self._label(limit_row, "US$ / milhão de tokens de entrada").pack(side="left")
        price_entry.bind("<Return>", lambda _e: self._refresh_models())
        price_entry.bind("<FocusOut>", lambda _e: self._refresh_models())

        self.prompt_text = tk.Text(
            container,
            height=4,
            wrap="word",
            bg=CARD,
            fg=TEXT,
            insertbackground=TEXT,
            relief="flat",
            highlightthickness=1,
            highlightbackground=BORDER,
            highlightcolor=BLUE,
            font=(UI_FONT, 9),
            padx=8,
            pady=6,
        )
        self.prompt_text.insert("1.0", self.config_obj.refine_prompt)
        self.prompt_text.pack(fill="x", pady=(0, 10))

        # -------------------------------------------------------- Atalho global
        self._section(container, "Atalho global").pack(anchor="w", pady=(2, 2))

        self.hotkey_enabled_var = tk.BooleanVar(value=self.config_obj.hotkey_enabled)
        self._check(container, "Ativar atalho para gravar sem focar o MyStt",
                    self.hotkey_enabled_var).pack(fill="x", pady=(0, 4))

        hotkey_row = tk.Frame(container, bg=BG)
        hotkey_row.pack(fill="x", pady=(0, 10))

        self._hotkey_raw = self.config_obj.hotkey or "ctrl+shift+enter"
        self.hotkey_var = tk.StringVar(value=format_hotkey(self._hotkey_raw))
        self.hotkey_entry = self._entry(hotkey_row, self.hotkey_var, state="readonly", width=24)
        self.hotkey_entry.pack(side="left", fill="x", expand=True, ipady=4)

        tk.Button(
            hotkey_row,
            text="Capturar…",
            command=self._capture_hotkey,
            bg=CARD_ALT,
            fg=TEXT,
            activebackground=GRAY_BTN_HOVER,
            activeforeground=TEXT,
            relief="flat",
            padx=10,
            pady=3,
            cursor="hand2",
            font=(UI_FONT, 9),
        ).pack(side="left", padx=(8, 0))

        # ------------------------------------------------------------ Janela
        self._section(container, "Janela e colagem").pack(anchor="w", pady=(2, 2))

        self.floating_var = tk.BooleanVar(value=self.config_obj.show_floating_button)
        self._check(container, "Mostrar botão flutuante no canto da tela",
                    self.floating_var).pack(fill="x")

        self.tray_var = tk.BooleanVar(value=self.config_obj.show_tray_icon)
        self._check(container, "Mostrar ícone na bandeja (perto do relógio)",
                    self.tray_var).pack(fill="x")

        self.panel_start_var = tk.BooleanVar(value=self.config_obj.show_panel_on_start)
        self._check(container, "Abrir o painel ao iniciar", self.panel_start_var).pack(fill="x")

        self.auto_paste_var = tk.BooleanVar(value=self.config_obj.auto_paste)
        self._check(container, "Colar automaticamente no app anterior (além de copiar)",
                    self.auto_paste_var).pack(fill="x")

        self.autostart_var = tk.BooleanVar(value=autostart_is_enabled())
        self._check(container, f"Iniciar automaticamente com o {SYSTEM_NAME}",
                    self.autostart_var).pack(fill="x")

        prefs_row = tk.Frame(container, bg=BG)
        prefs_row.pack(fill="x", pady=(2, 12))

        self.topmost_var = tk.BooleanVar(value=self.config_obj.always_on_top)
        self._check(prefs_row, "Manter no topo", self.topmost_var).pack(side="left")

        self.sounds_var = tk.BooleanVar(value=self.config_obj.play_sounds)
        self._check(prefs_row, "Sons discretos", self.sounds_var).pack(side="left", padx=(16, 0))

        # ------------------------------------------------------------ Botões
        btn_row = tk.Frame(container, bg=BG)
        btn_row.pack(fill="x")

        tk.Button(
            btn_row,
            text="Cancelar",
            command=self._cancel,
            bg=GRAY_BTN,
            fg=TEXT,
            activebackground=GRAY_BTN_HOVER,
            activeforeground=TEXT,
            relief="flat",
            padx=14,
            pady=6,
            cursor="hand2",
            font=(UI_FONT, 9),
        ).pack(side="right", padx=(8, 0))

        tk.Button(
            btn_row,
            text="Salvar",
            command=self._save,
            bg=BLUE,
            fg=TEXT,
            activebackground=BLUE_HOVER,
            activeforeground=TEXT,
            relief="flat",
            padx=18,
            pady=6,
            cursor="hand2",
            font=(UI_FONT, 9, "bold"),
        ).pack(side="right")

    # --------------------------------------------------------------- handlers
    def _toggle_key_visibility(self) -> None:
        self.api_entry.configure(show="" if self.show_key_var.get() else "•")

    def _reset_prompt(self) -> None:
        self.prompt_text.delete("1.0", "end")
        self.prompt_text.insert("1.0", DEFAULT_REFINE_PROMPT)

    def _capture_hotkey(self) -> None:
        dlg = HotkeyCaptureDialog(self, self._hotkey_raw, self.parent_app)
        self.wait_window(dlg)
        if dlg.result:
            self._hotkey_raw = dlg.result
            self.hotkey_var.set(format_hotkey(dlg.result))
            self.hotkey_enabled_var.set(True)
        else:
            self.parent_app.resume_hotkey()

    def _cancel(self) -> None:
        self.parent_app.resume_hotkey()
        self.destroy()

    def _save(self) -> None:
        combo = self._hotkey_raw.strip()
        if self.hotkey_enabled_var.get():
            try:
                parse_hotkey(combo)
            except HotkeyError as exc:
                messagebox.showwarning("Atalho inválido", str(exc), parent=self)
                return

        if not self.floating_var.get() and not self.hotkey_enabled_var.get():
            messagebox.showwarning(
                "Fique com um caminho de acesso",
                "Ative pelo menos o botão flutuante ou o atalho global, "
                "senão você precisará sempre abrir o painel para gravar.",
                parent=self,
            )
            return

        selected_dev_name = self.device_var.get()
        selected_dev_id: int | None = None
        for dev_id, name in self.devices:
            if name == selected_dev_name:
                selected_dev_id = dev_id
                break

        selected_lang_code = normalize_language(self.lang_var.get())

        self.config_obj.api_key = self.api_key_var.get().strip()
        self.config_obj.input_device = selected_dev_id
        self.config_obj.stt_model = self.stt_model_var.get().strip() or STT_MODELS[0]
        self.config_obj.language = selected_lang_code
        self.config_obj.enable_refine = self.enable_refine_var.get()
        self.config_obj.refine_model = self.refine_model_var.get().strip() or REFINE_MODELS[0]
        self.config_obj.max_refine_price = self._max_price()
        self.config_obj.refine_prompt = (
            self.prompt_text.get("1.0", "end").strip() or DEFAULT_REFINE_PROMPT
        )
        self.config_obj.hotkey = combo or "ctrl+shift+enter"
        self.config_obj.hotkey_enabled = self.hotkey_enabled_var.get()
        self.config_obj.show_floating_button = self.floating_var.get()
        self.config_obj.show_tray_icon = self.tray_var.get()
        self.config_obj.auto_paste = self.auto_paste_var.get()
        self.config_obj.show_panel_on_start = self.panel_start_var.get()
        self.config_obj.always_on_top = self.topmost_var.get()
        self.config_obj.play_sounds = self.sounds_var.get()

        save_config(self.config_obj)

        try:
            if self.autostart_var.get():
                autostart_enable()
            else:
                autostart_disable()
        except OSError as exc:
            messagebox.showwarning(
                "Início automático",
                f"Não consegui atualizar o início automático com o {SYSTEM_NAME}:\n{exc}",
                parent=self,
            )

        self.destroy()
        self.parent_app.apply_config(reload_hotkey=True)
        self.parent_app.report_hotkey_state()
        if not self.config_obj.show_floating_button and not self.parent_app.root.winfo_viewable():
            self.parent_app.show_panel()


class MySttApp:
    def __init__(self) -> None:
        _enable_windows_dpi_awareness()
        self.config: AppConfig = load_config()
        self.recorder = AudioRecorder()
        self.state = "idle"  # idle | recording | processing
        self.last_text = ""
        self.floating: FloatingButton | None = None
        self._tick_job: str | None = None
        self._status_reset_job: str | None = None
        self._last_external_hwnd = 0
        self._paste_target = 0
        self._modal_open = False
        self._drag_offset: tuple[int, int] | None = None
        self._hotkey_queue: queue.Queue = queue.Queue()
        self._ui_queue: queue.Queue = queue.Queue()
        self._hotkey_notice = ""
        self.hotkey = HotkeyManager(lambda: self._hotkey_queue.put(True))
        self.tray: tray_icon.TrayIcon | None = None

        self.root = tk.Tk()
        self.root.title("MyStt")
        self.root.configure(bg=BG)
        self.root.resizable(False, False)
        self.root.protocol("WM_DELETE_WINDOW", self.quit_app)

        # Janela sem barra de título do Windows: sem botão na barra de tarefas,
        # sem Alt+Tab e com aparência 100% escura (a barra é a nossa).
        make_borderless(self.root)
        if x11 is not None:
            # No X11 o Tk desenha uma borda clara de foco em cada widget
            for widget_class in ("Button", "Checkbutton", "Text"):
                self.root.option_add(f"*{widget_class}.highlightThickness", 0)
        self._apply_window_icon()

        self._build_ui()
        self._restore_position()
        self.apply_config(reload_hotkey=True)

        if not self.config.show_panel_on_start:
            self.root.withdraw()

        self.root.bind("<F9>", lambda _e: self.toggle_recording())
        self.root.bind("<space>", self._on_space_key)
        self.root.bind("<Escape>", lambda _e: self.cancel_recording())

        self._tick()
        self._poll_hotkey()
        self._poll_ui()
        self._poll_focus()

        if not self.config.api_key:
            self._set_status("Configure sua API Key da OpenRouter (⚙)", AMBER, toast=True)
            self.root.after(300, self.open_settings)
        else:
            self.report_hotkey_state()

    # --------------------------------------------------------------------- UI
    def _apply_window_icon(self) -> None:
        image = tray_icon.build_image(tray_icon.STATE_COLORS["idle"], size=64)
        if image is None:
            return
        try:
            buffer = io.BytesIO()
            image.save(buffer, format="PNG")
            self._icon_photo = tk.PhotoImage(
                data=base64.b64encode(buffer.getvalue()).decode("ascii")
            )
            self.root.iconphoto(True, self._icon_photo)
        except Exception:
            pass

    def _build_ui(self) -> None:
        border = tk.Frame(self.root, bg=BG, highlightthickness=1,
                          highlightbackground=BORDER)
        border.pack(fill="both", expand=True)

        outer = tk.Frame(border, bg=BG, padx=14, pady=12)
        outer.pack(fill="both", expand=True)

        header = tk.Frame(outer, bg=BG)
        header.pack(fill="x", pady=(0, 10))

        title_label = tk.Label(header, text="MyStt", bg=BG, fg=TEXT,
                               font=(UI_FONT, 11, "bold"))
        title_label.pack(side="left")

        self.model_badge = tk.Label(header, text="", bg=CARD, fg=MUTED,
                                    font=(UI_FONT, 8), padx=7, pady=2)
        self.model_badge.pack(side="left", padx=(8, 0))

        # ✕ esconde o painel (o app continua na bandeja). Sair só pelo menu.
        self.close_btn = self._header_button(header, ICON_CANCEL, self.hide_panel)
        self.close_btn.pack(side="right")

        self.settings_btn = self._header_button(header, ICON_SETTINGS, self.open_settings)
        self.settings_btn.pack(side="right", padx=(0, 6))

        self.pin_btn = self._header_button(header, ICON_PINNED, self.toggle_topmost)
        self.pin_btn.pack(side="right", padx=(0, 6))

        # arrastar a janela pela "barra de título" caseira
        for widget in (header, title_label, self.model_badge):
            widget.bind("<ButtonPress-1>", self._start_drag)
            widget.bind("<B1-Motion>", self._on_drag)
        self.root.bind("<Button-1>", lambda _e: self.root.focus_force(), add="+")

        # Ação principal
        action_row = tk.Frame(outer, bg=BG)
        action_row.pack(fill="x")

        self.record_btn = ActionButton(
            action_row,
            icon=ICON_MIC,
            text="Clique para falar",
            command=self.toggle_recording,
            color=BLUE,
            hover=BLUE_HOVER,
            width=250,
            height=50,
        )
        self.record_btn.pack(side="left", fill="both", expand=True)

        self.cancel_btn = tk.Button(
            action_row,
            text=ICON_CANCEL,
            command=self.cancel_recording,
            bg=GRAY_BTN,
            fg=TEXT,
            activebackground=GRAY_BTN_HOVER,
            activeforeground=TEXT,
            relief="flat",
            width=3,
            height=2,
            cursor="hand2",
            font=(ICON_FONT, 11),
        )

        # Medidor de nível
        self.meter_canvas = tk.Canvas(outer, height=6, bg=CARD,
                                      highlightthickness=0, bd=0)
        self.meter_canvas.pack(fill="x", pady=(8, 6))
        self.meter_bar = self.meter_canvas.create_rectangle(0, 0, 0, 6, fill=RED, width=0)

        # Status
        self.status_label = tk.Label(
            outer,
            text="Pronto. Clique no botão (ou use o atalho), fale e cole com Ctrl+V.",
            bg=BG,
            fg=MUTED,
            font=(UI_FONT, 8),
            anchor="w",
            justify="left",
            wraplength=310,
        )
        self.status_label.pack(fill="x", pady=(0, 8))

        # Prévia
        preview_card = tk.Frame(outer, bg=CARD, highlightthickness=1,
                                highlightbackground=BORDER, padx=8, pady=6)
        preview_card.pack(fill="x")

        preview_header = tk.Frame(preview_card, bg=CARD)
        preview_header.pack(fill="x", pady=(0, 4))

        tk.Label(preview_header, text="Último texto copiado", bg=CARD, fg=MUTED,
                 font=(UI_FONT, 8)).pack(side="left")

        self.copy_again_btn = tk.Button(
            preview_header,
            text="Copiar",
            command=self.copy_last_again,
            bg=CARD_ALT,
            fg=TEXT,
            activebackground=GRAY_BTN_HOVER,
            activeforeground=TEXT,
            relief="flat",
            padx=8,
            pady=1,
            cursor="hand2",
            font=(UI_FONT, 8),
            state="disabled",
        )
        self.copy_again_btn.pack(side="right")

        self.preview_text = tk.Text(
            preview_card,
            height=3,
            width=38,
            wrap="word",
            bg=CARD,
            fg=MUTED,
            relief="flat",
            bd=0,
            font=(UI_FONT, 9),
            state="disabled",
        )
        self.preview_text.pack(fill="x")

    def _header_button(self, parent: tk.Widget, text: str, command) -> tk.Button:        return tk.Button(
            parent,
            text=text,
            command=command,
            bg=CARD,
            fg=TEXT,
            activebackground=CARD_ALT,
            activeforeground=TEXT,
            relief="flat",
            width=3,
            cursor="hand2",
            font=(ICON_FONT, 10),
        )

    def _start_drag(self, event: tk.Event) -> None:
        self._drag_offset = (
            event.x_root - self.root.winfo_x(),
            event.y_root - self.root.winfo_y(),
        )

    def _on_drag(self, event: tk.Event) -> None:
        if self._drag_offset is None:
            return
        x = event.x_root - self._drag_offset[0]
        y = event.y_root - self._drag_offset[1]
        self.root.geometry(f"+{x}+{y}")

    def _restore_position(self) -> None:
        self.root.update_idletasks()
        screen_w = self.root.winfo_screenwidth()
        screen_h = self.root.winfo_screenheight()

        if self.config.window_x is not None and self.config.window_y is not None:
            x = max(0, min(self.config.window_x, screen_w - 120))
            y = max(0, min(self.config.window_y, screen_h - 120))
        else:
            w = self.root.winfo_reqwidth()
            h = self.root.winfo_reqheight()
            x = max(20, screen_w - w - 36)
            y = max(20, screen_h - h - 90)

        self.root.geometry(f"+{x}+{y}")
        # Com overrideredirect o Tk só aplica a posição depois do primeiro map
        self.root.after(60, lambda: self.root.geometry(f"+{x}+{y}"))
        self.root.after(400, lambda: self.root.geometry(f"+{x}+{y}"))

    # ------------------------------------------------------------------ config
    def apply_config(self, reload_hotkey: bool = False) -> None:
        self.root.attributes("-topmost", bool(self.config.always_on_top))
        self._sync_pin_btn()

        short_model = self.config.stt_model.split("/")[-1]
        suffix = " + IA" if self.config.enable_refine else ""
        self.model_badge.configure(text=f"{short_model}{suffix}")

        self._sync_floating()
        self._sync_tray()
        if reload_hotkey:
            self._sync_hotkey()

    def _sync_floating(self) -> None:
        if self.config.show_floating_button:
            if self.floating is None:
                self.floating = FloatingButton(self)
            else:
                self.floating.set_state(self.state)
        elif self.floating is not None:
            self.floating.destroy()
            self.floating = None

    def _sync_tray(self) -> None:
        want_tray = bool(self.config.show_tray_icon) and tray_icon.available()

        if not want_tray:
            if self.tray is not None:
                self.tray.stop()
                self.tray = None
            return

        hotkey_label = (
            format_hotkey(self.config.hotkey) if self.config.hotkey_enabled else ""
        )
        if self.tray is None:
            self.tray = tray_icon.TrayIcon(
                on_show=lambda: self._post_ui(self.show_panel),
                on_toggle=lambda: self._post_ui(self.toggle_recording),
                on_settings=lambda: self._post_ui(self.open_settings),
                on_copy=lambda: self._post_ui(self.copy_last_again),
                on_quit=lambda: self._post_ui(self.quit_app),
                state_provider=lambda: self.state,
                hotkey_label=hotkey_label,
            )
            if not self.tray.start():
                self.tray = None
                self._set_status(
                    "Ícone da bandeja indisponível (rode o instalador de novo para "
                    "instalar pystray e pillow).",
                    AMBER,
                    auto_reset_ms=8000,
                )
                return
        else:
            self.tray.set_hotkey_label(hotkey_label)

        self.tray.set_state(self.state)

    def _sync_hotkey(self) -> None:
        if not self.config.hotkey_enabled:
            self.hotkey.unregister()
            return

        original = self.config.hotkey
        ok, _error = self.hotkey.register(original)
        if ok:
            return

        # Se o atalho escolhido estiver ocupado no PC, tenta alternativas comuns.
        for candidate in HOTKEY_FALLBACKS:
            if candidate == original:
                continue
            if self.hotkey.register(candidate)[0]:
                self.config.hotkey = candidate
                save_config(self.config)
                self._hotkey_notice = (
                    f"O atalho {format_hotkey(original)} já está em uso neste PC. "
                    f"Usei {format_hotkey(candidate)} — troque em ⚙ se preferir."
                )
                return

        self.hotkey.register(original)

    def report_hotkey_state(self) -> None:
        if self._hotkey_notice:
            notice, self._hotkey_notice = self._hotkey_notice, ""
            self._set_status(notice, AMBER, auto_reset_ms=10000, toast=True)
            return
        if not self.config.hotkey_enabled:
            self._set_status("Atalho global desativado. Use o botão flutuante ou o painel.", MUTED)
        elif self.hotkey.ok:
            self._set_status(
                f"Atalho ativo: {format_hotkey(self.config.hotkey)} para gravar/parar.",
                GREEN,
                auto_reset_ms=6000,
            )
        else:
            self._set_status(
                f"Atalho indisponível ({self.hotkey.error}). Use o botão flutuante.",
                AMBER,
                auto_reset_ms=9000,
                toast=True,
            )

    def suspend_hotkey(self) -> None:
        self.hotkey.unregister()

    def resume_hotkey(self) -> None:
        if self.config.hotkey_enabled:
            self._sync_hotkey()

    # ------------------------------------------------------------------ status
    def _set_status(self, message: str, color: str = MUTED,
                    auto_reset_ms: int | None = None, toast: bool = False) -> None:
        if self._status_reset_job is not None:
            self.root.after_cancel(self._status_reset_job)
            self._status_reset_job = None

        self.status_label.configure(text=message, fg=color)

        if toast and self.floating is not None and not self.root.winfo_viewable():
            self.floating.toast(message, color)

        if auto_reset_ms is not None:
            self._status_reset_job = self.root.after(
                auto_reset_ms,
                lambda: self._set_status("Pronto para gravar novamente.", MUTED)
                if self.state == "idle"
                else None,
            )

    def _set_preview(self, text: str) -> None:
        self.last_text = text
        self.preview_text.configure(state="normal", fg=TEXT)
        self.preview_text.delete("1.0", "end")
        self.preview_text.insert("1.0", text)
        self.preview_text.configure(state="disabled")
        self.copy_again_btn.configure(state="normal")

    # ------------------------------------------------------------------ window
    def show_panel(self) -> None:
        self.root.deiconify()
        self.root.lift()
        try:
            self.root.focus_force()
        except Exception:
            pass

    def hide_panel(self) -> None:
        if not self.config.show_floating_button and self.tray is None:
            self.config.show_floating_button = True
            self._sync_floating()
            save_config(self.config)
        self.root.withdraw()
        if self.floating is not None:
            self.floating.toast(
                "Painel escondido. O MyStt continua rodando — clique no microfone, "
                "use o atalho ou o ícone da bandeja. Para encerrar: botão direito → Sair.",
                MUTED,
                6000,
            )
        self._set_status("Painel escondido — o app continua ativo na bandeja.", MUTED)

    def toggle_topmost(self) -> None:
        self.config.always_on_top = not self.config.always_on_top
        save_config(self.config)
        self.root.attributes("-topmost", bool(self.config.always_on_top))
        self._sync_pin_btn()

    def _sync_pin_btn(self) -> None:
        self.pin_btn.configure(
            text=ICON_PINNED if self.config.always_on_top else ICON_PIN,
            bg=BLUE if self.config.always_on_top else CARD,
        )

    def open_settings(self) -> None:
        if self._modal_open:
            return
        if self.state != "idle":
            self._set_status("Termine ou cancele a gravação para abrir as configurações.", AMBER,
                             toast=True)
            return
        SettingsDialog(self)

    # --------------------------------------------------------------- clipboard
    def _copy_to_clipboard(self, text: str) -> None:
        try:
            pyperclip.copy(text)
        except Exception:
            self.root.clipboard_clear()
            self.root.clipboard_append(text)

    def copy_last_again(self) -> None:
        if not self.last_text:
            self._set_status("Ainda não há nenhum texto para copiar.", AMBER, toast=True)
            return
        self._copy_to_clipboard(self.last_text)
        self._set_status("✓ Texto copiado novamente! Use Ctrl+V para colar.",
                         GREEN, auto_reset_ms=3500, toast=True)

    # ------------------------------------------------------------------- loops
    def _tick(self) -> None:
        try:
            if self.state == "recording":
                elapsed = self.recorder.elapsed_seconds
                level = self.recorder.current_level
                mins, secs = divmod(int(elapsed), 60)
                if self.root.winfo_viewable():
                    self.record_btn.apply(icon=ICON_STOP, text=f"Parar  ({mins:02d}:{secs:02d})")
                    self._draw_meter(level)
                if self.floating is not None:
                    self.floating.update_progress(level, elapsed)
        except Exception:
            _log_exception("atualização do medidor")
        self._tick_job = self.root.after(60, self._tick)

    def _draw_meter(self, level: float) -> None:
        width = max(1, self.meter_canvas.winfo_width())
        self.meter_canvas.coords(self.meter_bar, 0, 0, int(width * level), 6)

    def _reset_meter(self) -> None:
        self.meter_canvas.coords(self.meter_bar, 0, 0, 0, 6)

    def _poll_hotkey(self) -> None:
        try:
            while True:
                self._hotkey_queue.get_nowait()
                self.toggle_recording()
        except queue.Empty:
            pass
        self.root.after(120, self._poll_hotkey)

    def _post_ui(self, fn, *args) -> None:
        """Agenda uma função para rodar na thread do Tk (seguro a partir de workers)."""
        self._ui_queue.put((fn, args))

    def _poll_ui(self) -> None:
        while True:
            try:
                fn, args = self._ui_queue.get_nowait()
            except queue.Empty:
                break
            try:
                fn(*args)
            except Exception:
                _log_exception("fila da interface")
        self.root.after(30, self._poll_ui)

    def _poll_focus(self) -> None:
        """Guarda a última janela externa em foco, alvo do colar automático."""
        hwnd = winput.get_foreground_window()
        if hwnd and not winput.is_from_our_process(hwnd):
            self._last_external_hwnd = hwnd
        self.root.after(400, self._poll_focus)

    def _on_space_key(self, event: tk.Event) -> None:
        if isinstance(event.widget, (tk.Entry, tk.Text)):
            return
        self.toggle_recording()

    # -------------------------------------------------------------- recording
    def toggle_recording(self) -> None:
        if self._modal_open:
            return
        if self.state == "processing":
            self._set_status("Ainda processando o áudio anterior…", AMBER, toast=True)
            return
        if self.state == "idle":
            self.start_recording()
        elif self.state == "recording":
            self.stop_and_process()

    def start_recording(self) -> None:
        if not self.config.api_key:
            self._set_status("Configure sua API Key da OpenRouter primeiro.", AMBER, toast=True)
            self.open_settings()
            return

        try:
            self.recorder.start(device=self.config.input_device)
        except Exception as exc:
            self._set_status(str(exc), RED, toast=True)
            messagebox.showerror("Erro no microfone", str(exc), parent=self.root)
            return

        self.state = "recording"
        self._paste_target = self._last_external_hwnd

        if self.config.play_sounds:
            _beep_async(780, 70, volume=0.35)

        self.record_btn.apply(icon=ICON_STOP, text="Parar  (00:00)",
                              color=RED, hover=RED_HOVER)
        self.cancel_btn.pack(side="left", padx=(6, 0))
        self.settings_btn.configure(state="disabled")
        self._set_status("Gravando… fale normalmente e clique em Parar (ou use o atalho).", RED)

        if self.floating is not None:
            self.floating.set_state("recording")
        if self.tray is not None:
            self.tray.set_state("recording")

    def cancel_recording(self) -> None:
        if self.state != "recording":
            return
        self.recorder.cancel()
        self._reset_meter()
        self._reset_to_idle()
        if self.config.play_sounds:
            _beep_async(380, 90)
        self._set_status("Gravação cancelada.", MUTED, auto_reset_ms=2500, toast=True)

    def stop_and_process(self) -> None:
        result = self.recorder.stop()
        self._reset_meter()
        self.cancel_btn.pack_forget()

        if self.config.play_sounds:
            _beep_async(560, 70, volume=0.2)

        if result.duration_seconds < 0.35 or not result.wav_bytes:
            self._reset_to_idle()
            self._set_status("Gravação muito curta. Tente falar um pouco mais.",
                             AMBER, auto_reset_ms=3500, toast=True)
            return

        if result.peak_level < 0.02:
            self._reset_to_idle()
            self._set_status("Nenhum som detectado. Verifique o microfone nas configurações.",
                             AMBER, auto_reset_ms=4500, toast=True)
            return

        self.state = "processing"
        self.record_btn.apply(icon=ICON_SPIN, text="Transcrevendo…",
                              color=AMBER, hover=AMBER, enabled=False)
        self._set_status(f"Enviando {result.duration_seconds:.1f}s de áudio para o Whisper…",
                         AMBER)
        if self.floating is not None:
            self.floating.set_state("processing")
            self.floating.set_status_text("Transcrevendo")
        if self.tray is not None:
            self.tray.set_state("processing")

        threading.Thread(
            target=self._process_audio_worker,
            args=(result.wav_bytes,),
            daemon=True,
        ).start()

    def _process_audio_worker(self, wav_bytes: bytes) -> None:
        try:
            stt_res = transcribe_audio(
                api_key=self.config.api_key,
                wav_bytes=wav_bytes,
                model=self.config.stt_model,
                language=self.config.language,
            )
            raw_text = stt_res.text.strip()
            if not raw_text:
                self._post_ui(self._finish_with_error,
                              "Nenhuma fala foi reconhecida no áudio.")
                return

            final_text = raw_text
            warning: str | None = None

            if self.config.enable_refine:
                self._post_ui(self._show_refining_state)
                try:
                    refine_res = refine_text(
                        api_key=self.config.api_key,
                        raw_text=raw_text,
                        model=self.config.refine_model,
                        system_prompt=self.config.refine_prompt,
                    )
                    if refine_res.text.strip():
                        final_text = refine_res.text.strip()
                except OpenRouterError as refine_err:
                    warning = f"Copiado sem ajuste de IA ({refine_err})"

            self._post_ui(self._finish_success, final_text, warning)

        except OpenRouterError as err:
            self._post_ui(self._finish_with_error, str(err))
        except Exception as exc:
            self._post_ui(self._finish_with_error, f"Erro inesperado: {exc}")

    def _show_refining_state(self) -> None:
        if self.state != "processing":
            return
        self.record_btn.apply(icon=ICON_SPIN, text="Ajustando texto…")
        self._set_status("Revisando pontuação e limpeza do texto…", AMBER)
        if self.floating is not None:
            self.floating.set_status_text("Ajustando")

    def _finish_success(self, final_text: str, warning: str | None = None) -> None:
        self._copy_to_clipboard(final_text)
        self._set_preview(final_text)
        self._reset_to_idle()
        self._flash_floating("success" if not warning else "error", 1600)

        if self.config.play_sounds:
            _beep_async(980, 95, volume=0.06)

        pasting = False
        if self.config.auto_paste and self._paste_target and winput.is_window(self._paste_target):
            pasting = True
            threading.Thread(
                target=self._paste_worker, args=(self._paste_target,), daemon=True
            ).start()

        if warning:
            self._set_status(warning, AMBER, auto_reset_ms=6000, toast=True)
        elif pasting:
            self._set_status("✓ Colado no aplicativo anterior (e copiado).", GREEN,
                             auto_reset_ms=4500, toast=True)
        else:
            self._set_status("✓ Copiado para a área de transferência! Pode colar (Ctrl+V).",
                             GREEN, auto_reset_ms=5000, toast=True)

    def _paste_worker(self, hwnd: int) -> None:
        try:
            time.sleep(0.25)
            if not winput.paste_into_window(hwnd):
                self._post_ui(
                    self._set_status,
                    "✓ Copiado! Não consegui colar automaticamente — use Ctrl+V.",
                    AMBER,
                    5000,
                    True,
                )
        except Exception:
            pass

    def _finish_with_error(self, message: str) -> None:
        self._reset_to_idle()
        self._flash_floating("error", 2400)
        if self.config.play_sounds:
            _beep_async(300, 140)
        self._set_status(message, RED, toast=True)

    def _flash_floating(self, state: str, ms: int) -> None:
        if self.tray is not None:
            self.tray.set_state(state)
        if self.floating is None:
            if self.tray is not None:
                self.root.after(ms, lambda: self.tray and self.tray.set_state("idle"))
            return
        self.floating.set_state(state)

        def back_to_idle() -> None:
            if self.state == "idle" and self.floating is not None and self.floating.state == state:
                self.floating.set_state("idle")
            if self.state == "idle" and self.tray is not None:
                self.tray.set_state("idle")

        self.root.after(ms, back_to_idle)

    def _reset_to_idle(self) -> None:
        self.state = "idle"
        self.cancel_btn.pack_forget()
        self.settings_btn.configure(state="normal")
        self.record_btn.apply(icon=ICON_MIC, text="Clique para falar",
                              color=BLUE, hover=BLUE_HOVER, enabled=True)
        if self.floating is not None:
            self.floating.set_state("idle")
        if self.tray is not None:
            self.tray.set_state("idle")

    # -------------------------------------------------------------------- quit
    def quit_app(self) -> None:
        try:
            self.recorder.cancel()
        except Exception:
            pass
        try:
            self.hotkey.unregister()
        except Exception:
            pass
        try:
            self.config.window_x = self.root.winfo_x()
            self.config.window_y = self.root.winfo_y()
            if self.floating is not None and self.floating.win.winfo_exists():
                self.config.floating_x = self.floating.win.winfo_x()
                self.config.floating_y = self.floating.win.winfo_y()
            save_config(self.config)
        except Exception:
            pass
        if self.floating is not None:
            self.floating.destroy()
            self.floating = None
        if self.tray is not None:
            self.tray.stop()
            self.tray = None
        self.root.destroy()

    def run(self) -> None:
        self.root.mainloop()
