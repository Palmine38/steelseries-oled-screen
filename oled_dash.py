"""OLED Dash : tableau de bord pour l'écran OLED 128x40 des claviers SteelSeries (via GG / GameSense).

Raccourcis (Ctrl+Alt maintenus) :
  ← / →            menu précédent / suivant
  ↑ / ↓            se déplacer dans la liste (ou changer d'animation sur la veille)
  Entrée           RAM : terminer l'app (confirmer avec Entrée) — Son : couper / remettre
  Échap / Retour   annuler
  molette          volume de l'app sélectionnée (souris ou molette du clavier)
  Page préc./suiv. volume par pas plus gros
  Fin              mode commandes : les touches ci-dessus et la molette de la souris
                   marchent sans Ctrl+Alt (+ 5 / 6 = menu préc. / suiv.) ;
                   Ctrl+Alt+Fin à nouveau pour sortir
"""
import ctypes
import json
import logging
import logging.handlers
import os
import queue
import sys
import threading
import time

APP_DIR = os.path.dirname(os.path.abspath(__file__))
CFG_PATH = os.path.join(APP_DIR, "config.json")
LOG_PATH = os.path.join(APP_DIR, "oled_dash.log")

DEFAULTS = {
    "saver_after_s": 120,       # veille auto après X s sans toucher le PC
    "blank_after_min": 20,      # écran noir après X min sans toucher le PC
    "saver_style": "bille",     # bille | horloge | pluie | noir
    "volume_step_wheel": 2,     # % par cran de molette
    "volume_step_keys": 5,      # % par Page préc./suiv.
    "pixel_shift": True,        # décale l'image d'1 px chaque minute (anti-marquage)
    "control_mode_timeout_s": 8,  # retour au mode normal après X s sans commande (0 = jamais)
    "page": 0,
}

log = logging.getLogger("oled_dash")


def load_cfg():
    cfg = dict(DEFAULTS)
    try:
        with open(CFG_PATH, encoding="utf-8") as f:
            cfg.update({k: v for k, v in json.load(f).items() if k in DEFAULTS})
    except FileNotFoundError:
        pass
    except Exception as e:
        log.warning("config.json illisible, valeurs par défaut utilisées : %s", e)
    return cfg


class _LastInput(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]


def idle_seconds():
    """Temps depuis la dernière action clavier/souris sur le PC."""
    li = _LastInput(ctypes.sizeof(_LastInput), 0)
    if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(li)):
        return 0.0
    return ((ctypes.windll.kernel32.GetTickCount() - li.dwTime) & 0xFFFFFFFF) / 1000


class App:
    def __init__(self):
        from oled.audio import Mixer
        from oled.gamesense import GameSense
        from oled.gfx import Canvas
        from oled.pages import CpuPage, GpuPage, MixerPage, OverviewPage, RamPage, SaverPage
        from oled.sensors import Cpu, Gpu

        self.cfg = load_cfg()
        self.q = queue.Queue()
        self.gs = GameSense()
        self.cv = Canvas()
        self.cpu, self.gpu, self.mixer = Cpu(), Gpu(), Mixer()
        self.pages = [OverviewPage(self), RamPage(self), CpuPage(self), GpuPage(self), MixerPage(self), SaverPage(self)]
        self.MixerPage = MixerPage
        self.saver = self.pages[-1]
        self.idx = self.cfg["page"] if 0 <= self.cfg["page"] < len(self.pages) else 0
        self._toast = None      # (texte, fin)
        self._confirm = None    # (nom, action, fin)
        self.auto_saver = False
        self.blank = False
        self.last_action = time.monotonic()
        self.last_frame = None
        self.last_sent = 0.0
        self.running = True
        self.icon = None
        self.hk = None
        self.control_mode = False

    @property
    def page(self):
        return self.pages[self.idx]

    def save_cfg(self):
        try:
            with open(CFG_PATH, "w", encoding="utf-8") as f:
                json.dump(self.cfg, f, indent=2, ensure_ascii=False)
        except OSError as e:
            log.warning("Impossible d'écrire config.json : %s", e)

    def toast(self, text, secs=1.5):
        self._toast = (text, time.monotonic() + secs)

    def ask_confirm(self, name, action):
        self._confirm = (name, action, time.monotonic() + 6)

    def set_control_mode(self, on):
        """Mode commandes : flèches, Entrée, Échap… marchent sans Ctrl+Alt (Ctrl+Alt+Fin pour basculer)."""
        self.control_mode = on
        if self.hk:
            self.hk.mode = on
            if not on:
                self.hk._want_mouse(False)  # le hook souris n'a plus de raison d'être
        self.toast("Mode commandes" if on else "Mode normal")

    def goto(self, idx):
        self.idx = idx % len(self.pages)
        self.cfg["page"] = self.idx
        self.page.enter()

    # --- entrées ---------------------------------------------------------
    def handle(self, act):
        self.last_action = time.monotonic()
        if act == "quit":
            self.running = False
            return
        if act in ("mode_on", "mode_off"):
            self.set_control_mode(act == "mode_on")
            self.auto_saver = self.blank = False
            return
        if self.auto_saver or self.blank:
            self.auto_saver = self.blank = False  # la 1re touche ne fait que réveiller l'écran
            return
        if self._confirm:
            _, action, _ = self._confirm
            self._confirm = None
            if act == "ok":
                action()
            else:
                self.toast("Annulé")
            return
        if act in ("prev", "next"):
            self.goto(self.idx + (1 if act == "next" else -1))
            return
        if act == "saver":
            self.goto(self.pages.index(self.saver))
            return
        if act in ("vol+", "vol-", "wheel+", "wheel-", "mute") and not isinstance(self.page, self.MixerPage):
            self.goto(next(i for i, p in enumerate(self.pages) if isinstance(p, self.MixerPage)))
            self.page.tick(time.monotonic())
        self.page.on(act)

    # --- affichage -------------------------------------------------------
    def render(self, now):
        from oled.pages import draw_overlay

        cv = self.cv
        cv.clear()
        dx = dy = 0
        if self.blank:
            fps = 1
        elif self.auto_saver:
            self.saver.render(cv, now, label=False)
            fps = self.saver.fps
        else:
            page = self.page
            page.tick(now)
            page.render(cv, now)
            fps = page.fps
            if self._confirm and now > self._confirm[2]:
                self._confirm = None
            if self._toast and now > self._toast[1]:
                self._toast = None
            if self._confirm:
                name = self._confirm[0]
                label = name[:-4] if name.lower().endswith(".exe") else name
                draw_overlay(cv, ["Terminer " + label[:9] + " ?"])
            elif self._toast:
                draw_overlay(cv, [self._toast[0]], inverted=True)
            if self.cfg["pixel_shift"] and page is not self.saver:
                # Décalage horizontal seulement : tout est dessiné avec 1 px de marge à droite,
                # alors que les listes descendent jusqu'à la dernière ligne de pixels.
                dx = int(time.time() // 60) % 2
        frame = cv.to_bytes(dx, dy)
        if frame != self.last_frame or now - self.last_sent >= 10:
            self.gs.submit(frame)
            self.last_frame, self.last_sent = frame, now
        return fps

    def update_idle(self, now):
        timeout = self.cfg["control_mode_timeout_s"]
        if self.control_mode and timeout and now - self.last_action >= timeout:
            self.set_control_mode(False)
        idle = min(idle_seconds(), now - self.last_action)
        after = self.cfg["saver_after_s"]
        if idle < 1:
            self.auto_saver = self.blank = False
        elif idle >= self.cfg["blank_after_min"] * 60:
            self.blank = True
        elif idle >= after and self.page is not self.saver:
            self.auto_saver = True

    # --- boucle ----------------------------------------------------------
    def start_tray(self):
        try:
            import pystray
            from PIL import Image, ImageDraw
        except ImportError:
            return
        img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle((2, 12, 61, 51), 7, fill=(15, 15, 15, 255), outline=(255, 255, 255, 255), width=4)
        d.rectangle((13, 24, 38, 29), fill="white")
        d.rectangle((13, 34, 50, 39), fill="white")
        put = self.q.put
        self.icon = pystray.Icon("oled_dash", img, "OLED Dash", pystray.Menu(
            pystray.MenuItem("Écran suivant", lambda: put("next"), default=True),
            pystray.MenuItem("Écran de veille", lambda: put("saver")),
            pystray.MenuItem("Ouvrir le dossier", lambda: os.startfile(APP_DIR)),
            pystray.MenuItem("Quitter", lambda: put("quit")),
        ))
        threading.Thread(target=self.icon.run, name="tray", daemon=True).start()

    def run(self):
        from oled.hotkeys import Hotkeys

        hk = self.hk = Hotkeys(self.q.put)
        hk.confirming = lambda: self._confirm is not None
        hk.start()
        self.start_tray()
        self.page.enter()
        next_frame = next_cpu = 0.0
        while self.running:
            timeout = max(0.0, min(next_frame, next_cpu) - time.monotonic())
            dirty = False
            try:
                act = self.q.get(timeout=timeout)
                while True:
                    self.handle(act)
                    dirty = True
                    act = self.q.get_nowait()
            except queue.Empty:
                pass
            except Exception:
                log.exception("Erreur sur une commande")
            if not self.running:
                break
            now = time.monotonic()
            try:
                if now >= next_cpu:
                    next_cpu = now + 1
                    # Température lue en continu (toutes les 2 s) pour que le min/max
                    # couvre aussi les moments où un autre menu est affiché.
                    self.cpu.poll(with_temp=True)
                    self.update_idle(now)
                if dirty or now >= next_frame:
                    next_frame = now + 1 / self.render(now)
            except Exception:
                log.exception("Erreur d'affichage")
                next_frame = now + 1
        hk.stop()
        if self.icon:
            self.icon.stop()
        self.gs.stop()
        self.save_cfg()


def main():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[logging.handlers.RotatingFileHandler(LOG_PATH, maxBytes=200_000, backupCount=1, encoding="utf-8")],
    )
    logging.getLogger("comtypes").setLevel(logging.WARNING)
    # Une seule instance à la fois.
    ctypes.windll.kernel32.CreateMutexW(None, False, "Local\\OLEDDash")
    if ctypes.windll.kernel32.GetLastError() == 183:
        return
    log.info("Démarrage (admin=%s)", bool(ctypes.windll.shell32.IsUserAnAdmin()))
    try:
        App().run()
    except Exception:
        log.exception("Arrêt sur erreur")
        raise
    log.info("Arrêt")


if __name__ == "__main__":
    sys.path.insert(0, APP_DIR)
    main()
