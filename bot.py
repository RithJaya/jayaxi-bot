"""
Jaya XI - Cambodian football news bot for a Telegram group with topics.

Reads RSS/Atom feeds (Google News, club & official Instagram/Facebook pages
via RSS.app, YouTube channels), skips anything already posted or not real
news, and posts each new item into the right club topic of your group
(or # General when no club is mentioned).

Uses only the Python standard library, so there is nothing to install.

Environment variables (GitHub Actions secrets):
  TELEGRAM_BOT_TOKEN   token from @BotFather
  TELEGRAM_CHAT_ID     your group or channel, e.g. @kpltalk
"""

import email.utils
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

import news_extract
import summarize
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(HERE, "config.json")
SEEN_PATH = os.path.join(HERE, "seen.json")
STATE_PATH = os.path.join(HERE, "news_state.json")

ATOM = "{http://www.w3.org/2005/Atom}"
UA = "Mozilla/5.0 (compatible; JayaXIBot/2.0)"


# ---------- helpers ----------

def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def save_json(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


def parse_date(text):
    if not text:
        return None
    text = text.strip()
    try:
        d = email.utils.parsedate_to_datetime(text)             # RSS
    except (TypeError, ValueError):
        try:
            d = datetime.fromisoformat(text.replace("Z", "+00:00"))  # Atom
        except ValueError:
            return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def strip_tags(text):
    text = re.sub(r"<[^>]+>", " ", text or "")
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def shorten(text, limit):
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def title_key(title):
    # Google News adds " - Source" at the end; drop it so the same story
    # from two outlets counts as one.
    t = re.sub(r"\s+-\s+[^-]{2,40}$", "", title)
    return re.sub(r"\W+", "", t.lower())[:60]


# ---------- feed parsing ----------

def parse_feed(raw, feed):
    """Return a list of dicts: id, title, link, source, date."""
    root = ET.fromstring(raw)
    items = []

    for it in root.iter("item"):                       # RSS 2.0
        title = strip_tags(it.findtext("title", ""))
        if not title:                                  # Instagram posts with no title
            title = strip_tags(it.findtext("description", ""))
        link = (it.findtext("link") or "").strip()
        src_el = it.find("source")
        items.append({
            "id": (it.findtext("guid") or link or title).strip(),
            "title": title,
            "link": link,
            "source": (src_el.text if src_el is not None and src_el.text else "").strip(),
            "source_url": src_el.get("url", "") if src_el is not None else "",
            "date": parse_date(it.findtext("pubDate")),
        })

    for en in root.iter(ATOM + "entry"):               # Atom (YouTube)
        link_el = en.find(ATOM + "link")
        link = link_el.get("href") if link_el is not None else ""
        items.append({
            "id": (en.findtext(ATOM + "id") or link).strip(),
            "title": strip_tags(en.findtext(ATOM + "title", "")),
            "link": link,
            "source": "",
            "source_url": "",
            "date": parse_date(en.findtext(ATOM + "published")
                               or en.findtext(ATOM + "updated")),
        })
    return items


# ---------- filtering & routing ----------

def contains_any(text, words):
    """Whole-word match for Latin words (so "Visakha" won't match
    "Visakhapatnam"); plain match for Khmer, which has no spaces."""
    text = text.lower()
    for w in words:
        w = w.lower()
        if w.isascii():
            if re.search(r"(?<![a-z0-9])" + re.escape(w) + r"(?![a-z0-9])", text):
                return True
        elif w in text:
            return True
    return False


def is_blocked(item, settings):
    """True for pages that are not news: stats sites, betting, tables..."""
    where = " ".join([item["link"], item["source"], item["source_url"]]).lower()
    if any(d.lower() in where for d in settings.get("block_sources", [])):
        return True
    if item.get("telegram"):    # clubs' own posts: only drop betting spam, keep match-day posts
        return contains_any(item["text"][:300], settings.get("telegram_block_words",
                                                             ["odds", "betting", "casino", "ភ្នាល់"]))
    return contains_any(item["title"], settings.get("block_words", []))


def passes_feed_filter(item, feed):
    """Optional per-feed keyword check (e.g. must mention Cambodia)."""
    words = feed.get("must_mention")
    return True if not words else contains_any(item["title"], words)


def find_topic(item, feed, topics):
    """Return the topic key for this item, or None for # General."""
    if feed.get("topic"):
        return feed["topic"]
    title = item["title"].lower()
    best, best_pos = None, None
    for key, t in topics.items():
        for word in t.get("keywords", []):
            w = word.lower()
            if w.isascii():
                m = re.search(r"(?<![a-z0-9])" + re.escape(w) + r"(?![a-z0-9])", title)
                pos = m.start() if m else -1
            else:
                pos = title.find(w)
            if pos != -1 and (best_pos is None or pos < best_pos):
                best, best_pos = key, pos   # the club named first wins
    return best


# ---------- Telegram ----------

def format_post(item, feed, settings, topic):
    emoji = feed.get("emoji", "⚽")
    limit = 300 if feed.get("type") == "social" else 200
    raw_title = item["title"]
    if item["source"] and raw_title.endswith(" - " + item["source"]):
        raw_title = raw_title[: -len(item["source"]) - 3]   # source is shown below
    title = html.escape(shorten(raw_title, limit))
    source = html.escape(item["source"] or feed.get("label", ""))
    link = html.escape(item["link"], quote=True)
    tags = list(settings.get("hashtags", []))
    if topic and topic.get("hashtag"):
        tags.append(topic["hashtag"])
    tags += feed.get("hashtags", [])
    tags = " ".join(dict.fromkeys(tags))               # no duplicates, keep order
    footer = html.escape(settings.get("footer", ""))

    lines = [f"{emoji} <b>{title}</b>"]
    if source:
        lines.append(f"📰 {source}")
    lines.append(f'🔗 <a href="{link}">Read more / មើលបន្ថែម</a>')
    if tags:
        lines.append(tags)
    if footer:
        lines.append(footer)
    return "\n\n".join(lines)


def send_telegram(token, chat_id, text, thread_id=None):
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    fields = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": "false",
    }
    if thread_id:
        fields["message_thread_id"] = str(thread_id)
    req = urllib.request.Request(url, data=urllib.parse.urlencode(fields).encode(),
                                 headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            res = json.loads(r.read())
    except urllib.error.HTTPError as e:
        res = json.loads(e.read() or b"{}")
    if not res.get("ok"):
        raise RuntimeError(res.get("description", res))


def format_summary_post(item, feed, settings, topic, summary):
    """Khmer headline + key points + source link."""
    source = html.escape(item["source"] or feed.get("label", ""))
    link = html.escape(item["link"], quote=True)
    tags = list(settings.get("hashtags", []))
    if topic and topic.get("hashtag"):
        tags.append(topic["hashtag"])
    tags += feed.get("hashtags", [])
    tags = " ".join(dict.fromkeys(tags))
    footer = html.escape(settings.get("footer", ""))
    emoji = feed.get("emoji", "⚽")

    lines = [f"{emoji} <b>{html.escape(summary['headline_km'])}</b>", ""]
    lines += [f"▪️ {html.escape(p)}" for p in summary["points_km"]]
    if item.get("telegram"):
        lines += ["", f"📢 ប្រភព៖ {source} · <a href=\"{link}\">មើល post ដើម</a>"]
    else:
        lines += ["", f"📰 ប្រភព៖ {source} · <a href=\"{link}\">អានអត្ថបទពេញ</a>"]
    if tags:
        lines += ["", tags]
    if footer:
        lines += ["", footer]
    return "\n".join(lines)


# ---------- news sources that are web pages (no RSS) ----------

def page_items(feed, state, seen_set):
    """New article links on a listing page. The first time a page is read, only its
    newest few articles count as new, so the group isn't flooded with old news."""
    links = news_extract.list_page_links(feed["url"], feed["link_pattern"])
    items = [{"id": link, "title": text, "link": link, "source": feed.get("source", feed.get("label", "")),
              "source_url": feed["url"], "date": None, "page": True} for link, text in links]
    label = feed.get("label", feed["url"])
    if label not in state.setdefault("started", []):
        state["started"].append(label)
        keep = int(feed.get("first_run_posts", 2))
        for it in items[keep:]:
            seen_set.add(it["id"])
        items = items[:keep]
        print(f"[page] {label}: first run, {len(links)} links, keeping newest {keep}")
    return items


def telegram_items(feed):
    """Posts of a PUBLIC Telegram channel, read from its web preview t.me/s/<name>.
    Free, and the bot does not have to join the channel."""
    name = feed["channel"].strip().lstrip("@")
    name = re.sub(r"^(https?://)?(t\.me|telegram\.me)/(s/)?", "", name).split("/")[0].split("?")[0]
    page, _ = news_extract.get(f"https://t.me/s/{name}")
    title = news_extract.meta(page, "og:title") or name
    items = []
    for block in page.split('data-post="')[1:]:
        post = block.split('"', 1)[0]                     # e.g. "channelname/123"
        txt = re.search(r'class="tgme_widget_message_text[^"]*"[^>]*>(.*?)</div>', block, flags=re.S)
        text = news_extract.clean(re.sub(r"<br\s*/?>", "\n", txt.group(1))) if txt else ""
        when = re.search(r'<time[^>]*datetime="([^"]+)"', block)
        if not text.strip():
            continue                                      # photo-only post: nothing to tell
        items.append({"id": f"tg:{post}", "title": shorten(text.replace("\n", " "), 120),
                      "link": f"https://t.me/{post}", "source": f"Telegram · {title}",
                      "source_url": f"https://t.me/{name}", "text": text[:4000],
                      "date": parse_iso(when.group(1)) if when else None, "telegram": True})
    return items


# ---------- Google Sheet (the owner edits sources there, no code changes) ----------

def sheet_rows(sheet_id, tab):
    """Rows of one tab of a Google Sheet shared as 'Anyone with the link: Viewer'."""
    import csv, io, urllib.parse
    url = (f"https://docs.google.com/spreadsheets/d/{sheet_id}/gviz/tq?tqx=out:csv&headers=1"
           f"&sheet={urllib.parse.quote(tab)}")
    raw = fetch(url)
    text = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else raw
    if text.lstrip().startswith("<"):
        raise RuntimeError("sheet is not shared as 'Anyone with the link' (got a sign-in page)")
    rows = list(csv.reader(io.StringIO(text)))
    if not rows:
        return []
    head = [h.strip() for h in rows[0]]
    return [dict(zip(head, [c.strip() for c in r])) for r in rows[1:]]


def club_topic(club, topics):
    for key, t in topics.items():
        if club and contains_any(club, [w for w in [t.get("name", "")] + t.get("keywords", []) if w]):
            return key
    return None


def apply_sheet(cfg):
    """Read the owner's Google Sheet: ON/OFF for news sources, and the Telegram channels."""
    sh = cfg.get("sheet", {})
    sid = sh.get("id")
    if not sid:
        return
    topics = cfg.get("topics", {})
    try:                                                   # tab 1: switch sources ON/OFF
        for row in sheet_rows(sid, sh.get("sources_tab", "ប្រភពព័ត៌មាន")):
            name, status = row.get("ប្រភព", ""), row.get("ស្ថានភាព", "").upper()
            for feed in cfg.get("feeds", []):
                if name and feed.get("label", "").lower() == name.lower() and status in ("ON", "OFF"):
                    feed["enabled"] = status == "ON"
    except Exception as e:
        print(f"[sheet] sources tab not read ({e}); using config.json")
    try:                                                   # tab 3: Telegram channels
        rows = sheet_rows(sid, sh.get("telegram_tab", "Telegram ក្លឹប និងកីឡាករ"))
    except Exception as e:
        print(f"[sheet] Telegram tab not read ({e}); using config.json")
        return
    have = {f.get("channel", "").lower().rstrip("/") for f in cfg.get("feeds", [])}
    added = 0
    for row in rows:
        link = row.get("Telegram", "")
        m = re.search(r"(?:t\.me|telegram\.me)/(?:s/)?([A-Za-z0-9_]{4,})", link) or \
            re.fullmatch(r"@?([A-Za-z0-9_]{4,})", link)
        if not m:
            continue
        chan = f"https://t.me/{m.group(1)}"
        if chan.lower() in have or row.get("ស្ថានភាព", "").upper() == "OFF":
            continue
        have.add(chan.lower())
        role = row.get("តួនាទី", "")
        person = any(w in role for w in ("កីឡាករ", "គ្រូបង្វឹក"))
        cfg.setdefault("feeds", []).append({
            "label": f"{row.get('ឈ្មោះ') or m.group(1)} (Telegram)", "type": "telegram",
            "channel": chan, "topic": club_topic(row.get("ក្លឹប", ""), topics),
            "emoji": "👤" if person else "📢", "hashtags": [], "enabled": True})
        added += 1
    print(f"[sheet] {added} Telegram channel(s) from the Google Sheet")


def parse_iso(text):
    try:
        d = datetime.fromisoformat((text or "").replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


# ---------- main ----------

def main():
    dry_run = "--dry-run" in sys.argv
    cfg = load_json(CONFIG_PATH, {})
    apply_sheet(cfg)
    settings = cfg.get("settings", {})
    topics = cfg.get("topics", {})
    sum_cfg = cfg.get("summary", {})
    max_posts = int(settings.get("max_posts_per_run", 8))
    max_age = timedelta(hours=int(settings.get("max_age_hours", 36)))
    delay = float(settings.get("seconds_between_posts", 4))

    token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "")
    gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not dry_run and not (token and chat_id):
        sys.exit("Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID (or use --dry-run).")
    use_summary = sum_cfg.get("enabled", True) and bool(gemini_key)
    if sum_cfg.get("enabled", True) and not gemini_key:
        print("[summary] no GEMINI_API_KEY secret -> posting headlines only")

    seen = load_json(SEEN_PATH, [])
    seen_set = set(seen)
    state = load_json(STATE_PATH, {})
    now = datetime.now(timezone.utc)
    candidates = []

    def mark_seen(item_id):
        if item_id not in seen_set:
            seen_set.add(item_id)
            seen.append(item_id)

    for feed in cfg.get("feeds", []):
        if not feed.get("enabled", True) or "PASTE" in feed.get("url", ""):
            continue
        try:
            if feed.get("type") == "telegram":
                items = telegram_items(feed)
            elif feed.get("type") == "page":
                before = set(seen_set)
                items = page_items(feed, state, seen_set)
                for new_id in seen_set - before:        # first-run links count as seen
                    seen.append(new_id)
            else:
                items = parse_feed(fetch(feed["url"]), feed)
        except Exception as e:  # one bad feed shouldn't stop the others
            print(f"[skip feed] {feed.get('label')}: {e}")
            continue
        for it in items:
            if not it["link"] or it["id"] in seen_set:
                continue
            if it["date"] and now - it["date"] > max_age:
                mark_seen(it["id"])                     # too old, never post
                continue
            if it["title"] and (is_blocked(it, settings) or not passes_feed_filter(it, feed)):
                mark_seen(it["id"])
                print(f"[filtered] {it['title'][:80]}")
                continue
            candidates.append((it, feed))

    # social posts first, then official/direct pages, then the rest oldest first
    candidates.sort(key=lambda p: (p[1].get("type") != "social", p[1].get("type") != "page",
                                   p[0]["date"] or now))

    # ---- pick this run's stories and read the full articles ----
    chosen, keys = [], set()
    for it, feed in candidates:
        if len(chosen) >= max_posts:
            break
        key = title_key(it["title"]) if it["title"] else it["id"]
        if key in keys:
            mark_seen(it["id"])                         # same story, other outlet
            continue
        if use_summary and it.get("telegram"):
            if len(it["text"]) < 40:
                mark_seen(it["id"])                     # a few words only: nothing to tell
                continue
        elif use_summary and feed.get("type") != "social":
            link = it["link"]
            if "news.google.com" in link:
                real = news_extract.resolve_google_news(link)
                if not real:
                    print(f"[no link] couldn't open Google News link: {it['title'][:70]}")
                    mark_seen(it["id"])
                    continue
                link = real
            try:
                art = news_extract.read_article(link)
            except Exception as e:
                print(f"[no text] {link[:80]}: {str(e)[:60]}")
                mark_seen(it["id"])
                continue
            d = parse_iso(art["date"])
            if d and now - d > max_age:
                mark_seen(it["id"])
                continue
            if len(art["text"]) < 250:
                print(f"[no text] too short: {link[:80]}")
                mark_seen(it["id"])
                continue
            it["link"] = art["url"] or link
            if art["title"] and (it.get("page") or len(it["title"]) < 15):
                it["title"] = art["title"]               # the page's own headline beats link text
            if is_blocked(it, settings):
                print(f"[filtered] {it['title'][:80]}")
                mark_seen(it["id"])
                continue
            if not it["source"]:
                it["source"] = re.sub(r"^www\.", "", urllib.parse.urlparse(it["link"]).netloc)
            it["text"] = art["text"]
            key = title_key(it["title"]) if it["title"] else it["id"]
            if key in keys:
                mark_seen(it["id"])
                continue
        keys.add(key)
        chosen.append((it, feed))

    # ---- Khmer summaries: one request for the whole run ----
    summaries = {}
    to_sum = [(it, feed) for it, feed in chosen if it.get("text")]
    if use_summary and to_sum:
        try:
            out = summarize.summarize(
                [{"title": re.sub(r"\s+-\s+[^-]{2,40}$", "", it["title"]), "text": it["text"],
                  "source": it["source"]} for it, _ in to_sum],
                gemini_key, sum_cfg.get("model"), clubs=list(topics),
                names_km="; ".join([f"{t.get('name_official', t.get('name'))} = {t['name_km']}"
                                    for t in topics.values() if t.get("name_km")] +
                                   [f"{en} = {km}" for en, km in cfg.get("live", {}).get("team_names_km", {}).items()
                                    if not en.endswith(" FC")] +
                                   ["Cambodian Premier League = លីគកំពូលកម្ពុជា", "Cambodian League 2 = កម្ពុជាលីគ២"]))
            for (it, _), s in zip(to_sum, out):
                summaries[it["id"]] = s
        except Exception as e:
            print(f"[summary] failed, will try these again next run: {e}")
            chosen = [(it, f) for it, f in chosen if not it.get("text")]   # keep them unseen

    count = 0
    for it, feed in chosen:
        s = summaries.get(it["id"])
        if it.get("text"):
            if not s or not s["points_km"] or not s["headline_km"]:
                print(f"[summary] none for: {it['title'][:70]} (retry next run)")
                continue
            if not s["relevant"]:
                print(f"[not football/Cambodia] {it['title'][:80]}")
                mark_seen(it["id"])
                continue

        topic_key = find_topic(it, feed, topics)
        if not topic_key and s and s.get("club") in topics:
            topic_key = s["club"]
        topic = topics.get(topic_key) if topic_key else None
        thread_id = topic.get("thread_id") if topic else None
        where = topic.get("name", topic_key) if topic else "General"
        text = format_summary_post(it, feed, settings, topic, s) if s else format_post(it, feed, settings, topic)

        if dry_run:
            print("-" * 40 + f"\n[→ {where}]\n{text}")
        else:
            try:
                send_telegram(token, chat_id, text, thread_id)
            except Exception as e:
                msg = str(e)
                print(f"[telegram error] {where}: {msg}")
                if thread_id and "thread" in msg.lower():
                    # wrong topic id: fall back to General instead of losing it
                    try:
                        send_telegram(token, chat_id, text)
                        where += " (fallback: General)"
                    except Exception as e2:
                        print(f"[telegram error] General: {e2}")
                        continue
                else:
                    continue
            time.sleep(delay)
        print(f"[posted → {where}] {it['title'][:80]}")
        mark_seen(it["id"])
        count += 1

    if not dry_run:
        save_json(SEEN_PATH, seen[-4000:])               # keep the file small
        save_json(STATE_PATH, state)
    print(f"Done. Posted {count} item(s).")


if __name__ == "__main__":
    main()
