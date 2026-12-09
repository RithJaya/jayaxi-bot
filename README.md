# Jaya XI (ជ័យ XI) – Cambodian Football News Bot (free)

Posts new Cambodian football news to your Telegram channel every 2 hours.
Runs for free on GitHub Actions, with no server and no monthly bill.

**What it follows**
- Google News in English and Khmer (CPL, the national team, Cambodian players abroad, ASEAN/AFC news)
- Club and player Instagram accounts, through free RSS.app feeds
- YouTube channels (clubs, the league, the federation)

Each post shows the headline, the source and a link. The bot never copies the full article, so writers get credit and your channel stays safe.

---

## Setup (about 15 minutes)

### 1. Create the bot
1. In Telegram, open **@BotFather**, send `/newbot` and follow the steps.
2. Copy the **token** it gives you. It looks like `123456:ABC-xyz...`.
3. Open your channel, go to **Administrators**, add your bot, and allow **Post messages**.

### 2. Put the code on GitHub
1. Create a free account at github.com, then a **new repository**. Make it **Public**, because public repos get unlimited free Actions minutes.
2. Upload every file from this folder, including the `.github` folder.

### 3. Add your secrets
In the repo, go to **Settings → Secrets and variables → Actions → New repository secret** and add:

| Name | Value |
|---|---|
| `TELEGRAM_BOT_TOKEN` | the token from BotFather |
| `TELEGRAM_CHAT_ID` | your channel username, e.g. `@cpl_news_kh` |

Secrets stay hidden even in a public repo.

### 4. Test it
Go to the **Actions** tab → **Post Cambodian football news** → **Run workflow**.
Check your channel. After that it runs by itself every 2 hours.

> Want to review posts before they go live? Set `TELEGRAM_CHAT_ID` to your
> **own** user id (get it from @userinfobot) and send the bot `/start` once.
> Posts then come to you privately, and you forward the good ones.

---

## Adding Instagram accounts (clubs and players)

Instagram has no free official API for following other accounts, so use **RSS.app**:
1. Go to rss.app → **Instagram RSS Feed** and paste a profile URL, e.g. `https://www.instagram.com/<club>/`.
2. Copy the feed URL it makes.
3. In `config.json`, paste it into one of the Instagram entries and set `"enabled": true`.

RSS.app's free plan covers only a few feeds. Start with your top 2–3 clubs or players.

## Adding YouTube channels
Every YouTube channel has a free feed:
`https://www.youtube.com/feeds/videos.xml?channel_id=CHANNEL_ID`
To find a channel's ID, open the channel, then **About → Share → Copy channel ID**.

## Settings (`config.json`)
- `max_posts_per_run`: how many posts at most every 2 hours (default 5)
- `max_age_hours`: skip news older than this (default 36)
- `keywords`: only post items whose headline contains one of these words
- `hashtags` / `emoji`: added to every post from that feed
- To change how often it runs, edit the `cron` line in `.github/workflows/post-news.yml`.
  `0 */2 * * *` means every 2 hours, and `0 */4 * * *` means every 4 hours.

## Test on your computer (optional)
```
python bot.py --dry-run
```
This prints what it would post without sending anything.

---

## Club topics (group with topics)
Each club has a `thread_id` in `config.json` → `topics`. To find it, right-click a topic in Telegram → **Copy link**.
The link looks like `https://t.me/kpltalk/15` — the last number (`15`) is the `thread_id`.
News that mentions no club goes to **# General**. A wrong id also falls back to General, so nothing is lost.

## Instagram / Facebook pages of clubs
In `config.json`, every club has an `(Instagram)` entry. Make a feed on rss.app (Instagram **or** Facebook page),
paste its URL over `PASTE_RSS_APP_FEED_URL_HERE`, and those posts go straight into that club's topic.

## Weekly YouTube Short
1. Open `shorts/week.txt` on GitHub, click ✏️, type this week's results and table, then **Commit changes**.
2. The **Make YouTube Short** workflow starts by itself (or run it from the Actions tab).
3. After ~2 minutes the video arrives in Telegram. It goes to `TELEGRAM_ADMIN_ID` (your own user id from
   @userinfobot — add it as a secret) or, if that secret is missing, to the group.
4. Save it on your phone and upload it in the YouTube app as a Short. You can add music there.
