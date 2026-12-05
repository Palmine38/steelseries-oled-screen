"""Client minimal de l'API GameSense de SteelSeries GG (écran OLED 128x40)."""
import http.client
import json
import logging
import os
import threading
import time

log = logging.getLogger(__name__)

CORE_PROPS = os.path.join(
    os.environ.get("PROGRAMDATA", r"C:\ProgramData"),
    "SteelSeries", "SteelSeries Engine 3", "coreProps.json",
)
GAME = "OLED_DASH"
EVENT = "FRAME"


class GameSense:
    def __init__(self):
        self.conn = None
        self.ready = False
        self.value = 0
        self.retry_at = 0.0
        self.last_error = None
        self._cond = threading.Condition()
        self._pending = None
        self._closing = False
        self._thread = None

    def _connect(self):
        with open(CORE_PROPS, encoding="utf-8") as f:
            host, port = json.load(f)["address"].rsplit(":", 1)
        if host not in ("127.0.0.1", "localhost"):
            raise ValueError(f"adresse GameSense inattendue : {host}")
        self.conn = http.client.HTTPConnection(host, int(port), timeout=2)

    def _post(self, path, obj):
        if self.conn is None:
            self._connect()
        body = json.dumps(obj, separators=(",", ":")).encode()
        try:
            self.conn.request("POST", path, body, {"Content-Type": "application/json"})
            resp = self.conn.getresponse()
            text = resp.read()
        except Exception:
            self.conn.close()
            self.conn = None
            raise
        if resp.status != 200:
            raise RuntimeError(f"{path} -> HTTP {resp.status} {text[:200]!r}")

    def _setup(self):
        self._post("/game_metadata", {
            "game": GAME,
            "game_display_name": "OLED Dash",
            "developer": "OLED Dash",
            "deinitialize_timer_length_ms": 15000,
        })
        self._post("/bind_game_event", {
            "game": GAME,
            "event": EVENT,
            "value_optional": True,
            "handlers": [{
                "device-type": "screened-128x40",
                "mode": "screen",
                "zone": "one",
                "datas": [{"has-text": False, "image-data": [0] * 640}],
            }],
        })
        self.ready = True

    def _fail(self, err, delay):
        self.ready = False
        self.retry_at = time.monotonic() + delay
        msg = str(err)
        if msg != self.last_error:
            log.warning("GameSense indisponible : %s", msg)
            self.last_error = msg

    def send(self, frame: bytes) -> bool:
        """Envoie une image 128x40 (640 octets, 1 bit par pixel). False si GG est injoignable."""
        if not self.ready:
            if time.monotonic() < self.retry_at:
                return False
            try:
                self._setup()
            except Exception as e:
                self._fail(e, 5)
                return False
            if self.last_error:
                log.info("GameSense connecté")
                self.last_error = None
        self.value = self.value % 100 + 1
        try:
            self._post("/game_event", {
                "game": GAME,
                "event": EVENT,
                "data": {"value": self.value, "frame": {"image-data-128x40": list(frame)}},
            })
        except Exception as e:
            self._fail(e, 2)
            return False
        return True

    def submit(self, frame: bytes):
        """Envoi non bloquant : un fil dédié envoie la dernière image soumise.
        Si GG met du temps à répondre, les images intermédiaires sont simplement sautées."""
        with self._cond:
            self._pending = frame
            self._cond.notify()
            if self._thread is None:
                self._thread = threading.Thread(target=self._run, name="gamesense", daemon=True)
                self._thread.start()

    def _run(self):
        while True:
            with self._cond:
                while self._pending is None and not self._closing:
                    self._cond.wait()
                if self._closing:
                    return
                frame, self._pending = self._pending, None
            if not self.send(frame):
                with self._cond:  # GG injoignable : on réessaiera avec la dernière image
                    if self._pending is None:
                        self._pending = frame
                time.sleep(0.5)

    def stop(self):
        """Rend l'écran à GG tout de suite (sinon il attend la fin du délai)."""
        with self._cond:
            self._closing = True
            self._cond.notify()
        if self._thread:
            self._thread.join(3)
        try:
            if self.ready:
                self._post("/stop_game", {"game": GAME})
        except Exception:
            pass
