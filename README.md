# Masar (مسار): a personal schedule agent that watches the road for you

Create AI Agents Championship, Best Personal Agent. **All data is synthetic** (a made-up gazetteer of public Dubai/Abu Dhabi landmarks, fake "Synthetic Home", simulated traffic). No real personal data is stored or needed.

## What it does
- Add tasks in plain words: `Dentist Thursday 3 PM, Dubai Healthcare City` (several per message OK).
- Unclear place? It asks "Do you mean...?" with buttons.
- One hour before each task: leave-by time, ETA, delay vs usual, buffer, route summary.
- Re-checks every 10 min; messages again only if leave-by moves 5+ min.
- Late warning when even leaving now misses the start (offers a draft note only, never sends for you).
- Chained trips: task B within 3h of task A plans A to B, not home to B.
- Buttons: Leaving now (stops watching), Skip. Quiet hours 23:00-06:00 (checks run, messages held).
- `/delete_my_data` wipes everything. Bot answers only `ALLOWED_CHAT_ID`.
- Leave-time maths is plain code (`planner.py`); the parser and any wording never decide times.

## Live location (trip origin)
Origin priority: (1) chained: if the previous task is still ahead or under way, start from its place; (2) fresh live location; (3) fixed home/work fallback.
Share it with the paperclip menu, Location, **Share Live Location** (Telegram updates the bot automatically for the period you pick), or tap the "Share my location" button the bot offers. `/where` shows its age.
**Staleness:** a location older than **10 minutes** (`FRESH_LOCATION_MIN` in `planner.py`) is stale. Masar then uses the home address, says so in the message, and asks you to share again (at most once every 30 minutes, never in quiet hours). Location is stored as one latest point only, used only for watch windows, and removed by `/delete_my_data`.

## Web app (primary front end)
`python3 -m masar web` serves the app on http://127.0.0.1:8080. Two tabs:
- **Demo (synthetic)**: open to anyone. Simulated clock with buttons (load Layla's Thursday, +1 hour, +10 min, add a 10-minute accident, clear). Uses synthetic traffic only.
- **Live**: real clock, real traffic (Google Routes when configured), browser geolocation ("Share my location" uses the browser's geolocation, needs HTTPS or localhost). Locked behind `MASAR_WEB_CODE`; if the code is not set, Live stays locked.
Same engine and origin fallback: previous task, fresh location (under 10 min), fixed address. The browser re-sends location every 60 s while the page is open; closing the page lets it go stale, and Masar falls back and says so.
Notifications: Masar's messages appear in the page (it polls every 5 s). The watcher runs on the server, so checks continue with the page closed, but the web page cannot push to a closed browser. The Telegram bot is kept as an optional channel.

### Deploy on Render (from GitHub)
1. Push this folder to a GitHub repo. `.env` is git-ignored: never commit keys.
2. Render > New > Blueprint (or Web Service) > pick the repo. `render.yaml` sets everything.
3. In the Render dashboard set `GOOGLE_MAPS_API_KEY` and `MASAR_WEB_CODE` (secrets).
4. Open the URL. The free plan sleeps after inactivity (first load is slow) and has no persistent disk, so live data resets on redeploy and the watcher pauses while asleep: use a paid instance, or an uptime ping, for the live demo.

## Run (Python 3.9+, no dependencies)
```
python3 -m masar demo                       # offline replay of the 2-minute demo scenario
python3 -m unittest discover -s tests -t .  # 27 tests
cp .env.example .env                        # fill in, keep it ONLY in .env
python3 -m masar bot
```
Bot setup: create a bot with @BotFather, put the token in `.env` as `TELEGRAM_BOT_TOKEN`, send it `/start`, set `ALLOWED_CHAT_ID` to your own chat id. Never paste the token in chat.

Live traffic: set `TRAFFIC_PROVIDER=google` and `GOOGLE_MAPS_API_KEY` (Routes API, `computeRoutes`, TRAFFIC_AWARE). If a call fails it falls back to synthetic and says "live data unavailable" in the message. Check current Routes API pricing before enabling.

## Layout
`masar/` models, places, parser, traffic (Synthetic, GoogleRoutes, Fallback), planner, agent (watcher `tick(now)`), messages, store (SQLite), telegram_bot, demo. `tests/` unit tests.

## Honest status
Working: everything above in synthetic mode, tested. Stubbed/limited: rule-based parser (no LLM or voice notes yet), small built-in gazetteer (no Google Geocoding), Google provider tested against a mocked response only (no live key), no Google Calendar sync, learning from departure times not built.
