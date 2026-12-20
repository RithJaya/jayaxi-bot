"""
Jaya XI - read news pages.

  list_page_links(url, pattern)  -> article links found on a listing page
  read_article(url)              -> {"url", "title", "text", "date"} from an article page
  resolve_google_news(url)       -> the publisher's real link behind a Google News link

Standard library only.
"""

import html
import json
import re
import urllib.parse
import urllib.request

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")


def get(url, data=None, headers=None, timeout=25):
    h = {"User-Agent": UA, "Accept-Language": "en,km;q=0.8"}
    h.update(headers or {})
    req = urllib.request.Request(url, data=data, headers=h)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace"), r.geturl()


def clean(fragment):
    t = re.sub(r"<(script|style|noscript|svg|form)\b.*?</\1>", " ", fragment, flags=re.S | re.I)
    t = re.sub(r"<br\s*/?>", "\n", t, flags=re.I)
    t = re.sub(r"<[^>]+>", " ", t)
    return re.sub(r"[ \t\r\f\v]+", " ", html.unescape(t)).strip()


def meta(page, name):
    for pat in (rf'<meta[^>]+(?:property|name)=["\']{name}["\'][^>]*content=["\']([^"\']*)',
                rf'<meta[^>]+content=["\']([^"\']*)["\'][^>]*(?:property|name)=["\']{name}["\']'):
        m = re.search(pat, page, flags=re.I)
        if m:
            return html.unescape(m.group(1)).strip()
    return ""


# ---------- listing pages ----------

def list_page_links(url, pattern):
    """[(link, anchor text)] in page order, links matching the regex pattern."""
    page, final = get(url)
    out, seen = [], set()
    for href, inner in re.findall(r'<a\b[^>]*href=["\']([^"\']+)["\'][^>]*>(.*?)</a>', page, flags=re.S | re.I):
        link = urllib.parse.urljoin(final, html.unescape(href)).split("#")[0]
        if not re.search(pattern, link) or link in seen:
            continue
        seen.add(link)
        out.append((link, clean(inner)))
    # some sites print the link outside an <a> (cards built by script); catch bare URLs too
    for link in re.findall(r'https?://[^\s"\'<>\\]+', page):
        link = link.split("#")[0]
        if re.search(pattern, link) and link not in seen:
            seen.add(link)
            out.append((link, ""))
    return out


# ---------- article pages ----------

def read_article(url):
    page, final = get(url)
    title = meta(page, "og:title") or ""
    if not title:
        h1 = re.search(r"<h1[^>]*>(.*?)</h1>", page, flags=re.S | re.I)
        title = clean(h1.group(1)) if h1 else ""
    date = meta(page, "article:published_time") or meta(page, "og:updated_time")
    desc = meta(page, "og:description") or meta(page, "description")

    body = page
    art = re.search(r"<article\b.*?</article>", page, flags=re.S | re.I)
    if art and len(clean(art.group(0))) > 400:
        body = art.group(0)
    paras = [clean(p) for p in re.findall(r"<p\b[^>]*>(.*?)</p>", body, flags=re.S | re.I)]
    paras = [p for p in paras if len(p) > 40 and not re.search(
        r"cookie|subscribe|all rights reserved|copyright|sign up|newsletter|follow us", p, flags=re.I)]
    text = "\n".join(dict.fromkeys(paras))
    if len(text) < 300:                       # pages without <p>: take the longest text block
        blocks = [clean(b) for b in re.findall(r"<div\b[^>]*>(.*?)</div>", body, flags=re.S | re.I)]
        blocks = [b for b in blocks if 300 < len(b) < 12000]
        if blocks:
            text = max(blocks, key=len)
    if len(text) < 300 and desc:
        text = (desc + "\n" + text).strip()
    return {"url": final, "title": title, "text": text[:6000], "date": date}


# ---------- Google News links ----------

def resolve_google_news(url):
    """Real publisher URL behind news.google.com/rss/articles/<id>, or None.
    Uses the same request Google's own redirect page makes (best effort)."""
    m = re.search(r"news\.google\.com/(?:rss/)?(?:articles|read)/([^?/]+)", url)
    if not m:
        return url
    gid = m.group(1)
    try:
        page, _ = get(f"https://news.google.com/rss/articles/{gid}?hl=en-US&gl=US&ceid=US:en")
        sg = re.search(r'data-n-a-sg="([^"]+)"', page)
        ts = re.search(r'data-n-a-ts="([^"]+)"', page)
        if not (sg and ts):
            page, _ = get(f"https://news.google.com/articles/{gid}")
            sg = re.search(r'data-n-a-sg="([^"]+)"', page)
            ts = re.search(r'data-n-a-ts="([^"]+)"', page)
        if not (sg and ts):
            return None
        inner = json.dumps(["garturlreq",
                            [["X", "X", ["X", "X"], None, None, 1, 1, "US:en", None, 1,
                              None, None, None, None, None, 0, 1], "X", "X", 1, [1, 1, 1], 1, 1, None, 0, 0, None, 0],
                            gid, int(ts.group(1)), sg.group(1)])
        payload = "f.req=" + urllib.parse.quote(json.dumps([[["Fbv4je", inner, None, "generic"]]]))
        resp, _ = get("https://news.google.com/_/DotsSplashUi/data/batchexecute?rpcids=Fbv4je",
                      data=payload.encode(),
                      headers={"Content-Type": "application/x-www-form-urlencoded;charset=UTF-8",
                               "Referer": "https://news.google.com/"})
        found = re.search(r'\[\\?"garturlres\\?",\\?"(https?://[^"\\]+)', resp)
        if found:
            return found.group(1)
        parts = resp.split("\n\n", 1)
        if len(parts) == 2:
            data = json.loads(parts[1])[:-2]
            return json.loads(data[0][2])[1]
    except Exception as e:
        print(f"[google link] {str(e)[:80]}")
    return None
