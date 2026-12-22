"""
Jaya XI graphic cards, 1080 x 1440 PNG.

HTML/CSS rendered in headless Chrome (playwright), so Khmer text is shaped
correctly with Kantumruy Pro.

    from card import render, headline_card, quote_card, result_card
    render(result_card(...), "out.png")

Templates
  T1 headline_card(photo, headline, highlight=None)
  T2 quote_card(photo, quote, speaker, highlight=None, inset=None, crest=None, crossed=False)
  T3 result_card(home, away, score, scorers, league_logo, photo=None, inset=None, date_line="")
"""

import base64
import html
import mimetypes
import os

HERE = os.path.dirname(os.path.abspath(__file__))
FONTS = os.path.join(HERE, "fonts")
CRESTS = os.path.join(HERE, "crests", "cpl")
W, H = 1080, 1440
YELLOW = "#FFE500"

# club key -> (crest file, main colour)
CLUBS = {
    "visakha": ("visakha.png", "#1E4E8C"),
    "rcaf": ("rcaf.png", "#D7141A"),
    "phnom_penh_crown": ("phnom_penh_crown.png", "#D7141A"),
    "boeung_ket": ("boeung_ket.png", "#1F3FA8"),
    "pkr_svay_rieng": ("pkr_svay_rieng.png", "#2340A0"),
    "nagaworld": ("nagaworld.png", "#5B1FD1"),
    "isi": ("isi.png", "#1F55D6"),
    "moi_kompong_dewa": ("moi_kompong_dewa.png", "#F2B300"),
    "life": ("life.png", "#6B6B6B"),
    "kirivong": ("kirivong.png", "#1E8A3C"),
    "angkor_tiger": ("angkor_tiger.png", "#F08A00"),
}
NAME_KEYS = [("visakha", "visakha"), ("armed forces", "rcaf"), ("rcaf", "rcaf"),
             ("crown", "phnom_penh_crown"), ("boeung ket", "boeung_ket"),
             ("svay rieng", "pkr_svay_rieng"), ("naga", "nagaworld"), ("dangkor", "isi"),
             ("isi", "isi"), ("dewa", "moi_kompong_dewa"), ("life", "life"),
             ("sihanouk", "life"), ("kirivong", "kirivong"), ("angkor tiger", "angkor_tiger")]


def club_key(name):
    low = name.lower()
    return next((k for key, k in NAME_KEYS if key in low), None)


def data_uri(path):
    mime = mimetypes.guess_type(path)[0] or "application/octet-stream"
    with open(path, "rb") as f:
        return f"data:{mime};base64," + base64.b64encode(f.read()).decode()


def crest_uri(name_or_file):
    if os.path.exists(name_or_file):
        return data_uri(name_or_file)
    k = club_key(name_or_file)
    return data_uri(os.path.join(CRESTS, CLUBS[k][0])) if k else ""


BALL = ("<svg viewBox='0 0 24 24' width='24' height='24' style='vertical-align:-4px'>"
        "<circle cx='12' cy='12' r='10.5' fill='#fff' stroke='#111' stroke-width='1.2'/>"
        "<polygon points='12,7.2 15.6,9.8 14.2,14 9.8,14 8.4,9.8' fill='#111'/>"
        "<path d='M12 7.2V2.3M15.6 9.8l4.7-1.6M14.2 14l2.9 4.1M9.8 14l-2.9 4.1M8.4 9.8L3.7 8.2' stroke='#111' stroke-width='1.2'/></svg>")
PEOPLE = ("<svg viewBox='0 0 24 24' width='30' height='30' style='vertical-align:-6px;margin-right:6px'>"
          "<circle cx='9' cy='8' r='3.6' fill='#fff'/><path d='M2 20c0-4 3.2-6.6 7-6.6s7 2.6 7 6.6z' fill='#fff'/>"
          "<circle cx='17' cy='9' r='3' fill='#fff' opacity='.7'/><path d='M14.5 13.8c3.8-.6 7.5 1.6 7.5 6.2h-4.5' fill='#fff' opacity='.7'/></svg>")


def esc(t):
    return html.escape(t)


def with_highlight(text, word):
    """Escape the text and colour one word/phrase yellow."""
    t = esc(text)
    if word and esc(word) in t:
        t = t.replace(esc(word), f'<span class="hl">{esc(word)}</span>', 1)
    if "\n" in t:   # lines given by hand: keep each on one line, shrink to fit
        return "".join(f"<div class='ln1'>{x}</div>" for x in t.split("\n"))
    return t


BASE_CSS = f"""
@font-face {{ font-family: Kantumruy; src: url('{data_uri(os.path.join(FONTS, "KantumruyPro.ttf"))}'); font-weight: 100 700; }}
@font-face {{ font-family: Anton; src: url('{data_uri(os.path.join(FONTS, "Anton.ttf"))}'); }}
* {{ margin: 0; padding: 0; box-sizing: border-box; }}
html, body {{ width: {W}px; height: {H}px; background: #0B0B0B; overflow: hidden; }}
.card {{ position: relative; width: {W}px; height: {H}px; overflow: hidden;
        font-family: Anton, Kantumruy, sans-serif; color: #fff; }}
.photo {{ position: absolute; inset: 0; background-size: cover; background-position: center top; }}
.shade {{ position: absolute; inset: 0;
         background: linear-gradient(to bottom, rgba(0,0,0,0) 45%, rgba(0,0,0,.78) 70%, rgba(0,0,0,.95) 100%),
                     radial-gradient(ellipse at center, rgba(0,0,0,0) 55%, rgba(0,0,0,.55) 100%); }}
.grain {{ position: absolute; inset: 0; opacity: .07; mix-blend-mode: overlay;
         background-image: url("data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' width='200' height='200'><filter id='n'><feTurbulence type='fractalNoise' baseFrequency='.9' numOctaves='2'/></filter><rect width='100%' height='100%' filter='url(%23n)'/></svg>"); }}
.brand {{ position: absolute; top: 44px; left: 56px; font-family: Anton; font-size: 34px;
         letter-spacing: 2px; line-height: 1; text-shadow: 0 2px 8px rgba(0,0,0,.6); }}
.brand small {{ display: block; font-family: Kantumruy; font-weight: 700; font-size: 22px; letter-spacing: 0; margin-top: 4px; }}
.foot {{ position: absolute; bottom: 26px; width: 100%; text-align: center; font-family: Kantumruy;
        font-weight: 500; font-size: 20px; color: rgba(255,255,255,.55); letter-spacing: 1px; }}
.head {{ position: absolute; left: 60px; right: 60px; text-align: center; text-transform: uppercase;
        font-size: 92px; line-height: 1.02; text-shadow: 0 4px 18px rgba(0,0,0,.7); }}
.head.km {{ font-family: Kantumruy, Anton; font-weight: 700; font-size: 74px; line-height: 1.35; text-transform: none; }}
.hl {{ color: {YELLOW}; }}
.divider {{ position: absolute; left: 270px; right: 270px; height: 3px; background: rgba(255,255,255,.9); }}
.divider i {{ position: absolute; left: 50%; top: -9px; transform: translateX(-50%); width: 92px; height: 20px;
             background: repeating-linear-gradient(115deg, #fff 0 14px, transparent 14px 23px); }}
.speaker {{ position: absolute; left: 0; right: 0; text-align: center; font-family: Kantumruy; font-weight: 700;
           font-size: 34px; letter-spacing: 7px; text-transform: uppercase; }}
.inset {{ position: absolute; border-radius: 50%; border: 8px solid #fff; background-size: cover;
         background-position: center 25%; box-shadow: 0 10px 40px rgba(0,0,0,.6); }}
.badge {{ position: absolute; background-size: contain; background-repeat: no-repeat; background-position: center;
         filter: drop-shadow(0 6px 18px rgba(0,0,0,.6)); }}
.qblock {{ position: absolute; left: 60px; right: 60px; bottom: 74px; display: flex; flex-direction: column;
          align-items: center; gap: 26px; }}
.qdiv {{ position: relative; width: 540px; height: 3px; background: rgba(255,255,255,.9); }}
.qdiv i {{ position: absolute; left: 50%; top: -9px; transform: translateX(-50%); width: 92px; height: 20px;
          background: repeating-linear-gradient(115deg, #fff 0 14px, transparent 14px 23px); }}
.qtext {{ text-align: center; text-transform: uppercase; line-height: 1.02; text-shadow: 0 4px 18px rgba(0,0,0,.7); }}
.qtext.km {{ font-family: Kantumruy, Anton; font-weight: 700; line-height: 1.38; text-transform: none; }}
.qspk {{ font-family: Kantumruy; font-weight: 700; font-size: 32px; letter-spacing: 7px; text-transform: uppercase; }}
.ln1 {{ white-space: nowrap; }}
.cross::before, .cross::after {{ content: ""; position: absolute; left: -6%; top: 46%; width: 112%; height: 13%;
         background: #E10600; border-radius: 6px; box-shadow: 0 0 0 4px rgba(0,0,0,.15); }}
.cross::before {{ transform: rotate(45deg); }} .cross::after {{ transform: rotate(-45deg); }}
"""


def is_khmer(text):
    return any("\u1780" <= ch <= "\u17ff" for ch in text)


def page(body, extra_css=""):
    return f"<!DOCTYPE html><html><head><meta charset='utf-8'><style>{BASE_CSS}{extra_css}</style></head>" \
           f"<body><div class='card'>{body}</div>{FIT_JS}</body></html>"


# shrink any hand-broken line that is wider than its box
FIT_JS = """<script>
document.fonts.ready.then(() => {
  for (const box of document.querySelectorAll('.head, .qtext')) {
    let size = parseFloat(getComputedStyle(box).fontSize);
    while (size > 40 && [...box.querySelectorAll('.ln1')].some(l => l.scrollWidth > box.clientWidth)) {
      size -= 2; box.style.fontSize = size + 'px';
    }
  }
  document.body.dataset.ready = '1';
});
</script>"""


BRAND = "<div class='brand'>JAYA XI<small>ជ័យ XI</small></div><div class='foot'>t.me/jayaxikh</div>"


def headline_card(photo, headline, highlight=None, sub=None, crest=None, focus="center 20%"):
    km = " km" if is_khmer(headline) else ""
    sub_html = f"<div class='qspk' style='font-size:28px;letter-spacing:5px'>{esc(sub)}</div>" if sub else ""
    crest_html = (f"<div class='badge' style=\"position:relative;width:110px;height:110px;background-image:url('{crest_uri(crest)}')\"></div>"
                  if crest else "")
    body = (f"<div class='photo' style=\"background-image:url('{data_uri(photo)}')\"></div>"
            "<div class='shade'></div><div class='grain'></div>" + BRAND +
            f"<div class='qblock' style='bottom:80px'>{crest_html}"
            f"<div class='qtext{km}' style='font-size:{78 if km else 96}px'>{with_highlight(headline, highlight)}</div>"
            f"{sub_html}</div>")
    return page(body.replace("background-position: center top", ""), f".photo{{background-position:{focus} !important}}")


def quote_card(photo, quote, speaker, highlight=None, inset=None, crest=None, crossed=False):
    km = " km" if is_khmer(quote) else ""
    extra = ""
    if inset:
        extra += f"<div class='inset' style=\"right:56px;top:110px;width:460px;height:460px;background-image:url('{data_uri(inset)}')\"></div>"
    if crest:
        cls = "badge cross" if crossed else "badge"
        extra += f"<div class='{cls}' style=\"right:70px;top:150px;width:400px;height:400px;background-image:url('{crest_uri(crest)}')\"></div>"
    body = (f"<div class='photo' style=\"background-image:url('{data_uri(photo)}')\"></div>"
            "<div class='shade'></div><div class='grain'></div>" + BRAND + extra +
            "<div class='qblock'><div class='qdiv'><i></i></div>"
            f"<div class='qtext{km}' style='font-size:{66 if km else 84}px'>{with_highlight(quote, highlight)}</div>"
            f"<div class='qspk'>{esc(speaker)}</div></div>")
    return page(body)


def result_card(home, away, score, scorers, league_logo, photo=None, inset=None,
                date_line="", home_label=None, away_label=None):
    """scorers: list of (side 'Home'/'Away', text, kind) with kind 'goal' or 'red'."""
    hk, ak = club_key(home), club_key(away)
    hc = CLUBS.get(hk, ("", "#333"))[1]
    ac = CLUBS.get(ak, ("", "#333"))[1]
    if photo:
        bg = (f"<div class='photo' style=\"background-image:url('{data_uri(photo)}')\"></div>"
              "<div class='shade'></div>")
    else:   # no photo: club colours glowing from each side, crests as faint watermarks
        bg = (f"<div class='photo' style='background:radial-gradient(circle at 0% 35%, {hc}cc 0, transparent 55%),"
              f"radial-gradient(circle at 100% 35%, {ac}cc 0, transparent 55%), linear-gradient(#141418, #050506)'></div>"
              f"<div class='badge' style=\"left:-140px;top:120px;width:640px;height:640px;opacity:.13;background-image:url('{crest_uri(home)}')\"></div>"
              f"<div class='badge' style=\"right:-140px;top:120px;width:640px;height:640px;opacity:.13;background-image:url('{crest_uri(away)}')\"></div>"
              "<div class='shade' style='background:linear-gradient(to bottom, rgba(0,0,0,0) 30%, rgba(0,0,0,.85) 100%)'></div>")
    ins = (f"<div class='inset' style=\"left:56px;top:150px;width:400px;height:400px;background-image:url('{data_uri(inset)}')\"></div>"
           if inset else "")
    hs, as_ = score.replace("–", "-").split("-")
    lines = []
    for side, text, kind in scorers:
        icon = {"red": "<b class='rc'></b>", "second_yellow": "<b class='rc yr'></b>"}.get(kind, BALL)
        lines.append(f"<div class='sc {side.lower()}'><span class='ic'>{icon}</span><span class='tx'>{esc(text)}</span></div>")
    home_lines = "".join(l for l in lines if "class='sc home'" in l)
    away_lines = "".join(l for l in lines if "class='sc away'" in l)
    css = f"""
    .band {{ position:absolute; left:0; right:0; top:545px; height:320px; }}
    .band .ln {{ position:absolute; left:150px; right:150px; height:3px; background:linear-gradient(90deg, transparent, {YELLOW}, transparent); }}
    .league {{ position:absolute; left:50%; top:-48px; transform:translateX(-50%); width:96px; height:96px;
              background:#0B0B0B; border-radius:50%; padding:14px; }}
    .league div {{ width:100%; height:100%; background:url('{data_uri(league_logo)}') center/contain no-repeat; }}
    .row {{ position:absolute; top:60px; left:0; right:0; display:flex; align-items:center; justify-content:center; gap:46px; }}
    .crest {{ width:210px; height:210px; background-size:contain; background-repeat:no-repeat; background-position:center;
             filter:drop-shadow(0 8px 20px rgba(0,0,0,.6)); }}
    .score {{ font-family:Anton; font-size:190px; line-height:1; letter-spacing:4px; min-width:330px; text-align:center; }}
    .names {{ position:absolute; top:285px; left:0; right:0; display:flex; justify-content:center; gap:330px;
             font-family:Kantumruy; font-weight:700; font-size:28px; }}
    .names div {{ width:300px; text-align:center; }}
    .scorers {{ position:absolute; top:905px; left:70px; right:70px; display:flex; justify-content:space-between; }}
    .col {{ width:47%; }} .col.away {{ text-align:right; }}
    .sc {{ font-family:Kantumruy; font-weight:600; font-size:26px; line-height:1.5; text-transform:uppercase; }}
    .sc {{ display:flex; gap:12px; align-items:baseline; margin-bottom:6px; }}
    .sc.away {{ flex-direction:row-reverse; }}
    .sc .ic {{ flex:0 0 30px; font-size:22px; text-align:center; }}
    .sc .tx {{ flex:1; }}
    .rc {{ display:inline-block; width:17px; height:23px; background:#E10600; border-radius:3px; vertical-align:-3px; }}
    .rc.yr {{ background:linear-gradient(135deg, #FFD400 50%, #E10600 50%); }}
    .date {{ position:absolute; bottom:90px; left:0; right:0; text-align:center; font-family:Kantumruy; font-weight:600;
            font-size:28px; line-height:1.6; color:rgba(255,255,255,.88); }}
    """
    body = (bg + "<div class='grain'></div>" + BRAND + ins +
            "<div class='band'><div class='ln' style='top:0'></div>"
            "<div class='league'><div></div></div>"
            f"<div class='row'><div class='crest' style=\"background-image:url('{crest_uri(home)}')\"></div>"
            f"<div class='score'>{esc(hs)} – {esc(as_)}</div>"
            f"<div class='crest' style=\"background-image:url('{crest_uri(away)}')\"></div></div>"
            + (f"<div class='names'><div>{esc(home_label)}</div><div>{esc(away_label)}</div></div>" if home_label else "") +
            "<div class='ln' style='bottom:0'></div></div>"
            f"<div class='scorers'><div class='col home'>{home_lines}</div><div class='col away'>{away_lines}</div></div>"
            f"<div class='date'>{'<br>'.join(esc(x).replace('[PEOPLE]', PEOPLE) for x in date_line.split(chr(10)))}</div>")
    return page(body, css)


def _playwright():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:                       # GitHub runner: install on first use only
        import subprocess, sys
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", "playwright"], check=True)
        from playwright.sync_api import sync_playwright
    return sync_playwright


def _launch(p):
    try:
        return p.chromium.launch()
    except Exception:
        try:
            return p.chromium.launch(channel="chrome")   # Google Chrome already on the runner
        except Exception:
            import subprocess, sys
            subprocess.run([sys.executable, "-m", "playwright", "install", "chromium"], check=True)
            return p.chromium.launch()


def render(html_doc, out_png):
    with _playwright()() as p:
        b = _launch(p)
        pg = b.new_page(viewport={"width": W, "height": H})
        pg.set_content(html_doc, wait_until="load")
        pg.wait_for_selector("body[data-ready='1']", state="attached", timeout=15000)
        pg.wait_for_timeout(100)
        pg.screenshot(path=out_png, clip={"x": 0, "y": 0, "width": W, "height": H})
        b.close()
    return out_png


# ---------- CPL preset (Cambodian Premier League only, for now) ----------
DAYS_KM = ["ច័ន្ទ", "អង្គារ", "ពុធ", "ព្រហស្បតិ៍", "សុក្រ", "សៅរ៍", "អាទិត្យ"]


def cpl_result_card(r, photo=None, inset=None):
    """r = results.parse_result(page). Club crests only (no club names), the CPL
    logo stands for the league, so the league name is not written."""
    scorers = []
    for side in ("Home", "Away"):
        for player, mins in r["scorers"][side].items():
            scorers.append((side, player + " " + " ".join(f"{m}′{t}" for m, t in mins), "goal"))
    for side, player, minute in r.get("reds", []):
        second = "(កាតលឿងទី 2)" in player
        name = player.replace(" (កាតលឿងទី 2)", "")
        scorers.append((side, f"{name} {minute}′", "second_yellow" if second else "red"))
    lines = []
    if r.get("date"):
        d = r["date"]
        first = f"{DAYS_KM[d.weekday()]} {d:%d/%m}"
        if r.get("week"):
            first += f" · សប្តាហ៍ទី {r['week']}"
        lines.append(first)
    if r.get("attendance"):
        lines.append(f"[PEOPLE]{r['attendance']:,} នាក់")
    return result_card(r["home"], r["away"], r["score"], scorers,
                       os.path.join(CRESTS, "cpl.png"), photo=photo, inset=inset,
                       date_line="\n".join(lines))
