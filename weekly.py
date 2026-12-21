"""
Jaya XI - weekly recap and weekly preview posts, in # General.

  python weekly.py recap     -> last week's results + standings highlights (post Mondays)
  python weekly.py preview   -> next 7 days' fixtures, all competitions (post Thu/Fri)
  add --dry-run to print instead of sending

Everything comes from the official site, cpl-cambodia.com - standings, results and
fixtures - plus Gemini for the short Khmer highlight lines in the recap (optional:
without GEMINI_API_KEY the recap still posts, just without the highlight lines).
"""

import json
import os
import re
import sys
import time
from datetime import datetime, timedelta

import bot      # same folder: load_json, save_json, send_telegram, sheet_rows
import live     # same folder: get, text_of, page_competition, competition_of,
                 # short_name, parse_fixture, khmer_names, to_khmer, name_matches, DAYS_KM, MONTHS, SITE, KH

try:
    import summarize
except ImportError:
    summarize = None

HERE = os.path.dirname(os.path.abspath(__file__))
LEAGUE_PATH = {"premier": "premier-league", "league2": "league-2"}
RECAP_WINDOW = timedelta(days=9)     # how far back a "finished" match still counts as this week
PREVIEW_WINDOW = timedelta(days=7)   # how far ahead a fixture is shown in the preview


# ---------- reading the official site ----------

def read_standing(comp):
    """Table rows in on-site order: [{"name","played","won","drawn","lost","gf","ga","gd","pts"}, ...]."""
    path = LEAGUE_PATH[comp]
    t = live.text_of(live.get(f"{live.SITE}/{path}/standing"))
    rows = []
    for m in re.finditer(r"([A-Za-z][A-Za-z .'&\-]{2,70}?)\s+(\d{1,2})\s+(\d{1,2})\s+(\d{1,2})\s+(\d{1,2})"
                         r"\s+(\d{1,3})\s+(\d{1,3})\s+([+\-\u2212]?\d{1,3})\s+(\d{1,3})(?!\d)", t):
        name = live.short_name(m.group(1).strip())
        p, w, d, l, gf, ga = (int(m.group(i)) for i in (2, 3, 4, 5, 6, 7))
        if w + d + l != p or not name or len(name) < 2:
            continue
        if any(r["name"].lower() == name.lower() for r in rows):
            continue
        rows.append({"name": name, "played": p, "won": w, "drawn": d, "lost": l,
                     "gf": gf, "ga": ga, "gd": m.group(8), "pts": int(m.group(9))})
    return rows


def team_headings(page_html):
    heads = [live.text_of(h) for h in re.findall(r"<h[2-4][^>]*>(.*?)</h[2-4]>", page_html, flags=re.S | re.I)]
    return [h for h in heads if h and not live.competition_of(h) and len(h) < 60
            and not re.search(r"match|line-?up|stat|news|table|week", h, flags=re.I)]


def parse_finished(page_html):
    """Match page -> dict(comp, home, away, score, week, date) for a FINISHED match, or None."""
    t = live.text_of(page_html)
    comp = live.page_competition(page_html)
    if not comp or not re.search(r"Full[\s-]*time|\bFT\b", t, flags=re.I):
        return None
    m = re.search(r"(?:Full[\s-]*time|\bFT\b|Final)\D{0,40}?(\d{1,2})\s*[:\-\u2013]\s*(\d{1,2})(?!\d)", t, flags=re.I)
    if not m:
        return None
    w = re.search(r"\b(?:Week|Matchweek|Matchday|Round)\s*(\d{1,2})\b", t, flags=re.I)
    d = re.search(r"(\d{1,2})\s+([A-Za-z]{3})[a-z]*\.?\s+(20\d\d)", t, flags=re.I)
    date = None
    if d:
        mon = live.MONTHS.get(d.group(2).lower()[:3])
        if mon:
            date = datetime(int(d.group(3)), mon, int(d.group(1)), tzinfo=live.KH)
    heads = team_headings(page_html)
    if len(heads) < 2:
        hm = re.search(r"\bHome\b\s*(.{3,60}?)\s*(?:Full|FT|\d{1,2}\s*[:\-\u2013])", t, flags=re.I)
        am = re.search(r"\bAway\b\s*(.{3,60})", t, flags=re.I)
        heads = [hm.group(1) if hm else "", am.group(1) if am else ""]
    if len(heads) < 2 or not heads[0] or not heads[1]:
        return None
    return {"comp": comp, "home": live.short_name(heads[0]), "away": live.short_name(heads[1]),
            "score": f"{m.group(1)}-{m.group(2)}", "week": int(w.group(1)) if w else None, "date": date}


def scan_ids(state, spread_before=35, spread_after=10):
    """Match ids worth checking: the homepage's own links, plus a window around each
    competition's current scan pointer (kept in live_state.json by live.py)."""
    ids = set()
    try:
        page = live.get(live.SITE + "/")
        ids.update(int(x) for x in re.findall(r"match(?:/|\\/|%2F)+(\d{2,6})", page))
    except Exception as e:
        print(f"[site] homepage: {e}")
    for start in state.get("scan", {"premier": 965, "league2": 1030}).values():
        start = int(start)
        ids.update(range(max(1, start - spread_before), start + spread_after))
    return sorted(ids)


def fetch_matches(ids):
    """One pass over the match pages: (finished[], upcoming[]) across every competition."""
    finished, upcoming = [], []
    for mid in ids:
        try:
            page = live.get(f"{live.SITE}/match/{mid}")
        except Exception:
            continue
        time.sleep(0.2)
        fin = parse_finished(page)
        if fin:
            finished.append(fin)
            continue
        try:
            fx = live.parse_fixture(page)
        except Exception:
            continue
        if fx and not fx.get("finished") and fx.get("home"):
            upcoming.append(fx)
    return finished, upcoming


# ---------- building the posts ----------

def km_line(name, table):
    km = live.to_khmer(name, table)
    return f"{name} ({km})" if km else name


def recap_text(cfg, gemini_key, model, dry):
    live_cfg = cfg.get("live", {})
    comp_km = live_cfg.get("competitions_km", {})
    table = live.khmer_names(cfg)
    state = bot.load_json(os.path.join(HERE, "live_state.json"), {})
    ids = scan_ids(state)
    finished, _ = fetch_matches(ids)
    now = datetime.now(live.KH)
    finished = [f for f in finished if f["comp"] in LEAGUE_PATH
                and (f["date"] is None or now - f["date"] <= RECAP_WINDOW)]
    if not finished:
        print("[recap] no finished matches found in the last few days")
        return None

    lines = ["📊 <b>សង្ខេបសប្តាហ៍</b>"]
    highlights_all = []
    for comp in ("premier", "league2"):
        comp_matches = [f for f in finished if f["comp"] == comp]
        if not comp_matches:
            continue
        week = max((f["week"] for f in comp_matches if f["week"]), default=None)
        week_km = f"សប្តាហ៍ទី {week} — " if week else ""
        lines.append(f"\n🏆 <b>{week_km}{comp_km.get(comp, comp)}</b>")
        for f in comp_matches:
            lines.append(f"⚽ {km_line(f['home'], table)} {f['score']} {km_line(f['away'], table)}")

        rows = []
        try:
            rows = read_standing(comp)
        except Exception as e:
            print(f"[recap] {comp} standing not read: {e}")
        if rows:
            top, bottom = rows[0], rows[-1]
            facts = {"table": [{"pos": i + 1, **r} for i, r in enumerate(rows)],
                     "this_week_results": [f"{f['home']} {f['score']} {f['away']}" for f in comp_matches]}
            if gemini_key and summarize:
                try:
                    names_km = "; ".join(f"{r['name']} = {live.to_khmer(r['name'], table)}"
                                         for r in rows if live.to_khmer(r['name'], table))
                    hl = summarize.weekly_highlights(facts, gemini_key, model, names_km=names_km,
                                                     league_name=comp_km.get(comp, comp))
                    highlights_all += hl
                except Exception as e:
                    print(f"[recap] {comp} highlights failed: {e}")
            else:
                # no Gemini key: one safe, purely-computed line instead of nothing
                highlights_all.append(
                    f"🏆 {km_line(top['name'], table)} នៅកន្លែងទីមួយលើតារាង "
                    f"({top['pts']} ពិន្ទុ {top['played']} ប្រកួត)")
    if highlights_all:
        lines.append("")
        lines += [f"▪️ {h}" for h in highlights_all[:6]]

    s = cfg.get("settings", {})
    tags = " ".join(s.get("hashtags", ["#JayaXI"]))
    footer = s.get("footer", "")
    lines.append(f"\n{tags}")
    if footer:
        lines.append(footer)
    return "\n".join(lines)


def preview_text(cfg):
    live_cfg = cfg.get("live", {})
    comp_km = live_cfg.get("competitions_km", {})
    table = live.khmer_names(cfg)
    state = bot.load_json(os.path.join(HERE, "live_state.json"), {})
    ids = scan_ids(state, spread_before=5, spread_after=45)
    _, upcoming = fetch_matches(ids)
    now = datetime.now(live.KH)
    upcoming = [f for f in upcoming if now <= f["kickoff"] <= now + PREVIEW_WINDOW]
    if not upcoming:
        print("[preview] no fixtures found in the next 7 days")
        return None
    upcoming.sort(key=lambda f: f["kickoff"])

    lines = ["📅 <b>កម្មវិធីប្រកួតសប្តាហ៍ក្រោយ</b>"]
    by_comp = {}
    for fx in upcoming:
        by_comp.setdefault(fx["comp"], []).append(fx)
    icon = {"premier": "🏆", "league2": "🥈", "cup": "🏆"}
    for comp in ("premier", "league2", "cup"):
        fxs = by_comp.get(comp)
        if not fxs:
            continue
        lines.append(f"\n{icon.get(comp, '⚽')} <b>{comp_km.get(comp, comp)}</b>")
        for fx in fxs:
            k = fx["kickoff"]
            h, a = km_line(fx["home"], table), km_line(fx["away"], table)
            lines.append(f"▪️ {live.DAYS_KM[k.weekday()]} {k:%d/%m} · {k:%H:%M} — {h} vs {a}")

    lines.append("\n📺 មើលការផ្សាយផ្ទាល់គ្រប់ប្រកួតនៅ topic ក្លឹបរៀងៗខ្លួន 15 នាទីមុនចាប់ផ្តើម")
    tags = " ".join(cfg.get("settings", {}).get("hashtags", ["#JayaXI"]))
    lines.append(f"\n{tags}")
    return "\n".join(lines)


# ---------- main ----------

def main():
    dry = "--dry-run" in sys.argv
    kind = next((a for a in sys.argv[1:] if a in ("recap", "preview")), None)
    if not kind:
        sys.exit("Usage: python weekly.py recap|preview [--dry-run]")

    cfg = bot.load_json(os.path.join(HERE, "config.json"), {})
    bot.apply_sheet(cfg)
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    chat = os.environ.get("TELEGRAM_CHAT_ID", "")
    gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not dry and not (token and chat):
        sys.exit("Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID (or use --dry-run).")

    state_path = os.path.join(HERE, "weekly_state.json")
    state = bot.load_json(state_path, {})
    iso = datetime.now(live.KH).isocalendar()
    week_key = f"{iso[0]}-W{iso[1]:02d}"
    if not dry and state.get(f"{kind}_week") == week_key:
        print(f"[{kind}] already posted this week ({week_key}); skipping")
        return

    text = (recap_text(cfg, gemini_key, cfg.get("summary", {}).get("model"), dry) if kind == "recap"
            else preview_text(cfg))
    if not text:
        print(f"Nothing to post ({kind}).")
        return
    if dry:
        print("-" * 40 + f"\n{text}")
        return
    bot.send_telegram(token, chat, text)        # posted in # General (no thread id)
    state[f"{kind}_week"] = week_key
    bot.save_json(state_path, state)
    print(f"[posted] {kind}")


if __name__ == "__main__":
    main()
