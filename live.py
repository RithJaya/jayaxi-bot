"""
Jaya XI - match-time posts with the OFFICIAL live link.

Runs every hour. It reads the fixtures on cpl-cambodia.com (each /match/<id>
page). When a match kicks off within the next ~2.5 hours, it waits until
15 minutes before kick-off and posts in both clubs' topics:

    🔴 ដល់ម៉ោងប្រកួតហើយ · 18:00
    Phnom Penh Crown vs Visakha
    📺 ទស្សនាការផ្សាយផ្ទាល់នៅទីនេះ: <official link>

Links (config.json -> "live"): Premier League -> CPL+, League 2 -> CPL TV-Plus,
Hun Sen Cup -> CNCC. Each match is posted once (live_state.json).

    python live.py            normal run
    python live.py --dry-run  print what it would post, no waiting, no sending
"""

import html
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timedelta, timezone

import bot   # same folder: send_telegram, contains_any, load_json, save_json

HERE = os.path.dirname(os.path.abspath(__file__))
STATE_PATH = os.path.join(HERE, "live_state.json")
SITE = "https://www.cpl-cambodia.com"
UA = "Mozilla/5.0 (compatible; JayaXIBot/2.0; +https://t.me/jayaxikh)"
KH = timezone(timedelta(hours=7))            # kick-off times on the site are Cambodia time
MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
LOOK_AHEAD = timedelta(minutes=150)          # how far ahead a run will wait for a match
LATE_OK = timedelta(minutes=20)              # still post if GitHub started the run a bit late
SCAN = 16                                    # match ids checked after each pointer


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", "replace")


def text_of(fragment):
    t = re.sub(r"<(script|style)\b.*?</\1>", " ", fragment, flags=re.S | re.I)
    t = re.sub(r"<[^>]+>", " ", t)
    return re.sub(r"\s+", " ", html.unescape(t)).strip()


def short_name(name):
    name = re.sub(r"\bF\.?C\.?\b", " ", name)
    return re.sub(r"\s+", " ", name).strip(" -–")


def competition_of(t):
    low = t.lower()
    if "hun sen cup" in low:
        return "cup"
    if "premier league" in low:
        return "premier"
    if re.search(r"league\s*(?:2|two)(?!\d)", low):     # "League 2", not "League 2026/27"
        return "league2"
    return None


def page_competition(page_html):
    """The match's own competition, from its headings / title (not the site menu)."""
    parts = re.findall(r"<h1[^>]*>(.*?)</h1>", page_html, flags=re.S | re.I)
    parts += re.findall(r"<title[^>]*>(.*?)</title>", page_html, flags=re.S | re.I)
    parts += re.findall(r"<h[2-3][^>]*>(.*?)</h[2-3]>", page_html, flags=re.S | re.I)
    for p in parts:
        c = competition_of(text_of(p))
        if c:
            return c
    return None


def parse_fixture(page_html):
    """Match page -> dict(comp, home, away, kickoff) or None."""
    t = text_of(page_html)
    comp = page_competition(page_html)
    if not comp:
        return None
    if re.search(r"Full[\s-]*time|\bFT\b", t, flags=re.I):
        return {"comp": comp, "finished": True}
    k = re.search(r"(\d{1,2})\s+([A-Za-z]{3})[a-z]*\.?\s+(20\d\d)\D{0,30}?Kick[\s-]*off\s*(\d{1,2})[:.](\d{2})",
                  t, flags=re.I)
    if not k:
        return None
    day, mon, year, hh, mm = k.groups()
    mon = MONTHS.get(mon.lower()[:3])
    if not mon:
        return None
    kickoff = datetime(int(year), mon, int(day), int(hh), int(mm), tzinfo=KH)
    # team names: <h2>/<h3> headings that aren't the competition title
    heads = [text_of(h) for h in re.findall(r"<h[2-4][^>]*>(.*?)</h[2-4]>", page_html, flags=re.S | re.I)]
    heads = [h for h in heads if h and not competition_of(h) and len(h) < 60
             and not re.search(r"match|line-?up|stat|news|table|week", h, flags=re.I)]
    if len(heads) < 2:
        hm = re.search(r"\bHome\b\s*(.{3,60}?)\s*(?:Kick|\d{1,2}\s|vs|Away)", t, flags=re.I)
        am = re.search(r"\bAway\b\s*(.{3,60}?)(?:\s{2,}|$|Line|Match|Stat)", t, flags=re.I)
        heads = [hm.group(1) if hm else "", am.group(1) if am else ""]
    if not heads[0] or not heads[1]:
        return None
    return {"comp": comp, "finished": False, "kickoff": kickoff,
            "home": short_name(heads[0]), "away": short_name(heads[1])}


def topics_for(names, topics):
    """Thread ids of the clubs named (both clubs). Empty list -> # General."""
    found = []
    for name in names:
        for key, t in topics.items():
            if t.get("thread_id") and bot.contains_any(name, t.get("keywords", [])):
                found.append(t["thread_id"])
                break
    return list(dict.fromkeys(found))


def git_save():
    if os.environ.get("GITHUB_ACTIONS") != "true":
        return
    cmds = [["git", "config", "user.name", "cpl-bot"],
            ["git", "config", "user.email", "cpl-bot@users.noreply.github.com"],
            ["git", "add", "live_state.json"],
            ["git", "commit", "-q", "-m", "Live: posted match"],
            ["git", "pull", "--rebase", "-q"],
            ["git", "push", "-q"]]
    for c in cmds:
        subprocess.run(c, cwd=HERE, check=False)


def main():
    dry = "--dry-run" in sys.argv
    cfg = bot.load_json(os.path.join(HERE, "config.json"), {})
    live = cfg.get("live", {})
    links = live.get("links", {})
    note = live.get("note", "").strip()
    before = timedelta(minutes=int(live.get("minutes_before", 15)))
    topics = cfg.get("topics", {})
    state = bot.load_json(STATE_PATH, {})
    state.setdefault("posted", [])
    state.setdefault("scan", {"premier": 965, "league2": 1030})

    token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    chat = os.environ.get("TELEGRAM_CHAT_ID", "")
    if not dry and not (token and chat):
        sys.exit("Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID.")

    # which match pages to read: homepage links + a window after each pointer
    ids = set()
    try:
        ids.update(int(x) for x in re.findall(r"match(?:/|\\/|%2F)+(\d{2,6})", get(SITE + "/")))
    except Exception as e:
        print(f"[site] homepage: {e}")
    for start in state["scan"].values():
        ids.update(range(int(start), int(start) + SCAN))

    now = datetime.now(KH)
    upcoming, lowest_open = [], {}
    for mid in sorted(ids):
        try:
            fx = parse_fixture(get(f"{SITE}/match/{mid}"))
        except Exception:
            continue
        time.sleep(0.2)
        if not fx:
            continue
        if not fx["finished"]:
            lowest_open[fx["comp"]] = min(lowest_open.get(fx["comp"], mid), mid)
            print(f"[match {mid}] {fx['comp']}: {fx['home']} vs {fx['away']} – "
                  f"{fx['kickoff']:%a %d %b %H:%M}")
            if str(mid) not in state["posted"] and now - LATE_OK <= fx["kickoff"] <= now + LOOK_AHEAD:
                fx["id"] = mid
                upcoming.append(fx)
    # next run starts reading at the first match that isn't finished yet
    for comp, mid in lowest_open.items():
        if comp in state["scan"]:
            state["scan"][comp] = max(int(state["scan"][comp]), mid - 2)
    bot.save_json(STATE_PATH, state)

    if not upcoming:
        print("No match starting in the next 2.5 hours.")
        return

    for fx in sorted(upcoming, key=lambda f: f["kickoff"]):
        link = links.get(fx["comp"])
        if not link:
            print(f"[skip] no live link set for {fx['comp']}")
            continue
        post_at = fx["kickoff"] - before
        wait = (post_at - datetime.now(KH)).total_seconds()
        if wait > 0 and not dry:
            print(f"Waiting {int(wait // 60)} min to post {fx['home']} vs {fx['away']}…")
            time.sleep(wait)
        lines = [f"🔴 ដល់ម៉ោងប្រកួតហើយ · {fx['kickoff']:%H:%M}",
                 f"<b>{html.escape(fx['home'])} vs {html.escape(fx['away'])}</b>",
                 f"📺 ទស្សនាការផ្សាយផ្ទាល់នៅទីនេះ: {html.escape(link)}"]
        if note:
            lines.append(html.escape(note))
        text = "\n".join(lines)
        threads = topics_for([fx["home"], fx["away"]], topics) or [None]
        for th in threads:
            if dry:
                print(f"--- [topic {th or 'General'}]\n{text}")
                continue
            try:
                bot.send_telegram(token, chat, text, th)
            except Exception as e:
                print(f"[telegram] topic {th}: {e}")
                if th:                                   # wrong topic -> General instead
                    bot.send_telegram(token, chat, text)
            time.sleep(3)
        if not dry:
            state["posted"].append(str(fx["id"]))
            state["posted"] = state["posted"][-300:]
            bot.save_json(STATE_PATH, state)
            git_save()
        print(f"[posted] {fx['home']} vs {fx['away']}")


if __name__ == "__main__":
    main()
