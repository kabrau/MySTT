"""Tabela de modelos de ajuste com preço (entrada/saída) e latência medida."""

from __future__ import annotations

import queue
import threading
import tkinter as tk
from concurrent.futures import ThreadPoolExecutor, as_completed
from tkinter import messagebox, ttk

from . import model_stats
from .openrouter import OpenRouterError, fetch_text_catalog, measure_latency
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
    TEXT,
)
from .winui import enable_dark_title_bar, hide_from_taskbar

COLUMNS = (
    ("model", "Modelo", 330),
    ("price_in", "Entrada US$/M", 105),
    ("price_out", "Saída US$/M", 100),
    ("latency", "Latência", 90),
)


def _brl(value: float) -> str:
    return f"{value:.2f}".replace(".", ",")


class ModelPickerDialog(tk.Toplevel):
    """Lista de LLMs com preço de entrada, saída e latência (medida pelo usuário)."""

    def __init__(
        self,
        parent: tk.Misc,
        *,
        api_key: str,
        max_price: float,
        current: str,
        on_choose,
    ) -> None:
        super().__init__(parent)
        self.api_key = api_key
        self.max_price = max_price
        self.current = current
        self.on_choose = on_choose

        self.title("Modelos de ajuste — preços e latência")
        self.configure(bg=BG)
        self.attributes("-topmost", True)
        hide_from_taskbar(self)

        self._queue: queue.Queue = queue.Queue()
        self._models: list[str] = []
        self._prices: dict[str, tuple[float, float]] = {}
        self._lat: dict[str, float] = model_stats.latencies()
        self._iid_map: dict[str, str] = {}
        self._sort_col = "price_in"
        self._sort_desc = False
        self._search = tk.StringVar()
        self._loading = False
        self._measuring = False
        self._lat_batch: dict[str, float] = {}
        self._lat_total = 0
        self._lat_done_count = 0

        self._build_ui()
        self._style()
        self.update_idletasks()
        self._center(parent)

        try:
            self.grab_set()
        except Exception:
            pass

        self.bind("<Escape>", lambda _e: self._close())
        self.after(100, self._poll)
        self.after(150, self._load_catalog)
        self.after(160, lambda: enable_dark_title_bar(self))

    # --------------------------------------------------------------------- UI
    def _build_ui(self) -> None:
        outer = tk.Frame(self, bg=BG, padx=14, pady=12)
        outer.pack(fill="both", expand=True)

        header = tk.Frame(outer, bg=BG)
        header.pack(fill="x")

        tk.Label(
            header,
            text="Modelos de ajuste",
            bg=BG,
            fg=TEXT,
            font=("Segoe UI", 11, "bold"),
        ).pack(side="left")

        limite_txt = (
            f"até US$ {_brl(self.max_price)}/M de entrada (mude no ⚙)"
            if self.max_price > 0
            else "sem limite de preço"
        )
        tk.Label(
            header, text=limite_txt, bg=BG, fg=MUTED, font=("Segoe UI", 8)
        ).pack(side="left", padx=(8, 0))

        self.update_btn = tk.Button(
            header,
            text="Atualizar catálogo",
            command=self._load_catalog,
            bg=CARD_ALT,
            fg=TEXT,
            activebackground=GRAY_BTN_HOVER,
            activeforeground=TEXT,
            relief="flat",
            padx=10,
            pady=3,
            cursor="hand2",
            font=("Segoe UI", 8),
        )
        self.update_btn.pack(side="right")

        search_row = tk.Frame(outer, bg=BG)
        search_row.pack(fill="x", pady=(8, 6))

        tk.Label(
            search_row, text="Buscar:", bg=BG, fg=MUTED, font=("Segoe UI", 9)
        ).pack(side="left", padx=(0, 6))

        self.search_entry = tk.Entry(
            search_row,
            textvariable=self._search,
            bg=CARD,
            fg=TEXT,
            insertbackground=TEXT,
            relief="flat",
            highlightthickness=1,
            highlightbackground=BORDER,
            highlightcolor=BLUE,
            font=("Segoe UI", 9),
        )
        self.search_entry.pack(fill="x", ipady=4)
        self._search.trace_add("write", lambda *_: self._render())
        self.search_entry.insert(0, "")

        table_frame = tk.Frame(outer, bg=BG)
        table_frame.pack(fill="both", expand=True)

        self.tree = ttk.Treeview(
            table_frame,
            columns=[c[0] for c in COLUMNS],
            show="headings",
            style="Picker.Treeview",
            selectmode="browse",
        )
        for key, label, width in COLUMNS:
            self.tree.column(key, width=width, anchor="w" if key == "model" else "e",
                             stretch=(key == "model"))
            self.tree.heading(
                key,
                text=label,
                anchor="w" if key == "model" else "e",
                command=lambda k=key: self._sort_by(k),
            )

        scroll = ttk.Scrollbar(table_frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")

        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._sync_use_button())
        self.tree.bind("<Double-1>", lambda _e: self._choose())

        self.status = tk.Label(
            outer,
            text="Carregando catálogo…",
            bg=BG,
            fg=MUTED,
            font=("Segoe UI", 8),
            anchor="w",
            justify="left",
            wraplength=660,
        )
        self.status.pack(fill="x", pady=(6, 8))

        buttons = tk.Frame(outer, bg=BG)
        buttons.pack(fill="x")

        self.measure_btn = tk.Button(
            buttons,
            text="Medir latência…",
            command=self._measure,
            bg=CARD_ALT,
            fg=TEXT,
            activebackground=GRAY_BTN_HOVER,
            activeforeground=TEXT,
            relief="flat",
            padx=12,
            pady=5,
            cursor="hand2",
            font=("Segoe UI", 9),
        )
        self.measure_btn.pack(side="left")

        if not self.api_key:
            self.measure_btn.configure(state="disabled", cursor="arrow")
            tk.Label(
                buttons,
                text="(configure a API Key para medir)",
                bg=BG,
                fg=MUTED,
                font=("Segoe UI", 8),
            ).pack(side="left", padx=(8, 0))

        tk.Button(
            buttons,
            text="Cancelar",
            command=self._close,
            bg=GRAY_BTN,
            fg=TEXT,
            activebackground=GRAY_BTN_HOVER,
            activeforeground=TEXT,
            relief="flat",
            padx=14,
            pady=5,
            cursor="hand2",
            font=("Segoe UI", 9),
        ).pack(side="right", padx=(8, 0))

        self.use_btn = tk.Button(
            buttons,
            text="Usar selecionado",
            command=self._choose,
            bg=BLUE,
            fg=TEXT,
            activebackground=BLUE_HOVER,
            activeforeground=TEXT,
            relief="flat",
            padx=16,
            pady=5,
            cursor="hand2",
            font=("Segoe UI", 9, "bold"),
            state="disabled",
        )
        self.use_btn.pack(side="right")

        self.geometry("700x470")

    def _style(self) -> None:
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure(
            "Picker.Treeview",
            background=CARD,
            fieldbackground=CARD,
            foreground=TEXT,
            rowheight=22,
            borderwidth=0,
            font=("Segoe UI", 9),
        )
        style.configure(
            "Picker.Treeview.Heading",
            background=CARD_ALT,
            foreground=TEXT,
            relief="flat",
            font=("Segoe UI", 9, "bold"),
            padding=(6, 4),
        )
        style.map(
            "Picker.Treeview",
            background=[("selected", BLUE)],
            foreground=[("selected", TEXT)],
        )
        style.map(
            "Picker.Treeview.Heading",
            background=[("active", GRAY_BTN_HOVER)],
        )

    def _center(self, parent: tk.Misc) -> None:
        try:
            px, py = parent.winfo_rootx(), parent.winfo_rooty()
            pw, ph = parent.winfo_width(), parent.winfo_height()
        except tk.TclError:
            px = py = 0
            pw = ph = 0
        w, h = 700, 470
        x = max(10, px + (pw - w) // 2)
        y = max(10, py + (ph - h) // 2)
        screen_w = self.winfo_screenwidth()
        screen_h = self.winfo_screenheight()
        x = min(x, screen_w - w - 10)
        y = min(y, screen_h - h - 40)
        self.geometry(f"{w}x{h}+{x}+{y}")

    # ---------------------------------------------------------------- catálogo
    def _load_catalog(self) -> None:
        if self._loading:
            return
        self._loading = True
        self.status.configure(text="Buscando catálogo na OpenRouter…", fg=AMBER)
        threading.Thread(target=self._load_worker, daemon=True).start()

    def _load_worker(self) -> None:
        try:
            models, prices = fetch_text_catalog(
                limit=0,
                include=[self.current],
                max_input_price=self.max_price if self.max_price > 0 else None,
            )
            self._queue.put(("catalog", models, prices, ""))
        except OpenRouterError as exc:
            self._queue.put(("catalog", [], {}, str(exc)))

    # ---------------------------------------------------------------- medição
    def _visible_models(self) -> list[str]:
        query = self._search.get().strip().lower()
        return [m for m in self._models if query in m.lower()]

    def _measure(self) -> None:
        if self._measuring or not self.api_key:
            return
        models = self._visible_models()
        if not models:
            return
        total = len(models)
        if not messagebox.askyesno(
            "Medir latência",
            f"Medir a latência de {total} modelo(s)?\n\n"
            "Cada medição é uma chamada mínima (1 token). O custo total fica em "
            "fração de centavo, mas pode levar alguns segundos.",
            parent=self,
        ):
            return

        self._measuring = True
        self._lat_batch = {}
        self._lat_total = total
        self._lat_done_count = 0
        self.measure_btn.configure(state="disabled", cursor="arrow")
        self.status.configure(text=f"Medindo 0/{total}…", fg=AMBER)
        threading.Thread(target=self._measure_worker, args=(list(models),), daemon=True).start()

    def _measure_worker(self, models: list[str]) -> None:
        with ThreadPoolExecutor(max_workers=5) as pool:
            futures = {
                pool.submit(measure_latency, self.api_key, model): model for model in models
            }
            for future in as_completed(futures):
                model = futures[future]
                try:
                    ms, err = future.result()
                except Exception as exc:  # pragma: no cover - defensivo
                    ms, err = None, str(exc)
                self._queue.put(("lat", model, ms, err))
        self._queue.put(("lat_done",))

    # ------------------------------------------------------------------ fila
    def _poll(self) -> None:
        if not self.winfo_exists():
            return
        try:
            while True:
                self._handle(self._queue.get_nowait())
        except queue.Empty:
            pass
        self.after(120, self._poll)

    def _handle(self, event: tuple) -> None:
        kind = event[0]

        if kind == "catalog":
            _, models, prices, error = event
            self._loading = False
            if error:
                self.status.configure(
                    text=f"Não consegui carregar o catálogo ({error}). "
                         "Confira a conexão e clique em Atualizar catálogo.",
                    fg=AMBER,
                )
                return
            self._models = list(models)
            self._prices = dict(prices)
            self._render()
            return

        if kind == "lat":
            _, model, ms, err = event
            self._lat_done_count += 1
            if ms:
                self._lat[model] = ms
                self._lat_batch[model] = ms
            self._update_latency_cell(model)
            self.status.configure(
                text=f"Medindo {self._lat_done_count}/{self._lat_total}… "
                     f"(último: {model.split('/')[-1]} "
                     + (f"{ms:.0f} ms" if ms else f"falhou: {err}") + ")",
                fg=AMBER,
            )
            return

        if kind == "lat_done":
            self._measuring = False
            self.measure_btn.configure(state="normal", cursor="hand2")
            if self._lat_batch:
                model_stats.set_latencies(self._lat_batch)
            self._render()
            ok = len(self._lat_batch)
            self.status.configure(
                text=f"Latência medida em {ok} de {self._lat_total} modelos "
                     f"(falharam {self._lat_total - ok}). Valores salvos.",
                fg=GREEN if ok else AMBER,
            )

    # --------------------------------------------------------------- tabela
    def _sort_by(self, column: str) -> None:
        if self._sort_col == column:
            self._sort_desc = not self._sort_desc
        else:
            self._sort_col = column
            self._sort_desc = False
        self._render()

    def _sort_key(self, model: str):
        if self._sort_col == "model":
            return model.lower()
        if self._sort_col == "latency":
            return self._lat.get(model, float("inf"))
        price = self._prices.get(model)
        if not price:
            return float("inf")
        return price[0] if self._sort_col == "price_in" else price[1]

    def _render(self) -> None:
        if not self.winfo_exists():
            return

        arrow = ""
        for key, label, _width in COLUMNS:
            self.tree.heading(
                key,
                text=label,
                anchor="w" if key == "model" else "e",
            )

        rows = self._visible_models()
        rows.sort(key=self._sort_key, reverse=self._sort_desc)

        self.tree.delete(*self.tree.get_children())
        self._iid_map.clear()
        for index, model in enumerate(rows):
            iid = f"r{index}"
            self._iid_map[iid] = model
            self.tree.insert("", "end", iid=iid, values=self._values(model))

        self._select_current()
        self._sync_use_button()

        if not self._measuring and self._models:
            medidos = sum(1 for m in self._models if m in self._lat)
            ordem_nome = {
                "model": "nome",
                "price_in": "preço de entrada",
                "price_out": "preço de saída",
                "latency": "latência",
            }.get(self._sort_col, self._sort_col)
            ordem = f"{ordem_nome} ({'maior primeiro' if self._sort_desc else 'menor primeiro'})"
            extra = (
                f" · {medidos} com latência medida"
                if medidos
                else " · clique em “Medir latência” para saber o tempo de resposta"
            )
            self.status.configure(
                text=f"{len(rows)} modelo(s) · ordenado por {ordem}{extra}",
                fg=MUTED,
            )

    def _values(self, model: str) -> tuple[str, str, str, str]:
        price = self._prices.get(model)
        if price:
            pin, pout = price
            pin_txt = "grátis" if pin == 0 and pout == 0 else f"$ {_brl(pin)}"
            pout_txt = "grátis" if pin == 0 and pout == 0 else f"$ {_brl(pout)}"
        else:
            pin_txt = pout_txt = "—"
        ms = self._lat.get(model)
        lat_txt = f"{ms:.0f} ms" if ms else "—"
        marca = "  (atual)" if model == self.current else ""
        return (model + marca, pin_txt, pout_txt, lat_txt)

    def _update_latency_cell(self, model: str) -> None:
        ms = self._lat.get(model)
        if not ms:
            return
        for iid, mapped in self._iid_map.items():
            if mapped == model:
                values = list(self.tree.item(iid, "values"))
                values[3] = f"{ms:.0f} ms"
                self.tree.item(iid, values=values)
                break

    def _select_current(self) -> None:
        for iid, model in self._iid_map.items():
            if model == self.current:
                self.tree.selection_set(iid)
                self.tree.see(iid)
                return

    def _selected_model(self) -> str | None:
        selection = self.tree.selection()
        if not selection:
            return None
        return self._iid_map.get(selection[0])

    def _sync_use_button(self) -> None:
        has_selection = bool(self.tree.selection())
        self.use_btn.configure(
            state="normal" if has_selection else "disabled",
            cursor="hand2" if has_selection else "arrow",
        )

    # ------------------------------------------------------------------ ações
    def _choose(self) -> None:
        model = self._selected_model()
        if not model:
            return
        try:
            self.on_choose(model)
        finally:
            self._close()

    def _close(self) -> None:
        try:
            self.grab_release()
        except Exception:
            pass
        self.destroy()
