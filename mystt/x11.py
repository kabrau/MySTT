"""Integração com o Linux/X11: atalho global, janela em foco, Ctrl+V e recorte de janelas.

É o equivalente das chamadas Win32 usadas em hotkey.py, winput.py e floating.py.
"""

from __future__ import annotations

import os
import select
import threading
import time

from Xlib import X, XK, display, error
from Xlib.ext import res, shape, xtest
from Xlib.protocol import event as xevent

# Terminais usam Ctrl+Shift+V para colar
_TERMINAL_CLASSES = (
    "terminal", "konsole", "xterm", "kitty", "alacritty", "tilix", "terminator",
    "wezterm", "ghostty", "guake", "tilda", "urxvt", "cosmic-term",
)

# Nome usado no config.json -> keysym do X11 (letras, números e pontuação ASCII usam o próprio código)
_KEYSYMS = {
    "space": XK.XK_space,
    "tab": XK.XK_Tab,
    "enter": XK.XK_Return,
    "backspace": XK.XK_BackSpace,
    "esc": XK.XK_Escape,
    "insert": XK.XK_Insert,
    "delete": XK.XK_Delete,
    "home": XK.XK_Home,
    "end": XK.XK_End,
    "pageup": XK.XK_Page_Up,
    "pagedown": XK.XK_Page_Down,
    "left": XK.XK_Left,
    "up": XK.XK_Up,
    "right": XK.XK_Right,
    "down": XK.XK_Down,
}
_KEYSYMS.update({char: ord(char) for char in "`-=[]\\;',./abcdefghijklmnopqrstuvwxyz0123456789"})
_KEYSYMS.update({f"f{n}": XK.XK_F1 + n - 1 for n in range(1, 25)})
_KEYSYM_NAMES = {keysym: name for name, keysym in _KEYSYMS.items()}

MODIFIER_MASKS = {
    "win": X.Mod4Mask,
    "ctrl": X.ControlMask,
    "alt": X.Mod1Mask,
    "shift": X.ShiftMask,
}
# Caps Lock e Num Lock não podem impedir o atalho de funcionar
_LOCK_VARIANTS = (0, X.LockMask, X.Mod2Mask, X.LockMask | X.Mod2Mask)

_lock = threading.RLock()
_shared: display.Display | None = None


def is_wayland() -> bool:
    return os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland"


def _display() -> display.Display:
    """Conexão compartilhada; use sempre com _lock."""
    global _shared
    if _shared is None:
        _shared = display.Display()
        # Janelas podem sumir a qualquer momento: não polui o stderr
        _shared.set_error_handler(lambda *_: None)
    return _shared


# ------------------------------------------------------------------- teclado
def key_name(keycode: int) -> str | None:
    """Nome da tecla física (ignora Shift), ou None para modificadoras/desconhecidas."""
    with _lock:
        return _KEYSYM_NAMES.get(_display().keycode_to_keysym(keycode, 0))


def modifiers_from_state(state: int) -> list[str]:
    return [name for name, mask in MODIFIER_MASKS.items() if state & mask]


class HotkeyListener:
    """Reserva uma combinação com XGrabKey e avisa a cada acionamento."""

    def __init__(self, mods: int, key: str, on_activate) -> None:
        self._mods = mods
        self._key = key
        self._on_activate = on_activate
        self._stop = threading.Event()
        self._display: display.Display | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> str:
        """Devolve '' se o atalho foi registrado, ou a mensagem de erro."""
        try:
            dpy = display.Display()
        except Exception as exc:
            return f"Não consegui conectar ao X11: {exc}"

        keycode = dpy.keysym_to_keycode(_KEYSYMS[self._key])
        if not keycode:
            dpy.close()
            return "Essa tecla não existe no layout de teclado atual."

        root = dpy.screen().root
        catch = error.CatchError(error.BadAccess)
        for extra in _LOCK_VARIANTS:
            root.grab_key(keycode, self._mods | extra, False,
                          X.GrabModeAsync, X.GrabModeAsync, onerror=catch)
        dpy.sync()
        if catch.get_error():
            dpy.close()  # fechar a conexão libera as reservas parciais
            return "Esse atalho já está em uso por outro programa. Escolha outro."

        self._display = dpy
        self._thread = threading.Thread(target=self._run, name="mystt-hotkey", daemon=True)
        self._thread.start()
        return ""

    def _run(self) -> None:
        dpy = self._display
        assert dpy is not None
        last_release = -1
        try:
            while not self._stop.is_set():
                if not dpy.pending_events():
                    select.select([dpy.fileno()], [], [], 0.2)
                    continue
                event = dpy.next_event()
                if event.type == X.KeyRelease:
                    last_release = event.time
                elif event.type == X.KeyPress:
                    # Tecla segurada: o X11 repete KeyRelease+KeyPress no mesmo instante
                    if last_release >= 0 and abs(event.time - last_release) <= 2:
                        continue
                    try:
                        self._on_activate()
                    except Exception:
                        pass
        except Exception:
            pass
        finally:
            try:
                dpy.close()
            except Exception:
                pass

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)


# ------------------------------------------------------------------- janelas
def _property(dpy: display.Display, window, name: str):
    prop = window.get_full_property(dpy.intern_atom(name), X.AnyPropertyType)
    return prop.value if prop is not None else None


def get_foreground_window() -> int:
    try:
        with _lock:
            dpy = _display()
            value = _property(dpy, dpy.screen().root, "_NET_ACTIVE_WINDOW")
            return int(value[0]) if value is not None and len(value) else 0
    except Exception:
        return 0


def is_window(window_id: int) -> bool:
    try:
        with _lock:
            _display().create_resource_object("window", window_id).get_attributes()
            return True
    except Exception:
        return False


def window_process_id(window_id: int) -> int:
    try:
        with _lock:
            dpy = _display()
            value = _property(dpy, dpy.create_resource_object("window", window_id), "_NET_WM_PID")
            if value is not None and len(value):
                return int(value[0])
            # O Tk não preenche _NET_WM_PID: pergunta ao servidor X de quem é a janela
            reply = dpy.res_query_client_ids(
                [{"client": window_id, "mask": res.LocalClientPIDMask}]
            )
            for item in reply.ids:
                if len(item.value):
                    return int(item.value[0])
            return 0
    except Exception:
        return 0


def activate_window(window_id: int, timeout: float = 0.6) -> bool:
    if get_foreground_window() == window_id:
        return True
    try:
        with _lock:
            dpy = _display()
            root = dpy.screen().root
            message = xevent.ClientMessage(
                window=dpy.create_resource_object("window", window_id),
                client_type=dpy.intern_atom("_NET_ACTIVE_WINDOW"),
                data=(32, [2, X.CurrentTime, 0, 0, 0]),  # 2 = pedido direto do usuário
            )
            root.send_event(
                message, event_mask=X.SubstructureRedirectMask | X.SubstructureNotifyMask
            )
            dpy.flush()
    except Exception:
        return False

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if get_foreground_window() == window_id:
            return True
        time.sleep(0.03)
    return False


def _is_terminal(window_id: int) -> bool:
    try:
        with _lock:
            wm_class = _display().create_resource_object("window", window_id).get_wm_class()
    except Exception:
        return False
    names = " ".join(wm_class or ()).lower()
    return any(name in names for name in _TERMINAL_CLASSES)


def send_paste(window_id: int) -> bool:
    """Envia Ctrl+V (ou Ctrl+Shift+V em terminais) para a janela em foco."""
    keysyms = [XK.XK_Control_L]
    if _is_terminal(window_id):
        keysyms.append(XK.XK_Shift_L)
    keysyms.append(XK.XK_v)
    try:
        with _lock:
            dpy = _display()
            codes = [dpy.keysym_to_keycode(keysym) for keysym in keysyms]
            if not all(codes):
                return False
            for code in codes:
                xtest.fake_input(dpy, X.KeyPress, code)
            for code in reversed(codes):
                xtest.fake_input(dpy, X.KeyRelease, code)
            dpy.sync()
            return True
    except Exception:
        return False


def set_window_shape(window_id: int, rects: list[tuple[int, int, int, int]]) -> bool:
    """Recorta a janela para os retângulos (x, y, largura, altura); o resto some da tela."""
    try:
        with _lock:
            dpy = _display()
            if not dpy.has_extension("SHAPE"):
                return False
            root_id = dpy.screen().root.id
            window = dpy.create_resource_object("window", window_id)
            # O Tk põe a janela dentro de um "wrapper": recorta até a de nível mais alto
            while True:
                window.shape_rectangles(shape.SO.Set, shape.SK.Bounding, 0, 0, 0, rects)
                parent = window.query_tree().parent
                if not parent or parent.id == root_id:
                    break
                window = parent
            dpy.sync()
            return True
    except Exception:
        return False
