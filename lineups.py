"""
Jaya XI - starting line-ups post, shortly before kick-off.

Runs every 15 minutes. For a match that kicks off within the next LOOK_AHEAD,
it reads the match page on cpl-cambodia.com; as soon as the official team
sheets are published ("Starting XI" for both clubs), it posts them once in
both clubs' topics, following the Jaya XI newsroom standard:

    📋 <b>Visakha (វិសាខា) vs RCAF (កងយោធពលខេមរភូមិន្ទ) — កីឡាករចូលលេងដំបូង</b>
    អាទិត្យ 20/12 · 18:00 · សប្តាហ៍ទី 12 · លីគកំពូលកម្ពុជា · Visakha Stadium

    Visakha
    អ្នកចាំទី: Keo Soksela
    ខ្សែការពារ: Tancler Ambiel Lucas
    ខ្សែកណ្ដាល: Sin Kakada (C) · Sor Rotana · ...
    ខ្សែប្រយុទ្ធ: Ewolo Ulrich Donovan · ...
    ...
    📰 CPL Official: https://www.cpl-cambodia.com/match/977
    #JayaXI #CPL

    python lineups.py               normal run
    python lineups.py --dry-run     print instead of sending
    python lineups.py --test FILE   print the post for a saved match page
"""

import html
import os
import re
import sys
import time
from datetime import datetime, timedelta

import bot      # same folder: load_json, save_json, send_telegram
import live     # same folder: get, parse_fixture, to_khmer, khmer_names, topics_for, DAYS_KM, SITE, KH
import weekly   # same folder: scan_ids
import results  # same folder: clean_html, nice_name, canon

HERE = os.path.dirname(os.path.abspath(__file__))
STATE_PATH = os.path.join(HERE, "lineups_state.json")
LOOK_AHEAD = timedelta(minutes=100)   # team sheets come out about an hour before kick-off
TOO_LATE = timedelta(minutes=20)      # after this, the line-ups are old news: skip
POSITIONS = [("Goalkeeper", "អ្នកចាំទី"), ("Defender", "ខ្សែការពារ"),
             ("Midfielder", "ខ្សែកណ្ដាល"), ("Forward", "ខ្សែប្រយុទ្ធ")]


def parse_lineups(page_html):
    """{"Home": [(number, name, position, captain)], "Away": [...]} for the starting XIs,
    or None while the team sheets are not published yet."""
    c = results.clean_html(page_html)
    out = {}
    for side, block in re.findall(r"<span> ?(Home|Away) ?</span> ?<h3>.*?</h3>(.*?)(?=<span> ?(?:Home|Away) ?</span> ?<h3>|</section>)",
                                  c, flags=re.S):
        xi = re.search(r"<h4> ?Starting XI ?</h4>(.*?)(?:<h4>|$)", block, flags=re.S)
        if not xi:
            continue
        players = []
        for li in re.findall(r"<li>(.*?)</li>", xi.group(1), flags=re.S):
            num = re.search(r"<span> ?(\d{1,3}) ?</span>", li)
            name = re.search(r"<strong> ?([^<]+?) ?</strong>", li)
            pos = re.search(r"<span> ?(Goalkeeper|Defender|Midfielder|Forward) ?</span>", li)
            cap = re.search(r"<span> ?C ?</span>", li)
            if name:
                players.append((num.group(1) if num else "", results.nice_name(name.group(1)),
                                pos.group(1) if pos else "", bool(cap)))
        if players:
            out[side] = players
    if len(out.get("Home", [])) >= 11 and len(out.get("Away", [])) >= 11:
        return out
    return None


def team_block(team, players):
    lines = [html.escape(team)]
    for pos, km in POSITIONS:
        names = [p[1] + (" (C)" if p[3] else "") for p in players if p[2] == pos]
        if names:
            lines.append(f"{km}: " + html.escape(" · ".join(names)))
    others = [p[1] + (" (C)" if p[3] else "") for p in players if p[2] not in dict(POSITIONS)]
    if others:
        lines.append(html.escape(" · ".join(others)))
    return lines


def lineup_text(fx, lineups, link, comp_km, table, settings, venue=""):
    h_en, a_en = results.canon(fx["home"]), results.canon(fx["away"])
    h_km = live.to_khmer(fx["home"], table) or h_en
    a_km = live.to_khmer(fx["away"], table) or a_en
    home = f"{h_en} ({h_km})" if h_km != h_en else h_en
    away = f"{a_en} ({a_km})" if a_km != a_en else a_en
    k = fx["kickoff"]
    lines = [f"📋 <b>{html.escape(home)} vs {html.escape(away)} — កីឡាករចូលលេងដំបូង</b>"]
    when = [f"{live.DAYS_KM[k.weekday()]} {k:%d/%m}", f"{k:%H:%M}"]
    if fx.get("stage"):
        when.append(fx["stage"])
    if comp_km:
        when.append(comp_km)
    if venue:
        when.append(venue)
    lines.append(html.escape(" · ".join(when)))
    lines.append("")
    lines += team_block(h_en, lineups["Home"])
    lines.append("")
    lines += team_block(a_en, lineups["Away"])
    lines.append("")
    lines.append(f"📰 CPL Official: {html.escape(link)}")
    tags = list(settings.get("hashtags", ["#JayaXI"]))
    if "#CPL" not in tags:
        tags.append("#CPL")
    lines.append(" ".join(tags))
    if settings.get("footer"):
        lines.append(html.escape(settings["footer"]))
    return "\n".join(lines)


def venue_of(page_html):
    c = results.clean_html(page_html)
    m = re.search(r"</h2> ?</div> ?</div> ?<div> ?<i> ?</i> ?<span> ?([^<]+?) ?</span>", c)
    return html.unescape(m.group(1)) if m else ""


def main():
    dry = "--dry-run" in sys.argv
    cfg = bot.load_json(os.path.join(HERE, "config.json"), {})
    settings = cfg.get("settings", {})
    comps_km = cfg.get("live", {}).get("competitions_km", {})

    if "--test" in sys.argv:
        page = open(sys.argv[sys.argv.index("--test") + 1], encoding="utf-8").read()
        fx = live.parse_fixture(page)
        lu = parse_lineups(page)
        if not fx or fx.get("finished") or not lu:
            sys.exit(f"No post: fixture={bool(fx and not fx.get('finished'))} lineups={bool(lu)}")
        print(lineup_text(fx, lu, f"{live.SITE}/match/<id>", comps_km.get(fx["comp"], ""),
                          live.khmer_names(cfg), settings, venue_of(page)))
        return

    bot.apply_sheet(cfg)
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    chat = os.environ.get("TELEGRAM_CHAT_ID", "")
    if not dry and not (token and chat):
        sys.exit("Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID.")
    state = bot.load_json(STATE_PATH, {"posted": []})
    live_state = bot.load_json(os.path.join(HERE, "live_state.json"), {})
    ids = [i for i in weekly.scan_ids(live_state, spread_before=3, spread_after=20)
           if str(i) not in state["posted"]]
    now = datetime.now(live.KH)
    table, sent = None, 0
    for mid in ids:
        try:
            page = live.get(f"{live.SITE}/match/{mid}")
        except Exception:
            continue
        time.sleep(0.2)
        try:
            fx = live.parse_fixture(page)
        except Exception:
            continue
        if not fx or fx.get("finished") or fx["comp"] not in ("premier", "league2"):
            continue
        if not (fx["kickoff"] - LOOK_AHEAD <= now <= fx["kickoff"] + TOO_LATE):
            continue
        lu = parse_lineups(page)
        if not lu:
            print(f"[match {mid}] {fx['home']} vs {fx['away']}: team sheets not out yet")
            continue
        if table is None:
            table = live.khmer_names(cfg)
        text = lineup_text(fx, lu, f"{live.SITE}/match/{mid}", comps_km.get(fx["comp"], ""),
                           table, settings, venue_of(page))
        threads = live.topics_for([fx["home"], fx["away"]], cfg.get("topics", {})) or [None]
        for th in threads:
            if dry:
                print(f"--- [match {mid} -> topic {th or 'General'}]\n{text}")
                continue
            try:
                bot.send_telegram(token, chat, text, th)
            except Exception as e:
                print(f"[telegram] topic {th}: {e}")
                if th:
                    bot.send_telegram(token, chat, text)
            time.sleep(3)
        if not dry:
            state["posted"].append(str(mid))
            state["posted"] = state["posted"][-500:]
            bot.save_json(STATE_PATH, state)
        sent += 1
        print(f"[posted] line-ups {fx['home']} vs {fx['away']}")
    if not sent:
        print("No new line-ups to post.")


if __name__ == "__main__":
    main()
