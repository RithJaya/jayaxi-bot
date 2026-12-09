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
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(HERE, "config.json")
SEEN_PATH = os.path.join(HERE, "seen.json")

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


# ---------- main ----------

def main():
    dry_run = "--dry-run" in sys.argv
    cfg = load_json(CONFIG_PATH, {})
    settings = cfg.get("settings", {})
    topics = cfg.get("topics", {})
    max_posts = int(settings.get("max_posts_per_run", 8))
    max_age = timedelta(hours=int(settings.get("max_age_hours", 36)))
    delay = float(settings.get("seconds_between_posts", 4))

    token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "")
    if not dry_run and not (token and chat_id):
        sys.exit("Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID (or use --dry-run).")

    seen = load_json(SEEN_PATH, [])
    seen_set = set(seen)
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
            if is_blocked(it, settings) or not passes_feed_filter(it, feed):
                mark_seen(it["id"])
                print(f"[filtered] {it['title'][:80]}")
                continue
            candidates.append((it, feed))

    # Social posts first (they're the freshest), then oldest news first
    candidates.sort(key=lambda p: (p[1].get("type") != "social", p[0]["date"] or now))

    posted_keys = set()
    count = 0
    for it, feed in candidates:
        key = title_key(it["title"])
        if key in posted_keys:                          # same story, other outlet
            mark_seen(it["id"])
            continue
        if count >= max_posts:
            break                                       # leave the rest for next run

        topic_key = find_topic(it, feed, topics)
        topic = topics.get(topic_key) if topic_key else None
        thread_id = topic.get("thread_id") if topic else None
        where = topic.get("name", topic_key) if topic else "General"
        text = format_post(it, feed, settings, topic)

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
        posted_keys.add(key)
        count += 1

    if not dry_run:
        save_json(SEEN_PATH, seen[-4000:])               # keep the file small
    print(f"Done. Posted {count} item(s).")


if __name__ == "__main__":
    main()
