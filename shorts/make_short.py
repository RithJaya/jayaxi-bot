"""
Jaya XI - weekly YouTube Short generator.

Reads shorts/week.txt (results + table), draws an animated 1080x1920 video
with Pillow and encodes it with ffmpeg.

    python shorts/make_short.py                 -> shorts/out/jayaxi_short.mp4
    python shorts/make_short.py --preview       -> also saves a few PNG frames

Needs: Pillow (pip install pillow) and ffmpeg. Khmer text needs a Khmer
font such as Noto Sans Khmer (the GitHub workflow installs it); without one
the video is made in English only.
"""

import glob
import math
import os
import re
import subprocess
import sys

from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import sound  # noqa: E402  (shorts/sound.py - music and sound effects made in Python)

OUT_DIR = os.path.join(HERE, "out")
W, H, FPS = 1080, 1920, 30

# YouTube Shorts covers the right edge (like/comment buttons) and the bottom
# (title, channel name) with its own buttons. The result cards and the table are
# drawn at full size and then shrunk into this safe box so nothing hides under them.
SAFE_X0, SAFE_SCALE = 30, 0.86

# ---------- brand ----------
NAVY_TOP = (6, 18, 44)
NAVY_BOT = (14, 44, 96)
CARD = (18, 48, 98)
RED = (224, 49, 58)
BLUE = (31, 79, 209)
GOLD = (232, 182, 76)
WHITE = (255, 255, 255)
MUTED = (150, 168, 205)
INK = (8, 22, 52)

# display name, 3-letter code, badge colour, words that identify the club
CLUBS = [
    ("Phnom Penh Crown", "PPC", (200, 30, 45), ["phnom penh crown", "crown", "ppcfc"]),
    ("Boeung Ket", "BKT", (36, 110, 220), ["boeung ket", "boeungket"]),
    ("Svay Rieng", "PKR", (0, 150, 200), ["svay rieng", "preah khan", "pkr"]),
    ("Visakha", "VSK", (30, 60, 160), ["visakha"]),
    ("Nagaworld", "NGW", (190, 140, 30), ["nagaworld", "naga world"]),
    ("ISI Dangkor", "ISI", (120, 60, 180), ["isi", "dangkor"]),
    ("Kampong Dewa", "MKD", (20, 120, 90), ["kampong dewa", "kompong dewa", "mkd", "moi"]),
    ("Life FC", "LFC", (230, 120, 30), ["life fc", "life"]),
    ("Kirivong", "KSS", (200, 60, 120), ["kirivong"]),
    ("RCAF", "RCA", (90, 110, 60), ["armed forces", "rcaf", "army"]),
    ("Angkor Tiger", "ANG", (230, 90, 20), ["angkor tiger"]),
]


def club_info(name):
    low = name.lower()
    for disp, code, color, words in CLUBS:
        if any(w in low for w in words):
            return disp, code, color
    initials = "".join(p[0] for p in name.split()[:3]).upper() or "?"
    return name, initials, (90, 100, 130)


# ---------- fonts ----------
def find_font(patterns):
    roots = [os.path.join(HERE, "fonts"), "/usr/share/fonts", "/usr/local/share/fonts",
             os.path.expanduser("~/.fonts"), "C:/Windows/Fonts"]
    for pat in patterns:
        for root in roots:
            hits = sorted(glob.glob(os.path.join(root, "**", pat), recursive=True))
            if hits:
                return hits[0]
    return None


LATIN_BLACK = find_font(["Inter-Black.otf", "Inter-ExtraBold.otf", "Inter*Black*",
                         "DejaVuSans-Bold.ttf", "LiberationSans-Bold.ttf", "arialbd.ttf"])
LATIN_BOLD = find_font(["Inter-Bold.otf", "Inter-SemiBold.otf", "DejaVuSans-Bold.ttf",
                        "LiberationSans-Bold.ttf", "arialbd.ttf"]) or LATIN_BLACK
LATIN_REG = find_font(["Inter-Medium.otf", "Inter-Regular.otf", "DejaVuSans.ttf",
                       "LiberationSans-Regular.ttf", "arial.ttf"]) or LATIN_BOLD
KHMER = find_font(["NotoSansKhmer-Bold.ttf", "NotoSansKhmer*Bold*", "NotoSansKhmer*.ttf",
                   "NotoSerifKhmer*.ttf", "KhmerOS*.ttf", "Battambang*.ttf", "Hanuman*.ttf",
                   "khmerui*.ttf", "LeelawUI*.ttf"])

_font_cache = {}


def font(path, size):
    key = (path, size)
    if key not in _font_cache:
        if path is None:
            _font_cache[key] = ImageFont.load_default(size)
        else:
            f = ImageFont.truetype(path, size)
            try:                                       # variable fonts: pick Bold
                if b"Bold" in f.get_variation_names():
                    f.set_variation_by_name("Bold")
            except Exception:
                pass
            _font_cache[key] = f
    return _font_cache[key]


def text_w(fnt, text):
    l, t, r, b = fnt.getbbox(text)
    return r - l


def fit(path, text, size, max_w, min_size=24):
    while size > min_size and text_w(font(path, size), text) > max_w:
        size -= 2
    return font(path, size)


def draw_center(d, text, fnt, cx, y, fill):
    d.text((cx, y), text, font=fnt, fill=fill, anchor="mt")


# ---------- easing / compositing ----------
def ease_out(x):
    x = max(0.0, min(1.0, x))
    return 1 - (1 - x) ** 3


def prog(t, start, dur):
    return ease_out((t - start) / dur) if dur > 0 else 1.0


def paste(base, layer, x, y, alpha=1.0):
    if alpha <= 0:
        return
    if alpha < 1:
        layer = layer.copy()
        a = layer.getchannel("A").point(lambda v: int(v * alpha))
        layer.putalpha(a)
    base.alpha_composite(layer, (int(x), int(y)))


def layer(w, h):
    return Image.new("RGBA", (w, h), (0, 0, 0, 0))


def paste_safe(frame, body, y_from=380, y_to=400):
    """Shrink the part of `body` below y_from into the safe box, starting at y_to."""
    region = body.crop((0, y_from, W, H))
    region = region.resize((int(W * SAFE_SCALE), int((H - y_from) * SAFE_SCALE)), Image.BILINEAR)
    frame.alpha_composite(region, (SAFE_X0, y_to))


# ---------- background ----------
def make_background():
    bg = Image.new("RGBA", (W, H))
    d = ImageDraw.Draw(bg)
    for y in range(H):
        k = y / H
        d.line([(0, y), (W, y)], fill=tuple(int(a + (b - a) * k) for a, b in zip(NAVY_TOP, NAVY_BOT)))
    over = layer(W, H)
    od = ImageDraw.Draw(over)
    for i in range(-H, W, 90):                         # soft diagonal stripes
        od.line([(i, H), (i + H, 0)], fill=(255, 255, 255, 10), width=26)
    # Angkor-style towers along the bottom
    base_y = H - 120
    for cx, tw, th in [(540, 150, 430), (330, 120, 320), (750, 120, 320), (150, 100, 230), (930, 100, 230)]:
        pts = [(cx - tw // 2, base_y), (cx - tw // 3, base_y - th * 0.55), (cx - tw // 6, base_y - th * 0.85),
               (cx, base_y - th), (cx + tw // 6, base_y - th * 0.85), (cx + tw // 3, base_y - th * 0.55),
               (cx + tw // 2, base_y)]
        od.polygon(pts, fill=(255, 255, 255, 14))
    od.rectangle([0, base_y, W, base_y + 16], fill=(255, 255, 255, 14))
    bg.alpha_composite(over)
    # Cambodian flag colours stripe at the very bottom
    d = ImageDraw.Draw(bg)
    d.rectangle([0, H - 36, W, H - 24], fill=BLUE)
    d.rectangle([0, H - 24, W, H - 12], fill=RED)
    d.rectangle([0, H - 12, W, H], fill=BLUE)
    return bg


def wordmark(size):
    """'JAYA XI' with XI in gold."""
    f = font(LATIN_BLACK, size)
    a, b = "JAYA ", "XI"
    wa, wb = text_w(f, a), text_w(f, b)
    l, t, r, btm = f.getbbox(a + b)
    img = layer(wa + wb + 20, btm + 20)
    d = ImageDraw.Draw(img)
    d.text((0, 0), a, font=f, fill=WHITE)
    d.text((wa, 0), b, font=f, fill=GOLD)
    return img


LOGO_DIR = os.path.join(HERE, "logos")
_logo_cache = {}


def find_logo(code):
    """shorts/logos/PPC.png - any case, any image type (png, jpg, webp, jfif...),
    and also names like "PPC.png.png" or "ppc logo.jpg"."""
    if code not in _logo_cache:
        _logo_cache[code] = None
        if os.path.isdir(LOGO_DIR):
            for fn in sorted(os.listdir(LOGO_DIR)):
                stem = re.split(r"[ ._\-]", fn.strip())[0].upper()
                if stem != code.upper() or fn.lower().endswith(".txt"):
                    continue
                try:
                    _logo_cache[code] = Image.open(os.path.join(LOGO_DIR, fn)).convert("RGBA")
                    break
                except Exception as e:
                    print(f"  [logo] can't open {fn}: {e}")
    return _logo_cache[code]


def report_logos():
    if not os.path.isdir(LOGO_DIR):
        print("  [logo] folder shorts/logos not found")
        return
    files = [f for f in sorted(os.listdir(LOGO_DIR)) if not f.lower().endswith(".txt")]
    codes = {c for _, c, _, _ in CLUBS}
    print(f"  [logo] files in shorts/logos: {files or 'none'}")
    for f in files:
        stem = re.split(r"[ ._\-]", f.strip())[0].upper()
        if stem not in codes:
            print(f"  [logo] '{f}' does not match any club code {sorted(codes)}")


def badge(code, color, r):
    img = layer(2 * r + 8, 2 * r + 8)
    d = ImageDraw.Draw(img)
    logo = find_logo(code)
    if logo is not None:
        d.ellipse([4, 4, 4 + 2 * r, 4 + 2 * r], fill=WHITE, outline=color, width=max(3, r // 12))
        box = int(r * 1.62)                             # logo fits inside the circle
        lg = logo.copy()
        lg.thumbnail((box, box), Image.LANCZOS)
        img.alpha_composite(lg, (4 + r - lg.width // 2, 4 + r - lg.height // 2))
        return img
    d.ellipse([4, 4, 4 + 2 * r, 4 + 2 * r], fill=color, outline=WHITE, width=max(3, r // 12))
    f = fit(LATIN_BLACK, code, int(r * 0.72), int(r * 1.5))
    d.text((4 + r, 4 + r), code, font=f, fill=WHITE, anchor="mm")
    return img


# ---------- input ----------
def read_week(path):
    data = {"TITLE": "CPL", "SUBTITLE": "Results", "SUBTITLE_KM": "",
            "TELEGRAM": "t.me/jayaxikh", "YOUTUBE": "@jayaxikh",
            "results": [], "table": []}
    section = None
    with open(path, encoding="utf-8") as f:
        for raw in f:
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("[") and line.endswith("]"):
                section = line[1:-1].lower()
                continue
            if section is None and ":" in line:
                k, v = line.split(":", 1)
                data[k.strip().upper()] = v.strip()
                continue
            parts = [p.strip() for p in line.split("|")]
            if section == "results" and len(parts) == 3:
                data["results"].append(parts)
            elif section == "table" and len(parts) >= 3:
                data["table"].append(parts[:3])
    return data


# ---------- scenes ----------
def pick_hook(results):
    """The result that grabs attention most: big margins and lots of goals win."""
    best, best_key = None, None
    for home, score, away in results:
        try:
            hg, ag = [int(x) for x in score.replace("–", "-").split("-")]
        except ValueError:
            continue
        key = (abs(hg - ag) + 0.5 * (hg + ag), hg + ag)
        if best_key is None or key > best_key:
            best, best_key = (home, hg, ag, away), key
    return best


class Hook:
    """First 2 seconds: the week's biggest result, slammed onto the screen."""
    PUNCH = 0.35            # when the score lands (the sound 'hit' is timed to this)

    def __init__(self, data):
        self.pick = pick_hook(data["results"])
        self.dur = 2.2 if self.pick else 0
        if not self.pick:
            return
        home, hg, ag, away = self.pick
        self.label = layer(W, 200)
        d = ImageDraw.Draw(self.label)
        draw_center(d, "RESULT OF THE WEEK", font(LATIN_BLACK, 64), W // 2, 0, GOLD)
        km = data.get("HOOK_KM", "លទ្ធផលក្តៅប្រចាំសប្តាហ៍")
        if KHMER and km:
            draw_center(d, km, fit(KHMER, km, 60, 820), W // 2, 95, WHITE)
        self.sides = []
        for cx, name, mine, theirs in [(290, home, hg, ag), (790, away, ag, hg)]:
            disp, code, col = club_info(name)
            b = badge(code, col, 125)
            nm = layer(460, 80)
            ImageDraw.Draw(nm).text((230, 0), disp, font=fit(LATIN_BOLD, disp, 48, 440),
                                    fill=WHITE if mine >= theirs else MUTED, anchor="mt")
            self.sides.append((cx, b, nm))
        txt = f"{hg} - {ag}"
        self.score = layer(W, 330)
        ImageDraw.Draw(self.score).text((W // 2, 165), txt, font=fit(LATIN_BLACK, txt, 250, 840),
                                        fill=WHITE, anchor="mm")

    def draw(self, f, t):
        p = prog(t, 0.0, 0.35)
        paste(f, self.label, 0, 330 + 40 * (1 - p), p)
        pb = prog(t, 0.05, 0.35)
        for i, (cx, b, nm) in enumerate(self.sides):
            dx = (-1 if i == 0 else 1) * 320 * (1 - pb)
            paste(f, b, cx - b.width // 2 + dx, 620, pb)
            paste(f, nm, cx - nm.width // 2 + dx, 905, pb)
        if t >= self.PUNCH:
            k = (t - self.PUNCH) / 0.22
            s = 1.0 + 0.7 * (1 - ease_out(k))           # lands big, settles to normal size
            sc = self.score if s <= 1.001 else self.score.resize(
                (int(self.score.width * s), int(self.score.height * s)), Image.BILINEAR)
            paste(f, sc, (W - sc.width) // 2, 1180 - sc.height // 2, min(1.0, k * 2))
            flash = 0.5 - (t - self.PUNCH) * 3           # quick white flash on impact
            if flash > 0:
                f.alpha_composite(Image.new("RGBA", (W, H), (255, 255, 255, int(255 * flash))))


class Intro:
    dur = 2.4

    def __init__(self, data):
        self.mark = wordmark(200)
        # page name under the big wordmark (same as the YouTube channel)
        self.km = layer(W, 140)
        ImageDraw.Draw(self.km).text((W // 2, 20), data.get("PAGE_NAME", "Jaya XI"),
                                     font=font(LATIN_BOLD, 84), fill=GOLD, anchor="mt")
        self.label = layer(W, 60)
        ImageDraw.Draw(self.label).text((W // 2, 0), "CAMBODIAN FOOTBALL", font=font(LATIN_BOLD, 40),
                                        fill=MUTED, anchor="mt")
        self.title = layer(W, 300)
        d = ImageDraw.Draw(self.title)
        draw_center(d, data["TITLE"].upper(), fit(LATIN_BLACK, data["TITLE"].upper(), 92, 820), W // 2, 0, WHITE)
        draw_center(d, data["SUBTITLE"].upper(), fit(LATIN_BLACK, data["SUBTITLE"].upper(), 78, 820), W // 2, 120, GOLD)
        if KHMER and data["SUBTITLE_KM"]:
            draw_center(d, data["SUBTITLE_KM"], fit(KHMER, data["SUBTITLE_KM"], 64, 820), W // 2, 215, WHITE)

    def draw(self, f, t):
        p1, p2, p3 = prog(t, 0.0, 0.6), prog(t, 0.35, 0.6), prog(t, 0.8, 0.6)
        paste(f, self.label, 0, 520 + 30 * (1 - p1), p1)
        paste(f, self.mark, (W - self.mark.width) // 2, 590 + 80 * (1 - p1), p1)
        if self.km:
            paste(f, self.km, 0, 820 + 40 * (1 - p2), p2)
        bar_w = int(420 * p2)
        ImageDraw.Draw(f).rectangle([W // 2 - bar_w // 2, 990, W // 2 + bar_w // 2, 1002], fill=RED)
        paste(f, self.title, 0, 1060 + 60 * (1 - p3), p3)


class Results:
    def __init__(self, data):
        self.results = data["results"][:7]
        n = max(1, len(self.results))
        self.card_h = 230 if n <= 5 else 200
        gap = 36 if n <= 5 else 24
        total = n * self.card_h + (n - 1) * gap
        self.top = max(390, 390 + (1350 - total) // 2)
        self.step = self.card_h + gap
        self.dur = 0.45 + 0.3 * n + 4.2
        self.header = header(data["SUBTITLE"], data.get("SUBTITLE_KM", ""), data["TITLE"])
        self.cards = [self.card(*r) for r in self.results]

    def card(self, home, score, away):
        img = layer(980, self.card_h)
        d = ImageDraw.Draw(img)
        d.rounded_rectangle([0, 0, 979, self.card_h - 1], radius=34, fill=CARD + (235,))
        hn, hc, hcol = club_info(home)
        an, ac, acol = club_info(away)
        d.rounded_rectangle([0, 0, 16, self.card_h - 1], radius=8, fill=hcol)
        d.rounded_rectangle([963, 0, 979, self.card_h - 1], radius=8, fill=acol)
        try:
            hg, ag = [int(x) for x in score.replace("–", "-").split("-")]
        except ValueError:
            hg = ag = None
        r = 60 if self.card_h >= 230 else 50
        cy = r + 22
        for cx, code, col in [(200, hc, hcol), (780, ac, acol)]:
            b = badge(code, col, r)
            img.alpha_composite(b, (cx - b.width // 2, cy - b.height // 2))
        for cx, name, mine, theirs in [(200, hn, hg, ag), (780, an, ag, hg)]:
            won_or_draw = mine is None or mine >= theirs
            f = fit(LATIN_BOLD, name, 40, 330)
            d.text((cx, cy + r + 20), name, font=f, fill=WHITE if won_or_draw else MUTED, anchor="mt")
        d.rounded_rectangle([380, cy - 56, 600, cy + 56], radius=28, fill=WHITE)
        d.text((490, cy + 2), score.replace("-", " - "), font=font(LATIN_BLACK, 70), fill=INK, anchor="mm")
        return img

    def draw(self, f, t):
        draw_header(f, self.header, t)
        body = layer(W, H)
        for i, c in enumerate(self.cards):
            p = prog(t, 0.45 + 0.3 * i, 0.55)
            paste(body, c, 50 + 700 * (1 - p), self.top + i * self.step, p)
        paste_safe(f, body)


class Table:
    def __init__(self, data):
        self.rows = data["table"][:12]
        self.dur = 0.5 + 0.08 * len(self.rows) + 4.5 if self.rows else 0
        self.header = header("League Table", "តារាងពិន្ទុ", data["TITLE"])
        n = max(1, len(self.rows))
        self.row_h = min(112, 1300 // n)
        self.top = 400
        self.colhead = layer(980, 50)
        d = ImageDraw.Draw(self.colhead)
        fh = font(LATIN_BOLD, 30)
        d.text((40, 0), "#", font=fh, fill=MUTED)
        d.text((200, 0), "TEAM", font=fh, fill=MUTED)
        d.text((790, 0), "P", font=fh, fill=MUTED, anchor="ma")
        d.text((910, 0), "PTS", font=fh, fill=MUTED, anchor="ma")
        self.imgs = [self.row(i, *r) for i, r in enumerate(self.rows)]

    def row(self, i, name, played, pts):
        h = self.row_h - 12
        img = layer(980, h)
        d = ImageDraw.Draw(img)
        leader = i == 0
        d.rounded_rectangle([0, 0, 979, h - 1], radius=24,
                            fill=(GOLD + (255,)) if leader else (CARD + (225,)))
        txt = INK if leader else WHITE
        disp, code, col = club_info(name)
        mid = h // 2
        d.text((55, mid), str(i + 1), font=font(LATIN_BLACK, int(h * 0.48)), fill=txt, anchor="mm")
        b = badge(code, col, int(h * 0.40))
        img.alpha_composite(b, (110, mid - b.height // 2))
        d.text((210, mid), disp, font=fit(LATIN_BOLD, disp, int(h * 0.42), 510), fill=txt, anchor="lm")
        d.text((790, mid), played, font=font(LATIN_BOLD, int(h * 0.42)), fill=txt, anchor="mm")
        d.text((910, mid), pts, font=font(LATIN_BLACK, int(h * 0.5)), fill=txt, anchor="mm")
        return img

    def draw(self, f, t):
        draw_header(f, self.header, t)
        body = layer(W, H)
        paste(body, self.colhead, 50, self.top - 55, prog(t, 0.3, 0.4))
        for i, r in enumerate(self.imgs):
            p = prog(t, 0.4 + 0.08 * i, 0.45)
            paste(body, r, 50, self.top + i * self.row_h + 40 * (1 - p), p)
        paste_safe(f, body, y_from=self.top - 60, y_to=self.top - 40)


class Outro:
    dur = 3.2

    def __init__(self, data):
        self.mark = wordmark(170)
        self.txt = layer(W, 700)
        d = ImageDraw.Draw(self.txt)
        draw_center(d, "FOLLOW FOR WEEKLY CPL UPDATES", font(LATIN_BOLD, 44), W // 2, 0, MUTED)
        y = 90
        if KHMER:
            km = "តាមដានព័ត៌មានបាល់ទាត់ខ្មែរ"
            draw_center(d, km, fit(KHMER, km, 60, 960), W // 2, y, WHITE)
            y += 120
        for label, value, col in [("TELEGRAM", data["TELEGRAM"], BLUE), ("YOUTUBE", data["YOUTUBE"], RED)]:
            d.rounded_rectangle([180, y, 900, y + 130], radius=40, fill=col)
            d.text((W // 2, y + 22), label, font=font(LATIN_BOLD, 28), fill=WHITE, anchor="mt")
            d.text((W // 2, y + 62), value, font=fit(LATIN_BLACK, value, 52, 660), fill=WHITE, anchor="mt")
            y += 165

    def draw(self, f, t):
        p1, p2 = prog(t, 0.0, 0.6), prog(t, 0.3, 0.6)
        paste(f, self.mark, (W - self.mark.width) // 2, 560 + 60 * (1 - p1), p1)
        paste(f, self.txt, 0, 830 + 60 * (1 - p2), p2)


def header(title, title_km, small):
    img = layer(W, 300)
    d = ImageDraw.Draw(img)
    mark = wordmark(54)
    img.alpha_composite(mark, ((W - mark.width) // 2, 0))
    draw_center(d, title.upper(), fit(LATIN_BLACK, title.upper(), 84, 980), W // 2, 95, WHITE)
    if KHMER and title_km:
        draw_center(d, title_km, fit(KHMER, title_km, 54, 980), W // 2, 200, GOLD)
    else:
        draw_center(d, small.upper(), font(LATIN_BOLD, 40), W // 2, 205, GOLD)
    return img


def draw_header(f, img, t):
    p = prog(t, 0.0, 0.5)
    paste(f, img, 0, 70 - 40 * (1 - p), p)


# ---------- render ----------
def render(data, out_path, preview=False):
    bg = make_background()
    scenes = [s for s in (Hook(data), Intro(data), Results(data), Table(data), Outro(data)) if s.dur > 0]
    total = sum(s.dur for s in scenes)
    frames = int(total * FPS)
    out_dir = os.path.dirname(out_path)
    os.makedirs(out_dir, exist_ok=True)

    # ---- sound: music + effects timed to the scenes, then loudness-matched for YouTube
    starts, t0 = [], 0.0
    for s in scenes:
        starts.append(t0)
        t0 += s.dur
    whooshes = starts[1:]
    hits = [st + Hook.PUNCH for st, s in zip(starts, scenes) if isinstance(s, Hook)]
    pops = [st + 0.45 + 0.3 * k for st, s in zip(starts, scenes) if isinstance(s, Results)
            for k in range(len(s.cards))]
    music = next(iter(sorted(glob.glob(os.path.join(HERE, "music.*")))), None)
    music_label = music or "made by sound.py"
    try:
        sfx = sound.sfx_wav(os.path.join(out_dir, "_sfx.wav"), total, whooshes, hits, pops)
        if not music:
            music = sound.music_wav(os.path.join(out_dir, "_music.wav"), total)
            audio_in = ["-i", music, "-i", sfx]
        else:   # your own music file: loop it
            audio_in = ["-stream_loop", "-1", "-i", music, "-i", sfx]
        fade_st = max(0.0, total - 1.5)
        audio_fx = ["-filter_complex",
                    f"[1:a]aformat=sample_rates=44100:channel_layouts=stereo,volume=0.55,"
                    f"afade=t=in:d=0.4,afade=t=out:st={fade_st:.2f}:d=1.5[m];"
                    f"[2:a]aformat=sample_rates=44100:channel_layouts=stereo[s];"
                    f"[m][s]amix=inputs=2:duration=first:normalize=0,"
                    f"loudnorm=I=-14:TP=-1.5:LRA=11,aresample=44100[a]",
                    "-map", "0:v", "-map", "[a]"]
    except Exception as e:      # never lose the video because of the sound
        print(f"  [sound] failed ({e}); making a silent video")
        music_label = "none (silent)"
        audio_in = ["-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo"]
        audio_fx = ["-map", "0:v", "-map", "1:a"]
    cmd = (["ffmpeg", "-y", "-loglevel", "error",
            "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-"]
           + audio_in + audio_fx +
           ["-t", f"{total:.2f}", "-c:v", "libx264", "-preset", "veryfast",
            "-crf", "20", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k",
            "-movflags", "+faststart", out_path])
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    thumb_at = int((1.2 if isinstance(scenes[0], Hook) else 2.6) * FPS)

    preview_at = set()
    if preview:
        t0 = 0
        for s in scenes:
            preview_at.add(int((t0 + s.dur - 0.3) * FPS))
            t0 += s.dur

    t0, fi = 0.0, 0
    for s in scenes:
        n = int(round(s.dur * FPS))
        for k in range(n):
            t = k / FPS
            frame = bg.copy()
            s.draw(frame, t)
            # quick fade between scenes
            fade = min(1.0, t / 0.25, (s.dur - t) / 0.25) if s is not scenes[0] else min(1.0, (s.dur - t) / 0.25)
            if fade < 1:
                frame = Image.blend(bg, frame, max(0.0, fade))
            rgb = frame.convert("RGB")
            if fi in preview_at:
                rgb.save(os.path.join(os.path.dirname(out_path), f"preview_{fi:04d}.png"))
            if fi == thumb_at:
                rgb.save(os.path.join(os.path.dirname(out_path), "thumbnail.png"))
            proc.stdin.write(rgb.tobytes())
            fi += 1
        t0 += s.dur
    proc.stdin.close()
    if proc.wait() != 0:
        sys.exit("ffmpeg failed")
    report_logos()
    logos = sorted(c for _, c, _, _ in CLUBS if find_logo(c) is not None)
    print(f"Made {out_path}  ({total:.1f}s, {fi} frames)")
    from PIL import features
    print(f"  Khmer shaping (raqm): {features.check('raqm')}")
    print(f"  Khmer font: {KHMER or 'none'} | music: {music_label} | logos: {', '.join(logos) or 'none'}")
    for tmp in ("_sfx.wav", "_music.wav"):
        try:
            os.remove(os.path.join(out_dir, tmp))
        except OSError:
            pass


if __name__ == "__main__":
    week = read_week(os.path.join(HERE, "week.txt"))
    if not week["results"]:
        sys.exit("No results found in shorts/week.txt")
    render(week, os.path.join(OUT_DIR, "jayaxi_short.mp4"), preview="--preview" in sys.argv)
