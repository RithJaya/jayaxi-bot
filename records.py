"""
Jaya XI - Cambodian football all-time records tracker.

Scans newly finished CPL / League 2 matches on cpl-cambodia.com and compares
them against the all-time records kept in the "Jaya XI - records" Google
Sheet (tabs: all_time, current_season, champions_history). When a match
beats an all-time record, the admin gets a Yes/No question on Telegram
*first* - nothing is posted to the group until the admin taps Yes.

  python records.py scan     -> look for newly finished matches, ask the admin about any broken record
  python records.py answers  -> read the admin's Yes/No taps and post approved ones
  add --dry-run to "scan" to print instead of asking

Secrets used: TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID, TELEGRAM_ADMIN_ID
(the same three the rest of the bot already uses).
"""

import os
import re
import sys
import time
import uuid

import bot    # same folder: load_json, save_json, send_telegram, sheet_rows
import live   # same folder: get, text_of, KH
import weekly  # same folder: scan_ids, parse_finished, LEAGUE_PATH

HERE = os.path.dirname(os.path.abspath(__file__))
STATE_PATH = os.path.join(HERE, "records_state.json")

# Which categories are worth an alert, and which direction counts as "broken".
# (lowest_attendance is kept in the sheet for reference only - a quiet match
#  day is not something to celebrate, so it is never auto-posted.)
ALERTABLE = {
    "biggest_win_margin": "higher",
    "most_goals_match": "higher",
    "highest_attendance": "higher",
}

LABEL_KM = {
    # the sheet's match records cover CPL data from 2022 onward, so say so
    "biggest_win_margin": "ឈ្នះដាច់បំផុត ចាប់តាំងពីឆ្នាំ 2022",
    "most_goals_match": "ប្រកួតមានគ្រាប់ច្រើនបំផុត ចាប់តាំងពីឆ្នាំ 2022",
    "highest_attendance": "អ្នកចូលមើលច្រើនបំផុត ចាប់តាំងពីឆ្នាំ 2022",
}


# ---------- state ----------

def load_state():
    return bot.load_json(STATE_PATH, {"checked": [], "current": {}, "pending": {}, "tg_offset": 0})


def save_state(state):
    state["checked"] = state["checked"][-4000:]   # keep the file small
    bot.save_json(STATE_PATH, state)


# ---------- reading the records sheet ----------

def read_alltime(cfg):
    """{"category_key": {"value": float, "name": str, "date": str}} - the #1 (rank 1) row of
    each category in the all_time tab. The sheet can also hold rank 2-5 rows (a ranked list,
    so the owner can post "who's chasing this record" content), but only rank 1 is ever the
    record to beat here."""
    sh = cfg.get("records_sheet", {})
    sid = sh.get("id")
    if not sid:
        raise RuntimeError("config.json has no records_sheet.id yet")
    out = {}
    for row in bot.sheet_rows(sid, sh.get("all_time_tab", "all_time")):
        key = row.get("category_key", "").strip()
        if not key or str(row.get("rank", "")).strip() not in ("", "1"):
            continue  # only the #1 entry of each category is the record to beat
        try:
            value = float(row.get("value", "").replace(",", ""))
        except ValueError:
            continue
        out[key] = {"value": value, "name": row.get("name", ""), "date": row.get("date", "")}
    return out


def best_so_far(key, alltime, state):
    """The record to beat right now: the sheet's value, or a higher one this
    season already found (kept in records_state.json, not written back to the
    sheet - the owner edits the sheet, the bot only reads it)."""
    sheet_val = alltime.get(key, {}).get("value")
    found_val = state["current"].get(key, {}).get("value")
    if sheet_val is None:
        return found_val
    if found_val is None:
        return sheet_val
    return max(sheet_val, found_val)


# ---------- reading finished matches (reuses weekly.py's helpers) ----------

def parse_attendance(page_html):
    t = live.text_of(page_html)
    # take the whole number: "10123" and "10,123" must both read as 10123
    m = re.search(r"Attendance\D{0,12}(\d[\d,]*)", t, flags=re.I)
    if not m:
        return None
    try:
        return int(m.group(1).replace(",", ""))
    except ValueError:
        return None


def scan_matches(state):
    """[{"id", "comp", "home", "away", "score", "margin", "total_goals",
         "attendance", "date"}] for matches not already checked."""
    ids = [i for i in weekly.scan_ids(state) if i not in state["checked"]]
    found = []
    for mid in ids:
        try:
            page = live.get(f"{live.SITE}/match/{mid}")
        except Exception:
            continue
        time.sleep(0.2)
        fin = weekly.parse_finished(page)
        state["checked"].append(mid)
        if not fin:
            continue
        try:
            h, a = (int(x) for x in fin["score"].split("-"))
        except ValueError:
            continue
        found.append({
            "id": mid, "comp": fin["comp"], "home": fin["home"], "away": fin["away"],
            "score": fin["score"], "margin": abs(h - a), "total_goals": h + a,
            "attendance": parse_attendance(page),
            "date": fin["date"].strftime("%Y-%m-%d") if fin["date"] else "",
        })
    return found


# ---------- building the Yes/No question ----------

def value_for(key, m):
    return {"biggest_win_margin": m["margin"], "most_goals_match": m["total_goals"],
            "highest_attendance": m["attendance"]}.get(key)


def announce_text(key, m, table):
    home, away = weekly.km_line(m["home"], table), weekly.km_line(m["away"], table)
    if key == "biggest_win_margin":
        extra = f"(ឈ្នះដាច់ {m['margin']} គ្រាប់)"
    elif key == "most_goals_match":
        extra = f"({m['total_goals']} គ្រាប់សរុប)"
    else:
        extra = f"({m['attendance']:,} នាក់)"
    return (f"🚨 <b>កំណត់ត្រាថ្មី! {LABEL_KM[key]}</b>\n\n"
            f"⚽ {home} {m['score']} {away} {extra}")


def tg(method, fields):
    """Thin Telegram call (no files needed here - the shorts bot's tg() is in another folder)."""
    import json as _json
    import urllib.error
    import urllib.parse
    import urllib.request
    token = os.environ["TELEGRAM_BOT_TOKEN"]
    url = f"https://api.telegram.org/bot{token}/{method}"
    fields = {k: (_json.dumps(v) if isinstance(v, (dict, list)) else str(v)) for k, v in fields.items()}
    req = urllib.request.Request(url, data=urllib.parse.urlencode(fields).encode(),
                                 headers={"User-Agent": "Mozilla/5.0 (compatible; JayaXIBot/2.0)"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            res = _json.loads(r.read())
    except urllib.error.HTTPError as e:
        res = _json.loads(e.read() or b"{}")
    if not res.get("ok"):
        raise RuntimeError(f"{method}: {res.get('description', res)}")
    return res["result"]


# ---------- commands ----------

def scan(dry=False):
    cfg = bot.load_json(os.path.join(HERE, "config.json"), {})
    bot.apply_sheet(cfg)
    table = live.khmer_names(cfg)
    state = load_state()
    try:
        alltime = read_alltime(cfg)
    except Exception as e:
        print(f"[records] couldn't read the records sheet: {e}")
        save_state(state)
        return

    matches = scan_matches(state)
    print(f"[records] {len(matches)} newly-finished match(es) checked")
    admin = os.environ.get("TELEGRAM_ADMIN_ID", "").strip()
    asked = 0
    for m in matches:
        for key in ALERTABLE:
            val = value_for(key, m)
            if val is None:
                continue
            best = best_so_far(key, alltime, state)
            if best is not None and val <= best:
                continue
            text = announce_text(key, m, table)
            if dry:
                print("-" * 40 + f"\n[{key}] beats {best} -> {val}\n{text}")
                continue
            if not admin:
                print(f"[records] TELEGRAM_ADMIN_ID not set - can't ask about {key}")
                continue
            pid = uuid.uuid4().hex[:8]
            tg("sendMessage", {
                "chat_id": admin,
                "text": f"{text}\n\n<b>តើយល់ព្រមផ្សាយកំណត់ត្រានេះចូលក្រុមទេ?</b>",
                "parse_mode": "HTML",
                "reply_markup": {"inline_keyboard": [[
                    {"text": "✅ យល់ព្រម", "callback_data": f"record:yes:{pid}"},
                    {"text": "❌ កុំផ្សាយ", "callback_data": f"record:no:{pid}"}]]},
            })
            state["pending"][pid] = {"key": key, "value": val, "text": text, "at": int(time.time())}
            asked += 1
    if asked:
        print(f"[records] asked the admin about {asked} possible record(s)")
    save_state(state)


def answers():
    cfg = bot.load_json(os.path.join(HERE, "config.json"), {})
    token, chat = os.environ.get("TELEGRAM_BOT_TOKEN", ""), os.environ.get("TELEGRAM_CHAT_ID", "")
    admin = str(os.environ.get("TELEGRAM_ADMIN_ID", "")).strip()
    state = load_state()
    updates = tg("getUpdates", {"offset": state["tg_offset"], "timeout": 0,
                                "allowed_updates": ["callback_query"]})
    for u in updates:
        state["tg_offset"] = u["update_id"] + 1
        cq = u.get("callback_query")
        if not cq:
            continue
        parts = (cq.get("data") or "").split(":")
        if len(parts) != 3 or parts[0] != "record":
            continue
        _, answer, pid = parts
        if str(cq["from"]["id"]) != admin:
            tg("answerCallbackQuery", {"callback_query_id": cq["id"], "text": "Only the admin can approve."})
            continue
        job = state["pending"].pop(pid, None)
        if not job:
            tg("answerCallbackQuery", {"callback_query_id": cq["id"], "text": "Already done."})
            continue
        if answer == "yes":
            bot.send_telegram(token, chat, job["text"])
            cur = state["current"].setdefault(job["key"], {})
            cur["value"] = job["value"]
            note = "✅ បានផ្សាយទៅក្រុមហើយ។"
        else:
            note = "❌ រំលង - មិនបានផ្សាយទេ។"
        tg("answerCallbackQuery", {"callback_query_id": cq["id"], "text": note})
        try:
            tg("editMessageText", {"chat_id": cq["message"]["chat"]["id"],
                                   "message_id": cq["message"]["message_id"],
                                   "text": f"{job['text']}\n\n{note}", "parse_mode": "HTML"})
        except Exception as e:
            print(f"[records] couldn't edit message: {e}")
    for pid in [p for p, j in state["pending"].items() if time.time() - j["at"] > 7 * 86400]:
        state["pending"].pop(pid)
    save_state(state)


def main():
    dry = "--dry-run" in sys.argv
    cmd = next((a for a in sys.argv[1:] if a in ("scan", "answers")), None)
    if not cmd:
        sys.exit("Usage: python records.py scan|answers [--dry-run]")
    {"scan": lambda: scan(dry), "answers": answers}[cmd]()


if __name__ == "__main__":
    main()
