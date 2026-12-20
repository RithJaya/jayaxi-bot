"""
Jaya XI - Khmer news summaries with Google Gemini (free API key from aistudio.google.com).

summarize(articles, api_key, model) -> list of dicts, one per article:
    {"relevant": bool, "headline_km": str, "points_km": [str, ...], "club": str|None}

All articles of one bot run go in ONE request, to stay well inside the free limits.
"""

import json
import re
import urllib.error
import urllib.request

API = "https://generativelanguage.googleapis.com/v1beta"
FALLBACK_MODELS = ["gemini-flash-lite-latest", "gemini-flash-latest"]

PROMPT = """You write short Khmer news summaries for "Jaya XI", a Telegram group for fans of Cambodian football.

For EACH article below, decide and write:
- "relevant": true only if the article is mainly about football (soccer) connected to Cambodia:
  Cambodian Premier League (CPL), Cambodian League 2, Hun Sen Cup, Cambodia's national teams,
  Cambodian clubs, players, coaches or referees, Cambodian clubs in AFC/ASEAN competitions,
  or the football federation (FFC). Other sports, betting, odds, predictions, live-stream pages,
  or articles that only mention Cambodia in passing -> false.
- "headline_km": a clear Khmer headline (max 18 words).
- "points_km": bullet points in Khmer with the key facts: score and scorers, who,
  what happened, what it means (standings, next match), important quotes in your own words.
  News article: 3 or 4 points. Short social post (SOURCE starts with "Telegram"): write it as a
  lively little story for fans in 1 to 3 points - never pad it with facts that are not there.
  Club or player posts about matches, training, signings, tickets, fans or awards count as relevant.
  Each point max 30 words. Write it in your OWN words - never copy whole sentences, never
  translate the article line by line. Use ONLY facts in the article; never guess or add anything.
  Keep names of players and clubs the way Cambodian fans know them (Latin script is fine).
  When you write a club or league name in Khmer, use EXACTLY these official CPL spellings:
  {names_km}
  Use Western digits for scores and dates.
- "club": the ONE club the article is mostly about, from this list, or null:
  {clubs}

Return ONLY a JSON array with one object per article, in the same order, each with the keys
"i", "relevant", "headline_km", "points_km", "club".

ARTICLES:
{articles}"""


def _post(url, body, api_key):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={
        "Content-Type": "application/json", "x-goog-api-key": api_key})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read())


def _pick_model(api_key):
    """Newest available Flash model if the configured name stopped existing."""
    req = urllib.request.Request(f"{API}/models?pageSize=200", headers={"x-goog-api-key": api_key})
    with urllib.request.urlopen(req, timeout=30) as r:
        models = json.loads(r.read()).get("models", [])
    names = [m["name"].split("/")[-1] for m in models
             if "generateContent" in m.get("supportedGenerationMethods", [])
             and "flash" in m["name"] and not re.search(r"image|tts|audio|live|exp|preview", m["name"])]
    names.sort(key=lambda n: ("lite" not in n, n), reverse=False)
    return names[0] if names else None


def _generate_json(prompt, api_key, model, tag="summary"):
    """Call Gemini (with the usual model fall-backs) and return the parsed JSON reply."""
    body = {"contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.3, "responseMimeType": "application/json"}}
    tried = []
    for m in [model] + FALLBACK_MODELS + ["__auto__"]:
        if not m or m in tried:
            continue
        if m == "__auto__":
            try:
                m = _pick_model(api_key)
            except Exception as e:
                print(f"[{tag}] model list failed: {e}")
                m = None
            if not m or m in tried:
                break
        tried.append(m)
        try:
            res = _post(f"{API}/models/{m}:generateContent", body, api_key)
        except urllib.error.HTTPError as e:
            msg = e.read().decode("utf-8", "replace")[:300]
            print(f"[{tag}] {m}: HTTP {e.code} {msg}")
            if e.code in (404, 400) and "not found" in msg.lower():
                continue                        # model name retired -> try the next one
            raise RuntimeError(f"Gemini HTTP {e.code}")
        text = "".join(p.get("text", "") for c in res.get("candidates", [])
                       for p in c.get("content", {}).get("parts", []))
        text = re.sub(r"^```(?:json)?|```$", "", text.strip()).strip()
        print(f"[{tag}] used model {m}")
        return json.loads(text)
    raise RuntimeError("no Gemini model available")


def summarize(articles, api_key, model=None, clubs=(), names_km=""):
    blocks = []
    for i, a in enumerate(articles):
        blocks.append(f"--- ARTICLE {i} ---\nSOURCE: {a.get('source','')}\nTITLE: {a['title']}\n"
                      f"TEXT:\n{a['text'][:4500]}")
    prompt = PROMPT.replace("{names_km}", names_km or "-").replace("{clubs}", ", ".join(clubs)).replace("{articles}", "\n\n".join(blocks))
    data = _generate_json(prompt, api_key, model, tag="summary")
    if isinstance(data, dict):
        data = data.get("articles") or data.get("items") or [data]
    out = [None] * len(articles)
    for k, d in enumerate(data):
        idx = d.get("i", k) if isinstance(d.get("i", k), int) else k
        if 0 <= idx < len(out):
            pts = [str(p).strip(" •-") for p in (d.get("points_km") or []) if str(p).strip()]
            out[idx] = {"relevant": bool(d.get("relevant")),
                        "headline_km": str(d.get("headline_km") or "").strip(),
                        "points_km": pts[:4], "club": d.get("club")}
    print(f"[summary] {sum(1 for o in out if o)} of {len(articles)} summarized")
    return out


WEEKLY_PROMPT = """You write 2 to 4 short Khmer highlight sentences for a weekly Cambodian football
results post in the Telegram group "Jaya XI". You are given the week's results and the current
league standings as structured facts below - use ONLY these facts, never invent a number, a name,
a reason, or a streak that isn't directly shown in the data. Good things to mention if the data
supports them: who is top of the table and their record, any team unbeaten or winless so far,
a notable scoreline, a team's big move up or down if "before_pts"/"before_pos" is given.
Each sentence max 25 words, in Khmer, lively but factual. Keep club names EXACTLY as spelled here:
{names_km}

DATA ({league_name}):
{data}

Return ONLY a JSON array of strings, e.g. ["...", "..."]."""


def weekly_highlights(data, api_key, model=None, names_km="", league_name="CPL"):
    prompt = (WEEKLY_PROMPT.replace("{names_km}", names_km or "-")
              .replace("{league_name}", league_name)
              .replace("{data}", json.dumps(data, ensure_ascii=False)))
    out = _generate_json(prompt, api_key, model, tag="weekly")
    if isinstance(out, dict):
        out = out.get("highlights") or out.get("points") or []
    return [str(s).strip(" •-") for s in out if str(s).strip()][:4]
