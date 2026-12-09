"""
Cambodian football news bot for a Telegram channel.

Reads RSS/Atom feeds (Google News, club & player Instagram via RSS.app,
YouTube channels), skips anything already posted, and posts new items to
your Telegram channel as a short headline + source + link.

Uses only the Python standard library, so there is nothing to install.

Environment variables (set as GitHub Actions secrets):
  TELEGRAM_BOT_TOKEN   token from @BotFather
  TELEGRAM_CHAT_ID     your channel, e.g. @my_cpl_channel
                       (or your own user id while testing / reviewing)
"""

import email.utils
import html
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(HERE, "config.json")
SEEN_PATH = os.path.join(HERE, "seen.json")

ATOM = "{http://www.w3.org/2005/Atom}"
MEDIA = "{http://search.yahoo.com/mrss/}"
UA = "Mozilla/5.0 (compatible; CPLNewsBot/1.0)"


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
        return email.utils.parsedate_to_datetime(text)          # RSS
    except (TypeError, ValueError):
        pass
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))  # Atom
    except ValueError:
        return None


def strip_tags(text):
    return re.sub(r"<[^>]+>", " ", text or "").strip()


# ---------- feed parsing ----------

def parse_feed(raw, feed):
    """Return a list of dicts: id, title, link, source, date."""
    root = ET.fromstring(raw)
    items = []

    # RSS 2.0
    for it in root.iter("item"):
        title = strip_tags(it.findtext("title", ""))
        link = (it.findtext("link") or "").strip()
        guid = (it.findtext("guid") or link).strip()
        source = it.findtext("source") or feed.get("label", "")
        items.append({
            "id": guid or link or title,
            "title": title,
            "link": link,
            "source": source.strip(),
            "date": parse_date(it.findtext("pubDate")),
        })

    # Atom (YouTube channel feeds)
    for en in root.iter(ATOM + "entry"):
        link_el = en.find(ATOM + "link")
        link = link_el.get("href") if link_el is not None else ""
        items.append({
            "id": (en.findtext(ATOM + "id") or link).strip(),
            "title": strip_tags(en.findtext(ATOM + "title", "")),
            "link": link,
            "source": feed.get("label", ""),
            "date": parse_date(en.findtext(ATOM + "published")
                               or en.findtext(ATOM + "updated")),
        })
    return items


def matches(item, feed):
    """Optional keyword filter per feed (any keyword, case-insensitive)."""
    words = feed.get("keywords")
    if not words:
        return True
    text = item["title"].lower()
    return any(w.lower() in text for w in words)


# ---------- Telegram ----------

def format_post(item, feed, settings=None):
    settings = settings or {}
    emoji = feed.get("emoji", "⚽")
    title = html.escape(item["title"])
    source = html.escape(item["source"] or feed.get("label", ""))
    link = html.escape(item["link"], quote=True)
    tags = " ".join(settings.get("hashtags", []) + feed.get("hashtags", []))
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


def send_telegram(token, chat_id, text):
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    data = urllib.parse.urlencode({
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": "false",
    }).encode()
    req = urllib.request.Request(url, data=data, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as r:
        res = json.loads(r.read())
    if not res.get("ok"):
        raise RuntimeError(res)


# ---------- main ----------

def main():
    dry_run = "--dry-run" in sys.argv
    cfg = load_json(CONFIG_PATH, {})
    settings = cfg.get("settings", {})
    max_posts = int(settings.get("max_posts_per_run", 5))
    max_age = timedelta(hours=int(settings.get("max_age_hours", 36)))
    delay = float(settings.get("seconds_between_posts", 4))

    token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "")
    if not dry_run and not (token and chat_id):
        sys.exit("Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID (or use --dry-run).")

    seen = load_json(SEEN_PATH, [])
    seen_set = set(seen)
    now = datetime.now(timezone.utc)
    new_items = []

    for feed in cfg.get("feeds", []):
        if not feed.get("enabled", True):
            continue
        try:
            items = parse_feed(fetch(feed["url"]), feed)
        except Exception as e:  # one bad feed shouldn't stop the others
            print(f"[skip] {feed.get('label')}: {e}")
            continue
        for it in items:
            if not it["link"] or it["id"] in seen_set or not matches(it, feed):
                continue
            if it["date"] and now - it["date"] > max_age:
                seen_set.add(it["id"]); seen.append(it["id"])  # too old, never post
                continue
            new_items.append((it, feed))

    # Oldest first, so the channel reads in order
    new_items.sort(key=lambda p: p[0]["date"] or now)

    # Skip duplicate headlines that several outlets carried
    posted_titles = set()
    count = 0
    for it, feed in new_items:
        key = re.sub(r"\W+", "", it["title"].lower())[:60]
        seen_set.add(it["id"]); seen.append(it["id"])
        if key in posted_titles:
            continue
        if count >= max_posts:
            # leave the rest for the next run
            seen.remove(it["id"]); seen_set.discard(it["id"])
            continue
        text = format_post(it, feed, settings)
        if dry_run:
            print("-" * 40 + "\n" + text)
        else:
            try:
                send_telegram(token, chat_id, text)
            except Exception as e:
                print(f"[telegram error] {e}")
                seen.remove(it["id"]); seen_set.discard(it["id"])
                continue
            time.sleep(delay)
        posted_titles.add(key)
        count += 1

    if not dry_run:
        save_json(SEEN_PATH, seen[-3000:])  # keep the file small
    print(f"Done. Posted {count} item(s).")


if __name__ == "__main__":
    main()
