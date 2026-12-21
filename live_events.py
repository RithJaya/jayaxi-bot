"""
Jaya XI - live goal and red-card posts while a match is being played.

GitHub runs this every 30 minutes. When no match is about to start or being
played, it stops at once. When a match is on, the run STAYS ON and reads the CPL
match page every minute until the final whistle, posting each new goal and red
card to both clubs' topics:

    ⚽ <b>គ្រាប់បាល់! Visakha (វិសាខា) 2–1 RCAF (កងយោធពលខេមរភូមិន្ទ)</b>
    25′ Gai Pa Ousman · Visakha
    🔴 កំពុងប្រកួត · សប្តាហ៍ទី 12 · លីគកំពូលកម្ពុជា

    📰 CPL Official: https://www.cpl-cambodia.com/match/977
    #JayaXI #CPL

    🟥 <b>កាតក្រហម! Reth Lyheng (Nagaworld) 90+2′</b>

Each event is posted once (live_events_state.json). An event is known by its team,
type, player and minute give or take 5, so the site fixing a minute (45′ -> 45+2′)
never makes a second post. If a goal we posted disappears from the page (goal
cancelled / site correction), a ✏️ correction is posted.

For checking after the first real match, a snapshot of the match page is kept in
debug/ whenever something new appears (the last 6 are kept).

    python live_events.py               normal run
    python live_events.py --dry-run     print instead of sending
    python live_events.py --once        one pass, no waiting (for testing)
"""

import html
import os
import re
import sys
import time
from datetime import datetime, timedelta

import bot      # same folder: load_json, save_json, send_telegram
import live     # same folder: get, text_of, parse_fixture, khmer_names, to_khmer, topics_for, SITE, KH, MONTHS
import weekly   # same folder: scan_ids
import results  # same folder: parse_events, nice_name, canon, minute_key

HERE = os.path.dirname(os.path.abspath(__file__))
STATE_PATH = os.path.join(HERE, "live_events_state.json")
DEBUG_DIR = os.path.join(HERE, "debug")
START_BEFORE = timedelta(minutes=35)   # start watching this long before kick-off
MATCH_LENGTH = timedelta(minutes=150)  # stop watching this long after kick-off
POLL_SECONDS = 60
MAX_RUN = timedelta(minutes=170)       # GitHub job limit is set to 180 minutes
COMPS = ("premier", "league2", "cup")

GOALS = {"Goal": "", "Penalty goal": " (P)", "Own goal": " (OG)"}
REDS = {"Red card": "", "Second yellow card": " (កាតលឿងទី 2)"}


def now_kh():
    return datetime.now(live.KH)


# ---------- reading a match page ----------
def match_info(page_html):
    """comp, home, away, kickoff, week, finished — also from a page during the match,
    where live.parse_fixture may not work."""
    t = live.text_of(page_html)
    comp = live.page_competition(page_html)
    if not comp:
        return None
    finished = bool(re.search(r"Full[\s-]*time", t, flags=re.I))
    k = re.search(r"(\d{1,2})\s+([A-Za-z]{3})[a-z]*\.?\s+(20\d\d)\D{0,30}?Kick[\s-]*off\s*(\d{1,2})[:.](\d{2})",
                  t, flags=re.I)
    kickoff = None
    if k:
        day, mon, year, hh, mm = k.groups()
        mon = live.MONTHS.get(mon.lower()[:3])
        if mon:
            kickoff = datetime(int(year), mon, int(day), int(hh), int(mm), tzinfo=live.KH)
    # the page starts "Home FC vs Away FC Match centre"
    ta = re.search(r"^\s*(.{3,60}?) vs (.{3,60}?) Match centre", t)
    week = re.search(r"Week\s+(\d{1,2})", t)
    if not (ta and kickoff):
        return None
    return {"comp": comp, "home": live.short_name(ta.group(1)), "away": live.short_name(ta.group(2)),
            "kickoff": kickoff, "week": week.group(1) if week else "", "finished": finished}


def page_events(page_html):
    """Goals and red cards on the page: [(side, label, player, minute)] in time order."""
    evs = [(side, label, results.nice_name(player), minute)
           for side, label, player, minute in results.parse_events(page_html)
           if label in GOALS or label in REDS]
    return sorted(evs, key=lambda e: results.minute_key(e[3]))


def minutes(m):
    return results.minute_key(m) / 100


def match_up(events, posted):
    """Pair the page's events with the ones already posted: same team, type and player,
    minute within 5 (so the site fixing 45' -> 45+2' is the same event).
    Returns (new events, ids of posted events no longer on the page)."""
    used, new = set(), []
    for e in events:
        best = None
        for pid, p in posted.items():
            if pid in used or (p[0], p[1], p[2].upper()) != (e[0], e[1], e[2].upper()):
                continue
            gap = abs(minutes(p[3]) - minutes(e[3]))
            if gap <= 5 and (best is None or gap < best[1]):
                best = (pid, gap)
        if best:
            used.add(best[0])
            posted[best[0]][3] = e[3]            # keep the site's latest minute
        else:
            new.append(e)
    return new, [pid for pid in posted if pid not in used]


def score_of(events):
    """Running score from the goal events (an own goal is listed under the team it counts for)."""
    h = sum(1 for s, l, _, _ in events if l in GOALS and s == "Home")
    a = sum(1 for s, l, _, _ in events if l in GOALS and s == "Away")
    return h, a


# ---------- the posts ----------
def names(m, table):
    h_en, a_en = results.canon(m["home"]), results.canon(m["away"])
    h_km = live.to_khmer(m["home"], table) or h_en
    a_km = live.to_khmer(m["away"], table) or a_en
    home = f"{h_en} ({h_km})" if h_km != h_en else h_en
    away = f"{a_en} ({a_km})" if a_km != a_en else a_en
    return h_en, a_en, home, away


def footer(m, mid, comp_km, settings):
    info = ["🔴 កំពុងប្រកួត"]
    if m.get("week"):
        info.append(f"សប្តាហ៍ទី {m['week']}")
    if comp_km:
        info.append(comp_km)
    tags = list(settings.get("hashtags", ["#JayaXI"]))
    if m["comp"] in ("premier", "league2") and "#CPL" not in tags:
        tags.append("#CPL")
    lines = [html.escape(" · ".join(info)), "",
             f"📰 CPL Official: {live.SITE}/match/{mid}", " ".join(tags)]
    if settings.get("footer"):
        lines.append(html.escape(settings["footer"]))
    return lines


def event_text(m, mid, new, all_events, comp_km, table, settings):
    """One message for everything new in this poll (usually a single event)."""
    h_en, a_en, home, away = names(m, table)
    hs, as_ = score_of(all_events)
    goals = [e for e in new if e[1] in GOALS]
    reds = [e for e in new if e[1] in REDS]
    team = lambda side: h_en if side == "Home" else a_en
    lines = []
    if goals:
        lines.append(f"⚽ <b>គ្រាប់បាល់! {html.escape(home)} {hs}–{as_} {html.escape(away)}</b>")
        for side, label, player, minute in goals:
            lines.append(f"{minute}′ {html.escape(player)}{GOALS[label]} · {html.escape(team(side))}")
        for side, label, player, minute in reds:
            lines.append(f"🟥 {minute}′ {html.escape(player)}{REDS[label]} · {html.escape(team(side))}")
    else:
        side, label, player, minute = reds[0]
        lines.append(f"🟥 <b>កាតក្រហម! {html.escape(player)} ({html.escape(team(side))}) {minute}′</b>")
        for side, label, player, minute in reds[1:]:
            lines.append(f"🟥 {minute}′ {html.escape(player)}{REDS[label]} · {html.escape(team(side))}")
        if reds[0][1] == "Second yellow card":
            lines.append("កាតលឿងទី 2 → កាតក្រហម")
        lines.append(f"{html.escape(home)} {hs}–{as_} {html.escape(away)}")
    return "\n".join(lines + footer(m, mid, comp_km, settings))


def correction_text(m, mid, gone, all_events, comp_km, table, settings):
    h_en, a_en, home, away = names(m, table)
    hs, as_ = score_of(all_events)
    lines = [f"✏️ <b>បានកែតម្រូវ: {html.escape(home)} {hs}–{as_} {html.escape(away)}</b>"]
    for side, label, player, minute in gone:
        what = "គ្រាប់បាល់" if label in GOALS else "កាតក្រហម"
        lines.append(f"{what}របស់ {html.escape(player)} {minute}′ ត្រូវបានលុបចេញពីទំព័រ CPL")
    return "\n".join(lines + footer(m, mid, comp_km, settings))


# ---------- sending ----------
def send(text, m, cfg, token, chat, dry):
    threads = live.topics_for([m["home"], m["away"]], cfg.get("topics", {})) or [None]
    for th in threads:
        if dry:
            print(f"--- [topic {th or 'General'}]\n{text}\n")
            continue
        try:
            bot.send_telegram(token, chat, text, th)
        except Exception as e:
            print(f"[telegram] topic {th}: {e}")
            if th:
                try:
                    bot.send_telegram(token, chat, text)
                except Exception as e2:
                    print(f"[telegram] General: {e2}")
        time.sleep(2)


def save_debug(mid, page_html):
    os.makedirs(DEBUG_DIR, exist_ok=True)
    clean = re.sub(r"<(script|style|svg|noscript)\b.*?</\1>", "", page_html, flags=re.S | re.I)
    path = os.path.join(DEBUG_DIR, f"live_{mid}_{now_kh():%m%d_%H%M}.html")
    with open(path, "w", encoding="utf-8") as f:
        f.write(clean)
    snaps = sorted(os.listdir(DEBUG_DIR))
    for old in snaps[:-6]:
        os.remove(os.path.join(DEBUG_DIR, old))


# ---------- one pass over the watched matches ----------
def poll(watch, state, cfg, ctx, dry):
    """Read each watched match once; post what's new. Returns ids still being played."""
    still = []
    for mid, m in watch.items():
        try:
            page = live.get(f"{live.SITE}/match/{mid}")
        except Exception as e:
            print(f"[site] match {mid}: {e}")
            still.append(mid)
            continue
        info = match_info(page)
        if info:
            m["finished"] = info["finished"]
        events = page_events(page)
        st = state["matches"].setdefault(str(mid), {"posted": {}, "missing": {}, "next": 1})
        posted = st["posted"]
        new, gone_keys = match_up(events, posted)
        if new or gone_keys:
            save_debug(mid, page)
        if new:
            text = event_text(m, mid, new, events, ctx["comps_km"].get(m["comp"], ""), ctx["table"], cfg["settings"])
            send(text, m, cfg, ctx["token"], ctx["chat"], dry)
            for e in new:
                posted[str(st["next"])] = list(e)
                st["next"] += 1
            print(f"[posted] match {mid}: " + ", ".join(f"{e[1]} {e[2]} {e[3]}'" for e in new))
        # a posted event missing twice in a row -> correction (once)
        gone = []
        for k in gone_keys:
            st["missing"][k] = st["missing"].get(k, 0) + 1
            if st["missing"][k] == 2:
                gone.append(tuple(posted[k]))
                del posted[k]
                del st["missing"][k]
        for k in list(st["missing"]):
            if k not in gone_keys:
                del st["missing"][k]
        if gone:
            text = correction_text(m, mid, gone, events, ctx["comps_km"].get(m["comp"], ""), ctx["table"], cfg["settings"])
            send(text, m, cfg, ctx["token"], ctx["chat"], dry)
        if not dry:
            bot.save_json(STATE_PATH, state)
        if not m["finished"] and now_kh() < m["kickoff"] + MATCH_LENGTH:
            still.append(mid)
        elif m["finished"]:
            print(f"[full-time] match {mid}")
    return still


def find_matches(cfg):
    """Matches about to start or being played now: {id: info}."""
    live_state = bot.load_json(os.path.join(HERE, "live_state.json"), {})
    now = now_kh()
    watch = {}
    for mid in weekly.scan_ids(live_state, spread_before=3, spread_after=20):
        try:
            page = live.get(f"{live.SITE}/match/{mid}")
        except Exception:
            continue
        time.sleep(0.2)
        m = match_info(page)
        if not m or m["finished"] or m["comp"] not in COMPS:
            continue
        if m["kickoff"] - START_BEFORE <= now <= m["kickoff"] + MATCH_LENGTH:
            watch[mid] = m
            print(f"[watch] {mid}: {m['home']} vs {m['away']} {m['kickoff']:%d/%m %H:%M}")
    return watch


def main():
    dry = "--dry-run" in sys.argv
    once = "--once" in sys.argv
    cfg = bot.load_json(os.path.join(HERE, "config.json"), {})
    cfg.setdefault("settings", {})
    bot.apply_sheet(cfg)
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    chat = os.environ.get("TELEGRAM_CHAT_ID", "")
    if not dry and not (token and chat):
        sys.exit("Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID.")

    watch = find_matches(cfg)
    if not watch:
        print("No match on now.")
        return
    state = bot.load_json(STATE_PATH, {"matches": {}})
    state.setdefault("matches", {})
    # keep the state small: drop matches not touched for a long time
    if len(state["matches"]) > 60:
        for k in sorted(state["matches"], key=int)[:-60]:
            del state["matches"][k]
    ctx = {"token": token, "chat": chat, "table": live.khmer_names(cfg),
           "comps_km": cfg.get("live", {}).get("competitions_km", {})}
    started = now_kh()
    while watch:
        first_ko = min(m["kickoff"] for m in watch.values())
        if now_kh() < first_ko - timedelta(minutes=2) and not once:
            time.sleep(POLL_SECONDS)              # not kicked off yet: just wait
            continue
        still = poll(watch, state, cfg, ctx, dry)
        watch = {mid: watch[mid] for mid in still}
        if once or now_kh() - started > MAX_RUN:
            break
        if watch:
            time.sleep(POLL_SECONDS)
    print("Done.")


if __name__ == "__main__":
    main()
