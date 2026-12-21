"""
Jaya XI - full-time result post, right after each match.

Runs every 20 minutes. It reads the match pages on cpl-cambodia.com, and when a
match that kicked off in the last few hours shows "Full-time", it posts the
result in both clubs' topics, following the Jaya XI newsroom standard:

    ⚽ <b>Visakha (វិសាខា) 10–2 Royal Cambodian Armed Forces (កងយោធពលខេមរភូមិន្ទ)</b>
    វិសាខា យកឈ្នះ កងយោធពលខេមរភូមិន្ទ 10–2 (តង់ទី 1: 4–2)
    អាទិត្យ 20/12 · សប្តាហ៍ទី 12 · Visakha Stadium

    ⚽ Visakha: Gai Pa Ousman 2′ 25′ 32′ 56′ · ...
    ⚽ Royal Cambodian Armed Forces: Moussa Paul Bakayoko 19′ (P) · Sreng Sokea 45′
    👥 10,123 នាក់ · MVP: Gai Pa Ousman

    📰 CPL Official: https://www.cpl-cambodia.com/match/977
    #JayaXI #CPL

Each match is posted once (results_state.json). Only matches that kicked off in
the last RECENT hours are posted, so the first run never floods old results.

    python results.py               normal run
    python results.py --dry-run     print instead of sending
    python results.py --test FILE   print the post for a saved match page
"""

import html
import os
import re
import sys
import time
from datetime import datetime, timedelta

import bot      # same folder: load_json, save_json, send_telegram
import live     # same folder: get, text_of, khmer_names, to_khmer, topics_for, DAYS_KM, SITE, KH
import weekly   # same folder: parse_finished, scan_ids, km_line
import records  # same folder: parse_attendance

HERE = os.path.dirname(os.path.abspath(__file__))
STATE_PATH = os.path.join(HERE, "results_state.json")
RECENT = timedelta(hours=8)          # only post matches that kicked off this recently
GOALS = {"Goal": "", "Penalty goal": " (P)", "Own goal": " (OG)"}
REDS = {"Red card": "", "Second yellow card": " (កាតលឿងទី 2)"}

# English club names exactly as in the Jaya XI name dictionary (the site spells some
# differently, e.g. "ISI Dangkor Sengchey", "Naga World"). Matched on lower-case words.
CANON = [("svay rieng", "PKR Svay Rieng"), ("phnom penh crown", "Phnom Penh Crown"),
         ("boeung ket", "Boeung Ket"), ("visakha", "Visakha"), ("naga", "Nagaworld"),
         ("dangkor", "ISI Dangkor Senchey"), ("kompong dewa", "MOI Kompong Dewa"),
         ("kampong dewa", "MOI Kompong Dewa"), ("sihanoukville", "LIFE FC Sihanoukville"),
         ("kirivong", "Kirivong Sok Sen Chey"), ("armed forces", "RCAF"),
         ("angkor tiger", "Angkor Tiger")]


def canon(name):
    low = name.lower()
    return next((c for key, c in CANON if key in low), name)


# ---------- reading a match page ----------
def clean_html(page_html):
    """Drop scripts/styles and every tag attribute, collapse spaces: the page then
    reads the same whatever classes the site puts on its tags."""
    t = re.sub(r"<(script|style|svg|noscript)\b.*?</\1>", " ", page_html, flags=re.S | re.I)
    t = re.sub(r"<(/?[a-zA-Z0-9]+)[^>]*>", r"<\1>", t)
    return re.sub(r"\s+", " ", t)


def nice_name(name):
    """'GAI PA OUSMAN' -> 'Gai Pa Ousman'; names already in mixed case stay as they are."""
    name = html.unescape(name).strip()
    return name.title() if name.isupper() else name


def parse_events(page_html):
    """[(side, label, player, minute)] in page order. side is 'Home' or 'Away'.
    On the page each row is: home events | minute | away events, so a home event
    takes the NEXT minute, an away event the minute just before it."""
    c = clean_html(page_html)
    token = re.compile(r"<div> ?(\d{1,3}(?:\+\d{1,2})?)\u2032 ?</div>"
                       r"|<span> ?(Home|Away) \u00b7 [^<]*</span> ?<span> ?([^<]+?) ?</span> ?<strong> ?([^<]+?) ?</strong>")
    out, waiting, last = [], [], ""
    for m in token.finditer(c):
        if m.group(1):
            last = m.group(1)
            for ev in waiting:
                ev[3] = last
            out += waiting
            waiting = []
        elif m.group(2) == "Home":
            waiting.append([m.group(2), m.group(3), m.group(4), ""])
        else:
            out.append([m.group(2), m.group(3), m.group(4), last])
    return [tuple(e) for e in out + waiting]


def minute_key(minute):
    base, _, extra = minute.partition("+")
    try:
        return int(base) * 100 + int(extra or 0)
    except ValueError:
        return 0


def parse_result(page_html):
    """Everything the post needs, or None if the match isn't finished."""
    fin = weekly.parse_finished(page_html)
    if not fin:
        return None
    t = live.text_of(page_html)
    ht = re.search(r"\bHT (\d{1,2}) ?[–\-:] ?(\d{1,2})", t)
    ko = re.search(r"Kick[\s-]*off\s*(\d{1,2})[:.](\d{2})", t, flags=re.I)
    venue = re.search(r"\bVenue\s+(.+?)\s+Attendance\b", t)
    mvp = re.search(r"\bMVP\s+(.+?)\s+\([A-Z]{1,3}\)", t)
    kickoff = None
    if fin["date"] and ko:
        kickoff = fin["date"].replace(hour=int(ko.group(1)), minute=int(ko.group(2)))
    scorers = {"Home": {}, "Away": {}}
    reds = []
    for side, label, player, minute in parse_events(page_html):
        if label in GOALS:
            scorers[side].setdefault(nice_name(player), []).append((minute, GOALS[label]))
        elif label in REDS:
            reds.append((side, nice_name(player) + REDS[label], minute))
    reds.sort(key=lambda x: minute_key(x[2]))
    for side in scorers:          # each player's goals in time order, players by first goal
        for p in scorers[side]:
            scorers[side][p].sort(key=lambda x: minute_key(x[0]))
        scorers[side] = dict(sorted(scorers[side].items(), key=lambda kv: minute_key(kv[1][0][0])))
    return {**fin, "kickoff": kickoff,
            "ht": f"{ht.group(1)}–{ht.group(2)}" if ht else "",
            "venue": venue.group(1).strip() if venue else "",
            "attendance": records.parse_attendance(page_html),
            "mvp": nice_name(mvp.group(1)) if mvp else "",
            "scorers": scorers, "reds": reds}


# ---------- the post ----------
def scorer_line(team, goals):
    parts = []
    for player, mins in goals.items():
        parts.append(f"{html.escape(player)} " + " ".join(f"{m}′{tag}" for m, tag in mins))
    return f"⚽ {html.escape(team)}: " + " · ".join(parts)


def result_text(r, link, comp_km, table, settings):
    hg, ag = r["score"].split("-")
    score = f"{hg}–{ag}"
    h_en, a_en = canon(r["home"]), canon(r["away"])
    h_km = live.to_khmer(r["home"], table) or h_en
    a_km = live.to_khmer(r["away"], table) or a_en
    home = f"{h_en} ({h_km})" if h_km != h_en else h_en
    away = f"{a_en} ({a_km})" if a_km != a_en else a_en
    lines = [f"⚽ <b>{html.escape(home)} {score} {html.escape(away)}</b>"]
    # lead: who won, by how much, half-time score
    if int(hg) == int(ag):
        lead = f"{h_km} និង {a_km} ស្មើគ្នា {score}"
    elif int(hg) > int(ag):
        lead = f"{h_km} យកឈ្នះ {a_km} {score}"
    else:
        lead = f"{a_km} យកឈ្នះ {h_km} {ag}–{hg} នៅលើទឹកដីគូប្រកួត"
    if r["ht"]:
        lead += f" (តង់ទី 1: {r['ht']})"
    lines.append(html.escape(lead))
    when = []
    if r["date"]:
        d = r["date"]
        when.append(f"{live.DAYS_KM[d.weekday()]} {d:%d/%m}")
    if r["week"]:
        when.append(f"សប្តាហ៍ទី {r['week']}")
    if comp_km:
        when.append(comp_km)
    if r["venue"]:
        when.append(r["venue"])
    if when:
        lines.append(html.escape(" · ".join(when)))
    lines.append("")
    for side, name in (("Home", h_en), ("Away", a_en)):
        if r["scorers"][side]:
            lines.append(scorer_line(name, r["scorers"][side]))
    for side, player, minute in r["reds"]:
        team = h_en if side == "Home" else a_en
        lines.append(f"🟥 {html.escape(player)} ({html.escape(team)}) {minute}′")
    info = []
    if r["attendance"]:
        info.append(f"👥 {r['attendance']:,} នាក់")
    if r["mvp"]:
        info.append(f"MVP: {html.escape(r['mvp'])}")
    if info:
        lines.append(" · ".join(info))
    lines.append("")
    lines.append(f"📰 CPL Official: {html.escape(link)}")
    tags = list(settings.get("hashtags", ["#JayaXI"]))
    if "#CPL" not in tags:
        tags.append("#CPL")
    lines.append(" ".join(tags))
    if settings.get("footer"):
        lines.append(html.escape(settings["footer"]))
    return "\n".join(lines)


# ---------- main ----------
def main():
    dry = "--dry-run" in sys.argv
    cfg = bot.load_json(os.path.join(HERE, "config.json"), {})
    settings = cfg.get("settings", {})
    comps_km = cfg.get("live", {}).get("competitions_km", {})

    if "--test" in sys.argv:                       # print the post for a saved page
        path = sys.argv[sys.argv.index("--test") + 1]
        r = parse_result(open(path, encoding="utf-8").read())
        if not r:
            sys.exit("Not a finished match page.")
        table = live.khmer_names(cfg)
        print(result_text(r, f"{live.SITE}/match/<id>", comps_km.get(r["comp"], ""), table, settings))
        return

    bot.apply_sheet(cfg)
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    chat = os.environ.get("TELEGRAM_CHAT_ID", "")
    if not dry and not (token and chat):
        sys.exit("Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID.")
    state = bot.load_json(STATE_PATH, {"posted": []})
    live_state = bot.load_json(os.path.join(HERE, "live_state.json"), {})
    ids = [i for i in weekly.scan_ids(live_state, spread_before=15, spread_after=12)
           if str(i) not in state["posted"]]
    now = datetime.now(live.KH)
    table, sent = None, 0
    for mid in ids:
        try:
            page = live.get(f"{live.SITE}/match/{mid}")
        except Exception:
            continue
        time.sleep(0.2)
        r = parse_result(page)
        if not r or r["comp"] not in ("premier", "league2"):
            continue
        when = r["kickoff"] or r["date"]
        if not when or not (now - RECENT <= when <= now):
            continue                              # old result: never post it late
        if table is None:
            table = live.khmer_names(cfg)
        link = f"{live.SITE}/match/{mid}"
        text = result_text(r, link, comps_km.get(r["comp"], ""), table, settings)
        threads = live.topics_for([r["home"], r["away"]], cfg.get("topics", {})) or [None]
        for th in threads:
            if dry:
                print(f"--- [match {mid} -> topic {th or 'General'}]\n{text}")
                continue
            try:
                bot.send_telegram(token, chat, text, th)
            except Exception as e:
                print(f"[telegram] topic {th}: {e}")
                if th:                            # wrong topic -> General instead
                    bot.send_telegram(token, chat, text)
            time.sleep(3)
        if not dry:
            state["posted"].append(str(mid))
            state["posted"] = state["posted"][-500:]
            bot.save_json(STATE_PATH, state)
        sent += 1
        print(f"[posted] {r['home']} {r['score']} {r['away']}")
    if not sent:
        print("No newly finished match.")


if __name__ == "__main__":
    main()
