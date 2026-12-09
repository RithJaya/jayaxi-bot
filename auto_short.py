"""
Jaya XI - automatic weekly Short with Yes/No approval.

  python shorts/auto_short.py plan      -> handle Yes/No answers, then decide
                                           whether a new video must be made
                                           (writes build=yes/no for GitHub)
  python shorts/auto_short.py send      -> send the new video to the admin
                                           with ✅ Yes / ❌ No buttons

Results and table come from the official site, cpl-cambodia.com.
A video is only made when a whole week is finished (5 matches) and that week
was not done before. Tapping ✅ Yes posts it to the group, ❌ No skips it.

Secrets: TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID (the group), TELEGRAM_ADMIN_ID (you)
"""

import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
STATE_PATH = os.path.join(HERE, "state.json")
WEEK_PATH = os.path.join(HERE, "week.txt")
VIDEO_PATH = os.path.join(HERE, "out", "jayaxi_short.mp4")
SITE = "https://www.cpl-cambodia.com"
UA = "Mozilla/5.0 (compatible; JayaXIBot/2.0; +https://t.me/jayaxikh)"
FETCH_EVERY_HOURS = 3          # how often to look at the official site
MATCHES_PER_WEEK = 5           # 11 clubs -> 5 matches + 1 bye

sys.path.insert(0, HERE)
from make_short import CLUBS   # noqa: E402  (same club list as the video)

KHMER_DIGITS = str.maketrans("0123456789", "០១២៣៤៥៦៧៨៩")


# ---------- small helpers ----------

def load_state():
    try:
        with open(STATE_PATH, encoding="utf-8") as f:
            s = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        s = {}
    s.setdefault("last_week_done", 0)
    s.setdefault("last_fetch", 0)
    s.setdefault("tg_offset", 0)
    s.setdefault("pending", {})
    return s


def save_state(s):
    with open(STATE_PATH, "w", encoding="utf-8") as f:
        json.dump(s, f, ensure_ascii=False, indent=1)


def set_output(key, value):
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a") as f:
            f.write(f"{key}={value}\n")
    print(f"{key}={value}")


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", "replace")


def text_of(fragment):
    t = re.sub(r"<(script|style)\b.*?</\1>", " ", fragment, flags=re.S | re.I)
    t = re.sub(r"<[^>]+>", " ", t)
    return re.sub(r"\s+", " ", html.unescape(t)).strip()


def club_of(text):
    """Display name of the CPL club named in text, or None (e.g. League 2 clubs)."""
    low = text.lower()
    best = None
    for disp, code, color, words in CLUBS:
        for w in words:
            if len(w) <= 4:           # short codes like "isi", "pkr": whole word only
                m = re.search(r"(?<![a-z])" + re.escape(w) + r"(?![a-z])", low)
            else:
                m = re.search(re.escape(w), low)
            if m and (best is None or m.start() < best[0]):
                best = (m.start(), disp)
    return best[1] if best else None


# ---------- reading the official site ----------

def read_results():
    """Latest Premier League results from the homepage, with their week number."""
    page = get(SITE + "/")
    cards = re.findall(r'<a\b[^>]*href="([^"]*/match/(\d+))"[^>]*>(.*?)</a>', page, flags=re.S | re.I)
    results, seen = [], set()
    for href, mid, inner in cards:
        if mid in seen:
            continue
        seen.add(mid)
        t = text_of(inner)
        m = re.search(r"(?<!\d)(\d{1,2})\s*[-–]\s*(\d{1,2})(?!\d)", t)   # a score, not a kick-off time
        if not m:
            continue                                                     # fixture, not played yet
        home_txt = t[: m.start()]
        away_txt = re.sub(r"^\s*[A-Za-z]{3},?\s*\d{1,2}\s+[A-Za-z]{3}\.?\s*", "", t[m.end():])
        home, away = club_of(home_txt), club_of(away_txt)
        if not home or not away or home == away:
            continue                                                     # League 2 or unreadable
        results.append({"id": int(mid), "home": home, "away": away,
                        "score": f"{m.group(1)}-{m.group(2)}"})
    # week number + competition from each match page
    season = None
    for r in results:
        p = text_of(get(f"{SITE}/match/{r['id']}"))
        w = re.search(r"Week\s*(\d+)", p, flags=re.I)
        r["week"] = int(w.group(1)) if w else None
        r["premier"] = bool(re.search(r"Premier League", p, flags=re.I))
        s = re.search(r"Premier League\s*(20\d\d\s*/\s*\d\d)", p, flags=re.I)
        if s and not season:
            season = s.group(1).replace(" ", "")
        time.sleep(0.5)
    results = [r for r in results if r["premier"] and r["week"]]
    return results, season


def read_table():
    """Standings: [(club, played, points)] in table order."""
    t = text_of(get(SITE + "/premier-league/standing"))
    rows = []
    for m in re.finditer(r"([A-Za-z][A-Za-z .'&\-]{2,70}?)\s+(\d{1,2})\s+(\d{1,2})\s+(\d{1,2})\s+(\d{1,2})"
                         r"\s+(\d{1,3})\s+(\d{1,3})\s+([+\-−]?\d{1,3})\s+(\d{1,3})(?!\d)", t):
        club = club_of(m.group(1))
        if not club or any(r[0] == club for r in rows):
            continue
        p, w, d, l = (int(m.group(i)) for i in (2, 3, 4, 5))
        pts = int(m.group(9))
        if w + d + l != p:
            print(f"[table] skipped odd row for {club}: {m.group(0)}")
            continue
        if pts != 3 * w + d:
            print(f"[table] note: {club} points {pts} != 3W+D (deduction?)")
        rows.append((club, p, pts))
    return rows


def write_week(week, season, results, table):
    season = season or "2026/27"
    lines = [
        "# Made automatically from cpl-cambodia.com - you can still edit and commit by hand.",
        f"TITLE: CPL {season}",
        f"SUBTITLE: Week {week} Results",
        f"SUBTITLE_KM: លទ្ធផលសប្តាហ៍ទី{str(week).translate(KHMER_DIGITS)}",
        "", "[results]",
    ] + [f"{r['home']} | {r['score']} | {r['away']}" for r in results] + [
        "", "[table]",
    ] + [f"{c} | {p} | {pts}" for c, p, pts in table]
    with open(WEEK_PATH, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def week_title():
    try:
        with open(WEEK_PATH, encoding="utf-8") as f:
            for line in f:
                if line.startswith("SUBTITLE:"):
                    return line.split(":", 1)[1].strip()
    except FileNotFoundError:
        pass
    return "Weekly Results"


# ---------- Telegram ----------

def tg(method, fields=None, files=None):
    token = os.environ["TELEGRAM_BOT_TOKEN"]
    url = f"https://api.telegram.org/bot{token}/{method}"
    fields = {k: (json.dumps(v) if isinstance(v, (dict, list)) else str(v))
              for k, v in (fields or {}).items()}
    if files:
        boundary = uuid.uuid4().hex
        body = b""
        for k, v in fields.items():
            body += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n").encode()
        for k, path in files.items():
            with open(path, "rb") as fh:
                data = fh.read()
            body += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"; "
                     f"filename=\"{os.path.basename(path)}\"\r\nContent-Type: video/mp4\r\n\r\n").encode()
            body += data + b"\r\n"
        body += f"--{boundary}--\r\n".encode()
        req = urllib.request.Request(url, data=body, headers={
            "Content-Type": f"multipart/form-data; boundary={boundary}", "User-Agent": UA})
    else:
        req = urllib.request.Request(url, data=urllib.parse.urlencode(fields).encode(),
                                     headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            res = json.loads(r.read())
    except urllib.error.HTTPError as e:
        res = json.loads(e.read() or b"{}")
    if not res.get("ok"):
        raise RuntimeError(f"{method}: {res.get('description', res)}")
    return res["result"]


def footer():
    try:
        with open(os.path.join(ROOT, "config.json"), encoding="utf-8") as f:
            s = json.load(f).get("settings", {})
        return " ".join(s.get("hashtags", [])), s.get("footer", "")
    except Exception:
        return "#JayaXI", ""


def handle_answers(state):
    """Read ✅/❌ taps from the admin and act on them."""
    admin = str(os.environ.get("TELEGRAM_ADMIN_ID", "")).strip()
    group = os.environ.get("TELEGRAM_CHAT_ID", "")
    updates = tg("getUpdates", {"offset": state["tg_offset"], "timeout": 0,
                                "allowed_updates": ["callback_query"]})
    for u in updates:
        state["tg_offset"] = u["update_id"] + 1
        cq = u.get("callback_query")
        if not cq:
            continue
        who = str(cq["from"]["id"])
        parts = (cq.get("data") or "").split(":")
        if len(parts) != 3 or parts[0] != "short":
            continue
        _, answer, pid = parts
        if who != admin:
            tg("answerCallbackQuery", {"callback_query_id": cq["id"], "text": "Only the admin can approve."})
            continue
        job = state["pending"].pop(pid, None)
        if not job:
            tg("answerCallbackQuery", {"callback_query_id": cq["id"], "text": "Already done."})
            continue
        if answer == "yes":
            tags, foot = footer()
            caption = f"🎬 {job['title']} – {job['subtitle']}\n\n#CPL {tags}\n\n{foot}".strip()
            tg("sendVideo", {"chat_id": group, "video": job["file_id"], "caption": caption,
                             "supports_streaming": "true"})
            note = "✅ Posted to the group. Save the video to upload it to YouTube Shorts."
        else:
            note = "❌ Skipped. Nothing was posted."
        tg("answerCallbackQuery", {"callback_query_id": cq["id"], "text": note[:180]})
        try:
            tg("editMessageCaption", {"chat_id": cq["message"]["chat"]["id"],
                                      "message_id": cq["message"]["message_id"],
                                      "caption": f"{job['subtitle']}\n\n{note}"})
        except Exception as e:
            print(f"[telegram] couldn't edit message: {e}")
        print(f"[approval] {job['subtitle']}: {answer}")
    # forget questions nobody answered for 7 days
    for pid in [p for p, j in state["pending"].items() if time.time() - j["at"] > 7 * 86400]:
        state["pending"].pop(pid)


# ---------- commands ----------

def plan():
    state = load_state()
    event = os.environ.get("GITHUB_EVENT_NAME", "workflow_dispatch")
    build = "no"
    try:
        handle_answers(state)
    except Exception as e:
        print(f"[approval] {e}")

    if event == "push":
        build = "yes"                                   # you edited week.txt by hand
        print("week.txt was edited by hand -> making that video")
    elif event == "workflow_dispatch" or time.time() - state["last_fetch"] > FETCH_EVERY_HOURS * 3600:
        state["last_fetch"] = int(time.time())
        try:
            results, season = read_results()
            weeks = sorted({r["week"] for r in results}, reverse=True)
            print(f"[site] {len(results)} Premier League results, weeks {weeks}")
            done = [w for w in weeks if sum(r["week"] == w for r in results) >= MATCHES_PER_WEEK]
            latest = done[0] if done else None
            if latest and (latest > state["last_week_done"] or event == "workflow_dispatch"):
                table = read_table()
                if len(table) < len(CLUBS):
                    print(f"[site] standings incomplete ({len(table)} clubs) -> try later")
                else:
                    write_week(latest, season, [r for r in results if r["week"] == latest], table)
                    state["building_week"] = latest
                    build = "yes"
                    print(f"[site] week {latest} complete -> making the video")
            else:
                print(f"[site] nothing new (last done: week {state['last_week_done']})")
        except Exception as e:
            print(f"[site] couldn't read cpl-cambodia.com: {e}")
    else:
        print("[site] checked recently, skipping")
    save_state(state)
    set_output("build", build)


def send():
    state = load_state()
    admin = os.environ.get("TELEGRAM_ADMIN_ID", "").strip()
    if not admin:
        sys.exit("Add the TELEGRAM_ADMIN_ID secret (your own Telegram id) to get the Yes/No question.")
    with open(WEEK_PATH, encoding="utf-8") as f:
        title = next((l.split(":", 1)[1].strip() for l in f if l.startswith("TITLE:")), "CPL")
    subtitle = week_title()
    pid = uuid.uuid4().hex[:8]
    msg = tg("sendVideo", {
        "chat_id": admin,
        "caption": f"🎬 {title} – {subtitle}\n\nPost this to the Jaya XI group?",
        "supports_streaming": "true",
        "reply_markup": {"inline_keyboard": [[
            {"text": "✅ Yes", "callback_data": f"short:yes:{pid}"},
            {"text": "❌ No", "callback_data": f"short:no:{pid}"}]]},
    }, files={"video": VIDEO_PATH})
    state["pending"][pid] = {"file_id": msg["video"]["file_id"], "title": title,
                             "subtitle": subtitle, "at": int(time.time())}
    if state.pop("building_week", None):
        state["last_week_done"] = max(state["last_week_done"],
                                      int(re.search(r"\d+", subtitle).group()) if re.search(r"\d+", subtitle) else 0)
    save_state(state)
    print(f"Sent to admin for approval: {subtitle}")


if __name__ == "__main__":
    {"plan": plan, "send": send}.get(sys.argv[1] if len(sys.argv) > 1 else "plan", plan)()
