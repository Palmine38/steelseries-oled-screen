"""Dessin 1 bit pour l'écran 128x40 : police 5x7 maison, barres, courbes."""
import unicodedata

from PIL import Image, ImageDraw

W, H = 128, 40

# Police 5x7 classique : 5 octets par caractère (colonnes, bit 0 = ligne du haut),
# ASCII 32..126 puis le symbole degré.
_FONT = (
    "0000000000" "00005f0000" "0007000700" "147f147f14" "242a7f2a12" "2313086462"
    "3649552250" "0005030000" "001c224100" "0041221c00" "082a1c2a08" "08083e0808"
    "0050300000" "0808080808" "0060600000" "2010080402" "3e5149453e" "00427f4000"
    "4261514946" "2141454b31" "1814127f10" "2745454539" "3c4a494930" "0171090503"
    "3649494936" "064949291e" "0036360000" "0056360000" "0008142241" "1414141414"
    "4122140800" "0201510906" "324979413e" "7e1111117e" "7f49494936" "3e41414122"
    "7f4141221c" "7f49494941" "7f09090101" "3e41415132" "7f0808087f" "00417f4100"
    "2040413f01" "7f08142241" "7f40404040" "7f0204027f" "7f0408107f" "3e4141413e"
    "7f09090906" "3e4151215e" "7f09192946" "4649494931" "01017f0101" "3f4040403f"
    "1f2040201f" "7f2018207f" "6314081463" "0304780403" "6151494543" "00007f4141"
    "0204081020" "41417f0000" "0402010204" "4040404040" "0001020400" "2054545478"
    "7f48444438" "3844444420" "384444487f" "3854545418" "087e090102" "081454543c"
    "7f08040478" "00447d4000" "2040443d00" "007f102844" "00417f4000" "7c04180478"
    "7c08040478" "3844444438" "7c14141408" "081414187c" "7c08040408" "4854545420"
    "043f444020" "3c4040207c" "1c2040201c" "3c4030403c" "4428102844" "0c5050503c"
    "4464544c44" "0008364100" "00007f0000" "0041360800" "1008081008"
    "0006090906"
)
assert len(_FONT) == 96 * 10
DEGREE = "\x7f"
# Minuscules accentuées (les majuscules perdent leur accent : pas la place en 7 px).
_EXTRA = {
    "é": "3854565518", "è": "3855565418", "ê": "3856555618", "ë": "3855545518",
    "à": "2055565478", "â": "2056555678", "ç": "3844c44420", "ù": "3c4142207c",
    "û": "3c4241227c", "ô": "3846454638", "î": "00457e4100", "ï": "00457c4100",
}
_glyphs = {}


def _glyph(ch, scale):
    key = (ch, scale)
    g = _glyphs.get(key)
    if g is None:
        if ch in _EXTRA:
            cols = bytes.fromhex(_EXTRA[ch])
        else:
            code = ord(ch) - 32
            if not 0 <= code < 96:
                code = ord("?") - 32
            cols = bytes.fromhex(_FONT[code * 10:code * 10 + 10])
        g = Image.new("1", (5 * scale, 8 * scale))  # 8e ligne : cédille
        px = g.load()
        for x, col in enumerate(cols):
            for y in range(8):
                if col >> y & 1:
                    for i in range(scale):
                        for j in range(scale):
                            px[x * scale + i, y * scale + j] = 1
        _glyphs[key] = g
    return g


def clean(s):
    """Ramène le texte aux caractères de la police (accents connus et ° conservés)."""
    out = []
    for ch in str(s):
        if ch in _EXTRA:
            out.append(ch)
        elif ch == "°":
            out.append(DEGREE)
        else:
            out.append(unicodedata.normalize("NFKD", ch).encode("ascii", "ignore").decode())
    return "".join(out)


class Canvas:
    def __init__(self):
        self.im = Image.new("1", (W, H))
        self.d = ImageDraw.Draw(self.im)

    def clear(self):
        self.d.rectangle((0, 0, W - 1, H - 1), fill=0)

    @staticmethod
    def tw(s, scale=1):
        n = len(clean(s))
        return max(0, n * 6 * scale - scale)

    def text(self, x, y, s, c=1, scale=1):
        for ch in clean(s):
            if ch != " ":
                self.im.paste(c, (x, y), _glyph(ch, scale))
            x += 6 * scale
        return x

    def rtext(self, right, y, s, c=1, scale=1):
        """Texte aligné à droite : `right` est la dernière colonne occupée."""
        return self.text(right - self.tw(s, scale) + 1, y, s, c, scale)

    def ctext(self, y, s, c=1, scale=1):
        return self.text((W - self.tw(s, scale)) // 2, y, s, c, scale)

    def rect(self, x, y, w, h, c=1):
        if w > 0 and h > 0:
            self.d.rectangle((x, y, x + w - 1, y + h - 1), fill=c)

    def box(self, x, y, w, h, c=1):
        self.d.rectangle((x, y, x + w - 1, y + h - 1), outline=c)

    def pixel(self, x, y, c=1):
        if 0 <= x < W and 0 <= y < H:
            self.im.putpixel((x, y), c)

    def bar(self, x, y, w, h, frac, c=1):
        frac = min(1.0, max(0.0, frac))
        self.box(x, y, w, h, c)
        self.rect(x + 1, y + 1, round((w - 2) * frac), h - 2, c)

    def graph(self, x, y, w, h, values, vmax=100.0, c=1):
        """Courbe remplie des `w` dernières valeurs, de gauche (ancien) à droite."""
        vals = list(values)[-w:]
        x0 = x + w - len(vals)
        bottom = y + h - 1
        for i, v in enumerate(vals):
            hh = round(min(1.0, max(0.0, v / vmax)) * h) if vmax else 0
            if hh:
                self.d.line((x0 + i, bottom - hh + 1, x0 + i, bottom), fill=c)
        self.d.line((x, bottom, x + w - 1, bottom), fill=c)

    def to_bytes(self, dx=0, dy=0):
        if dx or dy:
            im = Image.new("1", (W, H))
            im.paste(self.im, (dx, dy))
            return im.tobytes()
        return self.im.tobytes()
