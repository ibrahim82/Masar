"""Minimal Telegram bot over the Bot API (stdlib only). Single-user: answers only ALLOWED_CHAT_ID.
Token comes from the environment (.env), never from chat or code."""
import json
import os
import time
import urllib.parse
import urllib.request
from datetime import datetime
from .models import TZ
from . import parser
from .places import resolve
from .agent import Agent

HELP = ("Masar commands:\n"
        "/add Dentist Thursday 3 PM, Dubai Healthcare City\n"
        "/list  /where  /skip <id>  /sethome <place>  /delete_my_data\n"
        "I check traffic one hour before each task and tell you when to leave.")


class TelegramAPI:
    def __init__(self, token):
        if not token:
            raise ValueError("TELEGRAM_BOT_TOKEN is not set (put it in .env)")
        self.base = f"https://api.telegram.org/bot{token}/"

    def call(self, method, **params):
        data = urllib.parse.urlencode({k: (json.dumps(v) if isinstance(v, (dict, list)) else v)
                                       for k, v in params.items()}).encode()
        with urllib.request.urlopen(urllib.request.Request(self.base + method, data=data), timeout=60) as r:
            return json.loads(r.read())


class Bot:
    def __init__(self, api, store, provider, allowed_chat_id, clock=lambda: datetime.now(TZ)):
        self.api, self.store, self.chat, self.clock = api, store, int(allowed_chat_id), clock
        self.pending = {}  # chat-confirmation state: (title,start,candidates)
        self.agent = Agent(store, provider, self._send_task, quiet=(23, 6), ask_location=self._ask_location)

    def _send(self, text, buttons=None):
        kw = {"chat_id": self.chat, "text": text}
        if buttons:
            kw["reply_markup"] = {"inline_keyboard": buttons}
        self.api.call("sendMessage", **kw)

    def _ask_location(self):
        self.api.call("sendMessage", chat_id=self.chat,
                      text="I don't have a fresh location, so I'm using your home address. Tap to share it (or use Share Live Location from the paperclip menu for the next hour).",
                      reply_markup={"keyboard": [[{"text": "Share my location", "request_location": True}]],
                                    "resize_keyboard": True, "one_time_keyboard": True})

    def handle_location(self, lat, lon):
        self.store.set_location(lat, lon, self.clock())

    def _send_task(self, text, tid):
        self._send(text, [[{"text": "Leaving now", "callback_data": f"go:{tid}"},
                           {"text": "Skip", "callback_data": f"skip:{tid}"}]])

    def handle_text(self, text):
        now = self.clock()
        if text.startswith("/start") or text.startswith("/help"):
            return self._send(HELP)
        if text.startswith("/list"):
            ts = [t for t in self.store.all() if t.status == "scheduled"]
            return self._send("\n".join(f"#{t.id} {t.title}, {t.start:%a %-I:%M %p}, {t.place.name}" for t in ts)
                              or "No upcoming tasks.")
        if text.startswith("/where"):
            loc = self.store.location()
            if not loc:
                return self._ask_location()
            age = round((now - loc[1]).total_seconds() / 60)
            return self._send(f"Last location {age} min ago. " + ("Fresh." if age <= 10 else "Stale, I use home until you share again."))
        if text.startswith("/skip"):
            self.agent.skip(int(text.split()[1]))
            return self._send("Skipped. I stopped watching that one.")
        if text.startswith("/sethome"):
            p, c = resolve(text[8:])
            if not p:
                return self._send("Which one? " + ", ".join(x.name for x in c) if c else "I don't know that place.")
            self.store.set("home", p.name)
            return self._send(f"Home set to {p.name}.")
        if text.startswith("/delete_my_data"):
            self.store.delete_all()
            return self._send("Everything deleted.")
        if text.startswith("/add"):
            text = text[4:]
        try:
            items = parser.parse(text, now)
        except parser.ParseError as e:
            return self._send(f"I could not read that: {e}\n{HELP}")
        for title, start, place_q in items:
            p, cands = resolve(place_q)
            if p:
                t = self.store.add(title, start, p, 15 if "health" in p.name.lower() else 10)
                self._send(f"Saved #{t.id}: {t.title}, {start:%a %-I:%M %p}, {p.name}.")
            elif cands:
                self.pending[len(self.pending) + 1] = (title, start, cands)
                key = len(self.pending)
                self._send(f"Do you mean one of these for {title}?",
                           [[{"text": c.name, "callback_data": f"pick:{key}:{i}"}] for i, c in enumerate(cands)])
            else:
                self._send(f"I don't know the place {place_q!r}. Try a landmark or area name.")

    def handle_callback(self, data):
        kind, *rest = data.split(":")
        if kind == "go":
            self.agent.leaving_now(int(rest[0]))
            self._send("Got it. Drive safely, I stopped watching.")
        elif kind == "skip":
            self.agent.skip(int(rest[0]))
            self._send("Skipped.")
        elif kind == "pick":
            title, start, cands = self.pending.pop(int(rest[0]))
            p = cands[int(rest[1])]
            t = self.store.add(title, start, p)
            self._send(f"Saved #{t.id}: {title}, {start:%a %-I:%M %p}, {p.name}.")

    def poll_once(self, offset=None):
        res = self.api.call("getUpdates", timeout=25, offset=offset or 0)
        for u in res.get("result", []):
            offset = u["update_id"] + 1
            msg = u.get("message") or u.get("edited_message") or {}   # live-location updates arrive as edited_message
            cb = u.get("callback_query") or {}
            chat = (msg.get("chat") or (cb.get("message") or {}).get("chat") or {}).get("id")
            if chat != self.chat:   # single-user guard: ignore everyone else silently
                continue
            if cb:
                self.api.call("answerCallbackQuery", callback_query_id=cb["id"])
                self.handle_callback(cb["data"])
            elif msg.get("location"):
                loc = msg["location"]
                first = self.store.location() is None
                self.handle_location(loc["latitude"], loc["longitude"])
                if "edit_date" not in msg:
                    self._send("Location received. I'll start trips from here while it's fresh.")
            elif msg.get("text"):
                self.handle_text(msg["text"])
        return offset

    def run(self):
        offset = None
        while True:
            offset = self.poll_once(offset)
            self.agent.tick(self.clock())
            time.sleep(1)


def load_env(path=".env"):
    if os.path.exists(path):
        for line in open(path):
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"'))
