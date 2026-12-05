"""Les menus affichés sur l'écran. Chaque page lit ses données à son propre rythme
et uniquement quand elle est visible."""
import random
import time

from . import sensors
from .audio import MASTER
from .gfx import DEGREE, H, W

ROWS = (8, 16, 24, 32)  # lignes de liste : texte en y+1, surbrillance de y à y+8


def fmt_bytes(n):
    g = n / (1 << 30)
    if g >= 10:
        return f"{g:.0f}G"
    if g >= 1:
        return f"{g:.1f}G"
    return f"{n / (1 << 20):.0f}M"


class Page:
    title = ""
    period = 1.0
    fps = 2

    def __init__(self, app):
        self.app = app
        self._next = 0.0

    def enter(self):
        self._next = 0.0

    def tick(self, now):
        if now >= self._next:
            self._next = now + self.period
            self.poll()

    def poll(self):
        pass

    def on(self, act):
        pass

    def render(self, cv, now):
        pass

    def header(self, cv):
        """Titre du menu, en surbrillance quand le mode commandes est actif."""
        if self.app.control_mode:
            cv.rect(0, 0, cv.tw(self.title) + 2, 8)
            cv.text(1, 0, self.title, 0)
        else:
            cv.text(0, 0, self.title)


class ListPage(Page):
    """Liste défilante de 4 lignes avec une ligne sélectionnée (par clé, stable au rafraîchissement)."""

    def __init__(self, app):
        super().__init__(app)
        self.items = []  # [(clé, données)]
        self.sel_key = None
        self.top = 0

    @property
    def sel(self):
        for i, (k, _) in enumerate(self.items):
            if k == self.sel_key:
                return i
        return 0

    def move(self, d):
        if self.items:
            i = min(len(self.items) - 1, max(0, self.sel + d))
            self.sel_key = self.items[i][0]

    def visible(self):
        i = self.sel
        if i < self.top:
            self.top = i
        elif i >= self.top + len(ROWS):
            self.top = i - len(ROWS) + 1
        self.top = max(0, min(self.top, max(0, len(self.items) - len(ROWS))))
        return [(self.top + n, y, self.items[self.top + n])
                for n, y in enumerate(ROWS) if self.top + n < len(self.items)]

    def on(self, act):
        if act == "up":
            self.move(-1)
        elif act == "down":
            self.move(1)


class RamPage(ListPage):
    title = "RAM"
    period = 2.0

    def poll(self):
        self.used, self.total = sensors.ram()
        self.items = sensors.top_apps()[:30]
        if self.sel_key not in dict(self.items):
            self.sel_key = self.items[0][0] if self.items else None

    def on(self, act):
        super().on(act)
        if act == "ok" and self.items:
            name = self.items[self.sel][0]
            if name.lower() in sensors.PROTECTED:
                self.app.toast("Protégé")
            else:
                self.app.ask_confirm(name, lambda: self.kill(name))

    def kill(self, name):
        killed, denied = sensors.kill_app(name)
        if killed:
            self.app.toast(f"Terminé ({killed})")
        elif denied:
            self.app.toast("Accès refusé")
        else:
            self.app.toast("Déjà fermé")
        self._next = time.monotonic() + 0.4  # rafraîchit la liste juste après

    def render(self, cv, now):
        if not hasattr(self, "total"):
            return
        self.header(cv)
        cv.bar(21, 0, 44, 7, self.used / self.total)
        cv.rtext(126, 0, f"{self.used / (1 << 30):.1f}/{self.total / (1 << 30):.0f}G")
        for i, y, (name, mem) in self.visible():
            c = 1
            if i == self.sel:
                cv.rect(0, y, W, 9)
                c = 0
            label = name[:-4] if name.lower().endswith(".exe") else name
            cv.text(1, y + 1, label[:15], c)
            cv.rtext(126, y + 1, fmt_bytes(mem), c)


class OverviewPage(Page):
    """Résumé : CPU, GPU et RAM sur une seule page."""
    title = "RÉSUMÉ"

    def poll(self):
        self.app.gpu.poll()
        self.used, self.total = sensors.ram()

    def _row(self, cv, y, label, pct, right):
        if self.app.control_mode:  # même repère que le titre des autres menus
            cv.rect(0, y - 1, 19, 9)
            cv.text(1, y, label, 0)
        else:
            cv.text(0, y, label)
        if pct is not None:
            cv.rtext(45, y, f"{pct:.0f}%")
            cv.bar(49, y, 40, 7, pct / 100)
        cv.rtext(126, y, right)

    def render(self, cv, now):
        cpu, g = self.app.cpu, self.app.gpu
        temp = lambda t: f"{t}{DEGREE}C" if t is not None else ""
        self._row(cv, 1, "CPU", cpu.pct, temp(cpu.temp))
        if g.ok:
            self._row(cv, 14, "GPU", g.util, temp(g.temp))
        else:
            self._row(cv, 14, "GPU", None, "n/d")
        if hasattr(self, "total"):
            self._row(cv, 27, "RAM", self.used / self.total * 100, f"{self.used / (1 << 30):.1f}G")


class CpuPage(Page):
    title = "CPU"  # mesures faites par l'appli chaque seconde (pour l'historique)

    def on(self, act):
        if act == "ok":
            self.app.cpu.reset_minmax()
            self.app.toast("Min/max remis à 0")

    def render(self, cv, now):
        cpu = self.app.cpu
        self.header(cv)
        cv.text(22, 0, f"{cpu.pct:3.0f}%")
        if cpu.mhz:
            cv.text(52, 0, f"{cpu.mhz / 1000:.1f}GHz")
        if cpu.temp is not None:
            cv.rtext(126, 0, f"{cpu.temp}{DEGREE}C")
        if cpu.temp_max is not None:
            cv.text(0, 9, f"Min {cpu.temp_min}{DEGREE}C")
            cv.rtext(126, 9, f"Max {cpu.temp_max}{DEGREE}C")
        cv.graph(0, 18, 88, 22, cpu.hist)
        n = len(cpu.cores) or 1
        x0, width = 92, W - 93
        bw = max(1, (width + 1) // n - 1)
        for i, v in enumerate(cpu.cores):
            h = max(1, round(v / 100 * 22))
            cv.rect(x0 + i * (bw + 1), 40 - h, bw, h)


class GpuPage(Page):
    title = "GPU"

    def poll(self):
        self.app.gpu.poll()

    def render(self, cv, now):
        g = self.app.gpu
        self.header(cv)
        if not g.ok:
            cv.ctext(20, "GPU non dispo")
            return
        if g.util is not None:
            cv.text(22, 0, f"{g.util:3d}%")
        if g.power is not None:
            cv.text(52, 0, f"{g.power:.0f}W")
        if g.temp is not None:
            cv.rtext(126, 0, f"{g.temp}{DEGREE}C")
        cv.text(0, 9, "VRAM")
        if g.mem_total:
            cv.bar(27, 9, 46, 7, g.mem_used / g.mem_total)
            cv.rtext(126, 9, f"{g.mem_used / (1 << 30):.1f}/{g.mem_total / (1 << 30):.0f}G")
        cv.graph(0, 18, 88, 22, g.hist)
        if g.clock is not None:
            cv.rtext(126, 24, f"{g.clock}")
            cv.rtext(126, 32, "MHz")


class MixerPage(ListPage):
    title = "SON"

    def poll(self):
        self.app.mixer.refresh()
        self.items = [(ch.name, ch) for ch in self.app.mixer.channels]
        if self.sel_key not in dict(self.items):
            self.sel_key = MASTER

    def on(self, act):
        super().on(act)
        mixer, cfg = self.app.mixer, self.app.cfg
        if not self.items:
            self.poll()
        name = self.sel_key
        if act in ("vol+", "vol-"):
            step = cfg["volume_step_keys"] / 100
            mixer.change(name, step if act == "vol+" else -step)
        elif act in ("wheel+", "wheel-"):
            step = cfg["volume_step_wheel"] / 100
            mixer.change(name, step if act == "wheel+" else -step)
        elif act in ("ok", "mute"):
            mixer.change(name, toggle_mute=True)

    def render(self, cv, now):
        self.header(cv)
        if not self.items:
            cv.ctext(20, "Aucun son")
            return
        cv.rtext(126, 0, f"{self.sel + 1}/{len(self.items)}")
        for i, y, (name, ch) in self.visible():
            c = 1
            if i == self.sel:
                cv.rect(0, y, W, 9)
                c = 0
            vol, muted = self.app.mixer.levels.get(name, (0.0, False))
            cv.text(1, y + 1, ch.label[:9], c)
            cv.bar(57, y + 2, 44, 5, 0 if muted else vol, c)
            cv.rtext(126, y + 1, "mut" if muted else f"{round(vol * 100)}", c)


class SaverPage(Page):
    """Écran de veille anti-marquage. Haut/Bas change d'animation."""
    title = "VEILLE"
    STYLES = ("bille", "horloge", "pluie", "noir")
    NAMES = {"bille": "Bille", "horloge": "Horloge", "pluie": "Pluie", "noir": "Écran noir"}
    BALL = 4  # diamètre de la bille, en pixels

    def __init__(self, app):
        super().__init__(app)
        self.label_until = 0.0
        self.ball = [random.uniform(0, W - self.BALL), random.uniform(0, H - self.BALL)]
        self.ball_vel = [14.0, 9.0]  # pixels par seconde
        self.ball_at = 0.0
        self.drops = [[random.randrange(W), random.uniform(-H, H), random.uniform(0.6, 1.8)] for _ in range(22)]
        self.clock_pos = [random.uniform(0, 40), random.uniform(0, 18)]
        self.clock_vel = [0.35, 0.2]

    @property
    def fps(self):
        return {"bille": 10, "pluie": 10, "horloge": 4, "noir": 1}[self.style]

    @property
    def style(self):
        s = self.app.cfg["saver_style"]
        return s if s in self.STYLES else "bille"

    def enter(self):
        super().enter()
        self.label_until = time.monotonic() + 2

    def on(self, act):
        if act in ("up", "down"):
            i = self.STYLES.index(self.style) + (1 if act == "down" else -1)
            self.app.cfg["saver_style"] = self.STYLES[i % len(self.STYLES)]
            self.app.save_cfg()
            self.label_until = time.monotonic() + 2

    def _move_ball(self, now):
        """Avance la bille selon le temps écoulé ; à chaque rebond l'angle varie un peu
        pour qu'elle ne repasse pas toujours sur les mêmes pixels."""
        dt = min(0.5, now - self.ball_at) if self.ball_at else 0.0
        self.ball_at = now
        p, v = self.ball, self.ball_vel
        for k, lim in ((0, W - self.BALL), (1, H - self.BALL)):
            p[k] += v[k] * dt
            if not 0 <= p[k] <= lim:
                p[k] = min(max(p[k], 0), lim)
                v[k] = -v[k] * random.uniform(0.85, 1.15)
                v[k] = max(6.0, min(20.0, abs(v[k]))) * (1 if v[k] > 0 else -1)

    def render(self, cv, now, label=True):
        style = self.style
        if style == "bille":
            self._move_ball(now)
            x, y = round(self.ball[0]), round(self.ball[1])
            cv.d.ellipse((x, y, x + self.BALL - 1, y + self.BALL - 1), fill=1)
        elif style == "pluie":
            for d in self.drops:
                d[1] += d[2]
                if d[1] - 5 > H:
                    d[:] = [random.randrange(W), random.uniform(-10, 0), random.uniform(0.6, 1.8)]
                y = int(d[1])
                for k in range(4):
                    if (k == 0) or (k + y) % 2 == 0:
                        cv.pixel(d[0], y - k)
        elif style == "horloge":
            txt = time.strftime("%H:%M")
            tw, th = cv.tw(txt, 3), 21
            p, v = self.clock_pos, self.clock_vel
            for k, lim in ((0, W - tw), (1, H - th)):
                p[k] += v[k]
                if not 0 <= p[k] <= lim:
                    v[k] = -v[k]
                    p[k] = min(max(p[k], 0), lim)
            cv.text(int(p[0]), int(p[1]), txt, scale=3)
        if label and now < self.label_until:
            name = self.NAMES[style]
            w = cv.tw(name) + 4
            cv.rect((W - w) // 2, 30, w, 10, 0)
            cv.box((W - w) // 2, 30, w, 10)
            cv.ctext(32, name)


def draw_overlay(cv, lines, inverted=False):
    """Encadré centré pour une confirmation ou une notification."""
    h = 10 * len(lines) + 2
    w = max(cv.tw(t) for t in lines) + 8
    x, y = (W - w) // 2, (H - h) // 2
    cv.rect(x - 1, y - 1, w + 2, h + 2, 0)
    if inverted:
        cv.rect(x, y, w, h)
    else:
        cv.box(x, y, w, h)
    for i, t in enumerate(lines):
        cv.ctext(y + 2 + i * 10, t, 0 if inverted else 1)

