from __future__ import annotations

import math
import sys
import tkinter as tk
import tkinter.font as tkfont

from .config import save_config
from .theme import UI_FONT

if sys.platform.startswith("linux"):
    from . import x11
else:
    x11 = None

TRANSPARENT = "#010203"

CIRCLE_IDLE = "#2563EB"
CIRCLE_REC = "#DC2626"
CIRCLE_BUSY = "#D97706"
CIRCLE_OK = "#10B981"
CIRCLE_ERR = "#B91C1C"
PILL_BG = "#111827"
PILL_BORDER = "#374151"
WHITE = "#FFFFFF"
MUTED = "#9CA3AF"


def _rounded_rect(canvas: tk.Canvas, x1, y1, x2, y2, r, **kwargs):
    points = [
        x1 + r, y1,
        x2 - r, y1, x2, y1, x2, y1 + r,
        x2, y2 - r, x2, y2, x2 - r, y2,
        x1 + r, y2, x1, y2, x1, y2 - r,
        x1, y1 + r, x1, y1,
    ]
    return canvas.create_polygon(points, smooth=True, **kwargs)


class FloatingButton:
    """Botão redondo sempre visível no canto da tela (acima da barra de tarefas)."""

    W = 172
    H = 64
    D = 56

    def __init__(self, app) -> None:
        self.app = app
        self.state = "idle"
        self.level = 0.0
        self.elapsed = 0.0
        self._spin_angle = 0
        self._spin_job: str | None = None
        self._status_text = ""
        self._toast_win: tk.Toplevel | None = None
        self._toast_job: str | None = None
        self._drag: tuple[int, int, int, int] | None = None
        self._moved = False
        self._shape_key: bool | None = None

        self.win = tk.Toplevel(app.root)
        self.win.withdraw()
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.configure(bg=TRANSPARENT)
        try:
            self.win.attributes("-transparentcolor", TRANSPARENT)
        except tk.TclError:
            pass

        self.canvas = tk.Canvas(
            self.win,
            width=self.W,
            height=self.H,
            bg=TRANSPARENT,
            highlightthickness=0,
            bd=0,
            cursor="hand2",
        )
        self.canvas.pack()

        self._pill_fonts = [
            tkfont.Font(family=UI_FONT, size=9, weight="bold"),
            tkfont.Font(family=UI_FONT, size=8, weight="bold"),
            tkfont.Font(family=UI_FONT, size=7, weight="bold"),
        ]

        self._build_menu()
        self._bind()
        self._place()
        self._redraw()
        self.win.deiconify()
        self.win.lift()
        self._apply_shape()

    # ------------------------------------------------------------------ menu
    def _build_menu(self) -> None:
        self.menu = tk.Menu(self.win, tearoff=0, bg="#1F2937", fg=WHITE,
                            activebackground="#2563EB", activeforeground=WHITE,
                            bd=0, font=(UI_FONT, 9))
        self.menu.add_command(label="Abrir painel", command=self.app.show_panel)
        self.menu.add_command(label="Configurações…", command=self.app.open_settings)
        self.menu.add_separator()
        self.menu.add_command(label="Copiar último texto", command=self.app.copy_last_again)
        self.menu.add_separator()
        self.menu.add_command(label="Sair", command=self.app.quit_app)

    # -------------------------------------------------------------- bindings
    def _bind(self) -> None:
        self.canvas.bind("<ButtonPress-1>", self._on_press)
        self.canvas.bind("<B1-Motion>", self._on_motion)
        self.canvas.bind("<ButtonRelease-1>", self._on_release)
        self.canvas.bind("<Button-3>", self._on_right_click)
        self.win.bind("<Button-3>", self._on_right_click)

    def _on_press(self, event: tk.Event) -> None:
        self._drag = (event.x_root, event.y_root, self.win.winfo_x(), self.win.winfo_y())
        self._moved = False

    def _on_motion(self, event: tk.Event) -> None:
        if self._drag is None:
            return
        start_x, start_y, win_x, win_y = self._drag
        dx = event.x_root - start_x
        dy = event.y_root - start_y
        if abs(dx) > 4 or abs(dy) > 4:
            self._moved = True
        if self._moved:
            self.win.geometry(f"+{win_x + dx}+{win_y + dy}")

    def _on_release(self, event: tk.Event) -> None:
        self._drag = None
        if self._moved:
            self._persist_position()
            return
        self.app.toggle_recording()

    def _on_right_click(self, event: tk.Event) -> None:
        try:
            self.menu.tk_popup(event.x_root, event.y_root)
        finally:
            self.menu.grab_release()

    def _persist_position(self) -> None:
        try:
            self.app.config.floating_x = self.win.winfo_x()
            self.app.config.floating_y = self.win.winfo_y()
            save_config(self.app.config)
        except Exception:
            pass

    # -------------------------------------------------------------- geometry
    def _place(self) -> None:
        screen_w = self.win.winfo_screenwidth()
        screen_h = self.win.winfo_screenheight()
        x = self.app.config.floating_x
        y = self.app.config.floating_y
        if x is None or y is None:
            x = screen_w - self.W - 18
            y = screen_h - self.H - 72
        x = max(0, min(int(x), max(0, screen_w - self.W)))
        y = max(0, min(int(y), max(0, screen_h - self.H)))
        self.win.geometry(f"{self.W}x{self.H}+{x}+{y}")

    # ----------------------------------------------------------------- state
    def set_state(self, state: str) -> None:
        self.state = state
        if state != "recording":
            self.level = 0.0
            self.elapsed = 0.0
        if state == "processing":
            self._start_spinner()
        elif self._spin_job is not None:
            try:
                self.win.after_cancel(self._spin_job)
            except Exception:
                pass
            self._spin_job = None
        self._redraw()

    def update_progress(self, level: float, elapsed: float) -> None:
        if self.state != "recording":
            return
        self.level = level
        self.elapsed = elapsed
        self._redraw(fast=True)

    # -------------------------------------------------------------- drawing
    def _apply_shape(self) -> None:
        """No X11 não há -transparentcolor: recorta a janela no contorno do desenho."""
        if x11 is None or not self.win.winfo_viewable():
            return
        active = self.state in ("recording", "processing")
        if active == self._shape_key:
            return

        cx, cy = self._circle_center()
        # com gravação ativa, sobra espaço para o anel de nível
        radius = self.D / 2 + (3 if active else -1)
        pill_x1, pill_x2 = 6, cx - (self.D / 2 - 1) - 6
        rects: list[tuple[int, int, int, int]] = []
        for y in range(self.H):
            dy = y + 0.5 - cy
            if abs(dy) < radius:
                half = math.sqrt(radius ** 2 - dy ** 2)
                left = max(0, round(cx - half))
                rects.append((left, y, min(self.W, round(cx + half)) - left, 1))
            if active and abs(dy) < 16:
                inset = 16 - math.sqrt(16 ** 2 - dy ** 2)
                left = round(pill_x1 + inset)
                rects.append((left, y, round(pill_x2 - inset) - left, 1))
        if x11.set_window_shape(self.win.winfo_id(), rects):
            self._shape_key = active

    def _circle_center(self) -> tuple[float, float]:
        return (self.W - self.D / 2 - 3.0, self.H / 2.0)

    def _redraw(self, fast: bool = False) -> None:
        c = self.canvas
        prev_bg = None
        if fast:
            try:
                prev_bg = c.itemcget("bg", "fill")
            except Exception:
                prev_bg = None

        color = {
            "idle": CIRCLE_IDLE,
            "recording": CIRCLE_REC,
            "processing": CIRCLE_BUSY,
            "success": CIRCLE_OK,
            "error": CIRCLE_ERR,
        }.get(self.state, CIRCLE_IDLE)

        if fast and prev_bg == color:
            # Atualiza apenas anel de nível e o texto do cronômetro
            self._update_ring()
            self._update_pill_text()
            return

        self._apply_shape()
        c.delete("all")
        cx, cy = self._circle_center()
        r = self.D / 2 - 1

        # anel de nível (gravação)
        if self.state == "recording":
            width = 2 + 5 * min(1.0, self.level * 1.6)
            ring_r = r + 4
            c.create_oval(cx - ring_r, cy - ring_r, cx + ring_r, cy + ring_r,
                          outline="#F87171", width=width, tags="ring")

        c.create_oval(cx - r, cy - r, cx + r, cy + r, fill=color, outline="", tags="bg")

        if self.state == "idle":
            self._draw_mic(cx, cy)
        elif self.state == "recording":
            c.create_rectangle(cx - 7, cy - 7, cx + 7, cy + 7, fill=WHITE, outline="")
        elif self.state == "processing":
            self._draw_spinner(cx, cy)
        elif self.state == "success":
            c.create_line(cx - 8, cy, cx - 2, cy + 7, cx + 9, cy - 8,
                          fill=WHITE, width=4, capstyle="round", joinstyle="round")
        elif self.state == "error":
            c.create_line(cx - 7, cy - 7, cx + 7, cy + 7, fill=WHITE, width=4,
                          capstyle="round")
            c.create_line(cx + 7, cy - 7, cx - 7, cy + 7, fill=WHITE, width=4,
                          capstyle="round")

        self._draw_pill(cx - r - 6)

    def _draw_mic(self, cx: float, cy: float) -> None:
        c = self.canvas
        # cápsula do microfone (8px de largura, bem mais estreita que o suporte)
        c.create_oval(cx - 4, cy - 16, cx + 4, cy - 8, fill=WHITE, outline="")
        c.create_rectangle(cx - 4, cy - 12, cx + 4, cy - 2, fill=WHITE, outline="")
        c.create_oval(cx - 4, cy - 6, cx + 4, cy + 2, fill=WHITE, outline="")
        # arco do suporte
        c.create_arc(cx - 9, cy - 5, cx + 9, cy + 13, start=180, extent=180,
                     style="arc", outline=WHITE, width=2.4)
        # haste e base
        c.create_line(cx, cy + 12, cx, cy + 16, fill=WHITE, width=2.4)
        c.create_line(cx - 5, cy + 17, cx + 5, cy + 17, fill=WHITE, width=2.4,
                      capstyle="round")

    def _draw_spinner(self, cx: float, cy: float) -> None:
        self.canvas.create_arc(
            cx - 14, cy - 14, cx + 14, cy + 14,
            start=self._spin_angle, extent=100, style="arc",
            outline=WHITE, width=3.2,
        )
        self.canvas.create_arc(
            cx - 14, cy - 14, cx + 14, cy + 14,
            start=self._spin_angle + 180, extent=60, style="arc",
            outline="#FDE68A", width=3.2,
        )

    def _draw_pill(self, right_edge: float) -> None:
        if self.state not in ("recording", "processing"):
            return
        c = self.canvas
        x2 = right_edge
        x1 = 6
        y1, y2 = self.H / 2 - 16, self.H / 2 + 16
        if x2 - x1 < 34:
            return
        _rounded_rect(c, x1, y1, x2, y2, 16, fill=PILL_BORDER, outline="")
        _rounded_rect(c, x1 + 1, y1 + 1, x2 - 1, y2 - 1, 15, fill=PILL_BG, outline="")
        text = self._pill_text()
        font = self._fit_pill_font(text, (x2 - x1) - 12)
        c.create_text((x1 + x2) / 2, (y1 + y2) / 2 - 1, text=text,
                      fill=WHITE, font=font, tags="pilltext")

    def _fit_pill_font(self, text: str, max_width: float):
        for font in self._pill_fonts:
            try:
                if font.measure(text) <= max_width:
                    return font
            except Exception:
                return font
        return self._pill_fonts[-1]

    def _pill_text(self) -> str:
        if self.state == "processing":
            return self._status_text or "Processando…"
        mins, secs = divmod(int(self.elapsed), 60)
        return f"● {mins:02d}:{secs:02d}"

    def _update_ring(self) -> None:
        if self.state != "recording":
            return
        cx, cy = self._circle_center()
        r = self.D / 2 - 1
        width = 2 + 5 * min(1.0, self.level * 1.6)
        ring_r = r + 4
        try:
            self.canvas.coords(
                "ring",
                cx - ring_r, cy - ring_r, cx + ring_r, cy + ring_r,
            )
            self.canvas.itemconfigure("ring", width=width)
        except Exception:
            pass
        self._update_pill_text()

    def _update_pill_text(self) -> None:
        try:
            self.canvas.itemconfigure("pilltext", text=self._pill_text())
        except Exception:
            pass

    def set_status_text(self, text: str) -> None:
        self._status_text = text
        if self.state == "processing":
            self._update_pill_text()

    def _start_spinner(self) -> None:
        if self._spin_job is not None:
            return

        def tick() -> None:
            if self.state != "processing":
                self._spin_job = None
                return
            self._spin_angle = (self._spin_angle - 30) % 360
            self._redraw(fast=False)
            self._spin_job = self.win.after(90, tick)

        self._spin_job = self.win.after(90, tick)

    # ----------------------------------------------------------------- toast
    def toast(self, message: str, color: str = WHITE, timeout_ms: int = 4200) -> None:
        self._close_toast()

        win = tk.Toplevel(self.app.root)
        win.withdraw()
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.configure(bg="#1F2937")

        frame = tk.Frame(win, bg="#1F2937", highlightthickness=1,
                         highlightbackground=color, padx=10, pady=8)
        frame.pack(fill="both", expand=True)

        tk.Label(
            frame,
            text=message,
            bg="#1F2937",
            fg=WHITE,
            font=(UI_FONT, 9),
            wraplength=300,
            justify="left",
        ).pack()

        win.bind("<Button-1>", lambda _e: self._close_toast())
        frame.bind("<Button-1>", lambda _e: self._close_toast())

        win.update_idletasks()
        w = win.winfo_reqwidth()
        h = win.winfo_reqheight()
        screen_w = win.winfo_screenwidth()
        screen_h = win.winfo_screenheight()

        x = self.win.winfo_x() + self.W - w
        y = self.win.winfo_y() - h - 10
        x = max(6, min(x, screen_w - w - 6))
        y = max(6, y)

        win.geometry(f"{w}x{h}+{x}+{y}")
        win.deiconify()
        win.lift()
        self._toast_win = win
        self._toast_job = win.after(timeout_ms, self._close_toast)

    def _close_toast(self) -> None:
        if self._toast_job is not None:
            try:
                self.win.after_cancel(self._toast_job)
            except Exception:
                pass
            self._toast_job = None
        if self._toast_win is not None:
            try:
                self._toast_win.destroy()
            except Exception:
                pass
            self._toast_win = None

    # ---------------------------------------------------------------- destroy
    def destroy(self) -> None:
        self._close_toast()
        if self._spin_job is not None:
            try:
                self.win.after_cancel(self._spin_job)
            except Exception:
                pass
            self._spin_job = None
        try:
            self.menu.destroy()
        except Exception:
            pass
        try:
            self.win.destroy()
        except Exception:
            pass
