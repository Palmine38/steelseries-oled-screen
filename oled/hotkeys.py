"""Raccourcis globaux Ctrl+Alt+... via des hooks bas niveau Windows.

Les touches capturées sont avalées (les autres applis ne les voient pas).
En mode commandes (Ctrl+Alt+Fin), les mêmes touches et la molette de la souris
marchent sans Ctrl+Alt.
Le hook souris n'est installé que pendant que Ctrl+Alt est maintenu ou que le mode
commandes est actif, pour ne pas faire passer chaque mouvement de souris par Python.
"""
import ctypes
import threading
from ctypes import wintypes as wt

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

LRESULT = ctypes.c_ssize_t
HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wt.WPARAM, wt.LPARAM)
user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wt.HINSTANCE, wt.DWORD]
user32.SetWindowsHookExW.restype = wt.HHOOK
user32.CallNextHookEx.argtypes = [wt.HHOOK, ctypes.c_int, wt.WPARAM, wt.LPARAM]
user32.CallNextHookEx.restype = LRESULT
user32.UnhookWindowsHookEx.argtypes = [wt.HHOOK]
user32.GetMessageW.argtypes = [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT]
user32.PostThreadMessageW.argtypes = [wt.DWORD, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
user32.GetAsyncKeyState.restype = ctypes.c_short
kernel32.GetModuleHandleW.argtypes = [wt.LPCWSTR]
kernel32.GetModuleHandleW.restype = wt.HMODULE


class _KBD(ctypes.Structure):
    _fields_ = [("vkCode", wt.DWORD), ("scanCode", wt.DWORD), ("flags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class _MSLL(ctypes.Structure):
    _fields_ = [("pt", wt.POINT), ("mouseData", wt.DWORD), ("flags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


WM_KEYDOWN, WM_SYSKEYDOWN, WM_MOUSEWHEEL, WM_QUIT = 0x100, 0x104, 0x20A, 0x12
WM_MOUSE_ON, WM_MOUSE_OFF = 0x8001, 0x8002
VK_CONTROL, VK_MENU = 0x11, 0x12
CTRL_KEYS, ALT_KEYS = {0xA2, 0xA3}, {0xA4, 0xA5}
OTHER_MODS = (0x10, 0x5B, 0x5C)  # Maj, Windows gauche/droite
VK_END = 0x23  # Ctrl+Alt+Fin : active / coupe le mode commandes
MODIFIERS = {0x10, 0x11, 0x12, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5, 0x5B, 0x5C}

KEYS = {
    0x25: "prev", 0x27: "next", 0x26: "up", 0x28: "down",
    0x0D: "ok", 0x1B: "back", 0x08: "back",
    0x21: "vol+", 0x22: "vol-",                 # Page préc. / Page suiv.
    0xAF: "wheel+", 0xAE: "wheel-", 0xAD: "mute",  # molette / bouton média du clavier
}
# Seulement en mode commandes, sans modificateur : Ctrl+Alt+5 / 6 restent libres
# (sur AZERTY ce sont AltGr+5 = [ et AltGr+6 = |).
MODE_KEYS = {0x35: "prev", 0x36: "next"}  # touches 5 et 6 de la rangée du haut
# Boutons de la souris, captés seulement en mode commandes : message -> (bouton, type).
MOUSE_BUTTONS = {
    0x201: ("left", "down"), 0x202: ("left", "up"), 0x203: ("left", "dbl"),
    0x204: ("right", "down"), 0x205: ("right", "up"), 0x206: ("right", "dbl"),
    0x207: ("middle", "down"), 0x208: ("middle", "up"), 0x209: ("middle", "dbl"),
    0x20B: ("x", "down"), 0x20C: ("x", "up"), 0x20D: ("x", "dbl"),
}
BUTTON_ACTIONS = {"left": "up", "right": "down", "middle": "ok", "x1": "prev", "x2": "next"}


def _down(vk):
    return user32.GetAsyncKeyState(vk) & 0x8000


class Hotkeys(threading.Thread):
    def __init__(self, emit):
        super().__init__(name="hotkeys", daemon=True)
        self.emit = emit
        self.tid = None
        self.mode = False  # mode commandes : les touches marchent sans Ctrl+Alt
        self.confirming = lambda: False  # une confirmation est affichée : toute autre touche annule
        self._swallowed = set()
        self._swallowed_x = set()
        self._mouse = None
        self._mouse_wanted = False
        self._wheel = 0
        self._kb_proc = HOOKPROC(self._on_key)
        self._ms_proc = HOOKPROC(self._on_mouse)

    def run(self):
        self.tid = kernel32.GetCurrentThreadId()
        hmod = kernel32.GetModuleHandleW(None)
        kb = user32.SetWindowsHookExW(13, self._kb_proc, hmod, 0)
        msg = wt.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_MOUSE_ON and not self._mouse:
                self._wheel = 0
                self._mouse = user32.SetWindowsHookExW(14, self._ms_proc, hmod, 0)
            elif msg.message == WM_MOUSE_OFF and self._mouse:
                user32.UnhookWindowsHookEx(self._mouse)
                self._mouse = None
        if self._mouse:
            user32.UnhookWindowsHookEx(self._mouse)
        user32.UnhookWindowsHookEx(kb)

    def stop(self):
        if self.tid:
            user32.PostThreadMessageW(self.tid, WM_QUIT, 0, 0)

    def _want_mouse(self, on):
        if on != self._mouse_wanted:
            self._mouse_wanted = on
            user32.PostThreadMessageW(self.tid, WM_MOUSE_ON if on else WM_MOUSE_OFF, 0, 0)

    def _on_key(self, code, wparam, lparam):
        if code == 0:
            k = _KBD.from_address(lparam)
            vk = k.vkCode
            down = wparam in (WM_KEYDOWN, WM_SYSKEYDOWN)
            if (down and vk not in KEYS and vk not in MODE_KEYS and vk != VK_END
                    and vk not in MODIFIERS and self.confirming()):
                self.emit("back")  # la touche continue vers l'appli, elle annule juste la confirmation
            if vk == VK_END:
                if down and _down(VK_CONTROL) and _down(VK_MENU):
                    if vk not in self._swallowed:  # pas de bascule en rafale si Fin reste enfoncée
                        self._swallowed.add(vk)
                        self.mode = not self.mode
                        self._want_mouse(True)  # Ctrl+Alt est encore maintenu
                        self.emit("mode_on" if self.mode else "mode_off")
                    return 1
                if vk in self._swallowed:
                    if not down:
                        self._swallowed.discard(vk)
                    return 1
            elif vk in KEYS or vk in MODE_KEYS:
                ctrl, alt = _down(VK_CONTROL), _down(VK_MENU)
                plain = self.mode and not (ctrl or alt or any(_down(m) for m in OTHER_MODS))
                if down and plain and vk in MODE_KEYS:
                    self._swallowed.add(vk)
                    self.emit(MODE_KEYS[vk])
                    return 1
                if down and vk in KEYS and (plain or (ctrl and alt)):
                    self._swallowed.add(vk)
                    self.emit(KEYS[vk])
                    return 1
                if vk in self._swallowed:
                    if not down:
                        self._swallowed.discard(vk)
                    return 1
            elif vk in CTRL_KEYS:
                self._want_mouse(self.mode or (down and bool(_down(VK_MENU))))
            elif vk in ALT_KEYS:
                self._want_mouse(self.mode or (down and bool(_down(VK_CONTROL))))
        return user32.CallNextHookEx(None, code, wparam, lparam)

    def _on_mouse(self, code, wparam, lparam):
        if code == 0 and wparam in MOUSE_BUTTONS:
            button, kind = MOUSE_BUTTONS[wparam]
            if button == "x":
                button += str(_MSLL.from_address(lparam).mouseData >> 16)  # x1 = arrière, x2 = avant
            if self.mode and kind != "up":
                self._swallowed_x.add(button)
                if kind == "down":
                    self.emit(BUTTON_ACTIONS.get(button, "next"))
                return 1
            if button in self._swallowed_x:  # relâché après la sortie du mode
                self._swallowed_x.discard(button)
                return 1
        elif code == 0 and wparam == WM_MOUSEWHEEL:
            ctrl, alt = _down(VK_CONTROL), _down(VK_MENU)
            plain = self.mode and not (ctrl or alt or any(_down(m) for m in OTHER_MODS))
            if plain or (ctrl and alt):
                m = _MSLL.from_address(lparam)
                self._wheel += ctypes.c_short(m.mouseData >> 16).value
                while abs(self._wheel) >= 120:
                    step = 120 if self._wheel > 0 else -120
                    self._wheel -= step
                    self.emit("wheel+" if step > 0 else "wheel-")
                return 1
            self._want_mouse(self.mode)
        return user32.CallNextHookEx(None, code, wparam, lparam)
