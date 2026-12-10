"""Masar web app: stdlib HTTP server + single-page UI. Two sessions:
 - demo: in-memory, synthetic traffic, simulated clock (time-travel + incident buttons)
 - live: real clock, SQLite, traffic provider from .env (Google Routes if configured), browser geolocation.
Set MASAR_WEB_CODE in .env to require an access code (header X-Masar-Code)."""
import json
import os
import threading
import time
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from .models import TZ
from .store import Store
from .traffic import SyntheticProvider
from .agent import Agent
from .planner import location_fresh, FRESH_LOCATION_MIN
from .places import resolve, GAZETTEER
from . import parser

HERE = os.path.dirname(__file__)
LOCK = threading.RLock()   # one request or tick at a time: SQLite + shared session state


class Session:
    def __init__(self, name, store, provider, demo):
        self.name, self.store, self.provider, self.demo = name, store, provider, demo
        self.offset = timedelta(0)
        self.msgs, self.lock = [], threading.Lock()
        self.agent = Agent(store, provider, self._send, quiet=None if demo else (23, 6),
                           ask_location=lambda: self._send("No fresh location, using your fixed address. Tap 'Share my location' to update.", 0, "ask"))

    def now(self):
        return datetime.now(TZ) + self.offset

    def _send(self, text, tid, kind="msg"):
        with self.lock:
            self.msgs.append({"id": len(self.msgs) + 1, "at": self.now().strftime("%-I:%M %p"), "task": tid, "kind": kind, "text": text})

    def tick(self):
        with LOCK:
            return self.agent.tick(self.now())

    def state(self):
        loc = self.store.location()
        now = self.now()
        age = round((now - loc[1]).total_seconds() / 60) if loc else None
        return {
            "mode": self.name, "now": now.strftime("%a %d %b, %-I:%M %p"), "provider": self.provider.name,
            "tasks": [{"id": t.id, "title": t.title, "start": t.start.strftime("%a %-I:%M %p"), "place": t.place.name,
                       "status": t.status, "leave_by": t.last_leave_by.strftime("%-I:%M %p") if t.last_leave_by else None}
                      for t in self.store.all()],
            "messages": self.msgs[-40:],
            "location": {"age_min": age, "fresh": location_fresh(loc, now), "fresh_limit_min": FRESH_LOCATION_MIN},
            "places": sorted({p.name for p in GAZETTEER.values() if "demo" not in p.name}),
        }

    def add_text(self, text):
        saved, ask = [], []
        for title, start, q in parser.parse(text, self.now()):
            p, cands = resolve(q)
            if p:
                saved.append(self.store.add(title, start, p, 15 if "health" in p.name.lower() else 10).id)
            else:
                ask.append({"title": title, "start": start.isoformat(), "query": q, "candidates": [c.name for c in cands]})
        return {"saved": saved, "ask": ask}


def make_sessions(live_provider):
    return {"live": Session("live", Store(os.environ.get("MASAR_DB", "masar.db")), live_provider, False)}


LAYLA = "Dentist 3 PM Dubai Healthcare City, then pick up kids 5 PM Jumeirah, dinner 8 PM DIFC Gate Village"
MAX_DEMOS, DEMO_TTL_S = 300, 2 * 3600


def new_demo():
    s = Session("demo", Store(), SyntheticProvider(), True)
    demo_reset(s)
    s.add_text(LAYLA)
    s.last_used = time.time()
    return s


def get_session(sessions, mode, visitor):
    """Live is one shared session (single owner, behind the code). Demo is one private session per visitor id."""
    if mode == "live":
        return sessions["live"]
    demos = sessions.setdefault("demos", {})
    now = time.time()
    for k in [k for k, v in demos.items() if now - v.last_used > DEMO_TTL_S]:
        del demos[k]
    vid = (visitor or "default")[:64]
    if vid not in demos:
        if len(demos) >= MAX_DEMOS:   # drop the least recently used
            del demos[min(demos, key=lambda k: demos[k].last_used)]
        demos[vid] = new_demo()
    demos[vid].last_used = now
    return demos[vid]


def demo_reset(s: Session):
    s.store.delete_all()
    s.msgs.clear()
    s.agent._last_ask = None
    s.offset = timedelta(0)
    base = datetime.now(TZ).replace(hour=8, minute=0, second=0, microsecond=0)
    s.offset = base - datetime.now(TZ)           # clock shows 08:00 today
    s.provider.set_incident(0)
    s.store.set("home", "Synthetic Home (demo)")


class Handler(BaseHTTPRequestHandler):
    sessions = {}
    code = None

    def log_message(self, *a):
        pass

    def _json(self, obj, status=200):
        b = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def _authed(self, mode="demo"):
        """Demo is open (synthetic only). Live (real traffic key, real location) needs MASAR_WEB_CODE."""
        if mode != "live":
            return True
        return bool(self.code) and self.headers.get("X-Masar-Code") == self.code

    def do_GET(self):
        if self.path.startswith("/api/state"):
            mode = "live" if "mode=live" in self.path else "demo"
            if not self._authed(mode):
                return self._json({"error": "code"}, 401)
            s = get_session(self.sessions, mode, self.headers.get("X-Masar-Visitor"))
            s.tick()
            with LOCK:
                return self._json(s.state())
        html = open(os.path.join(HERE, "static", "index.html"), "rb").read()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Permissions-Policy", "geolocation=(self)")
        self.send_header("Content-Length", str(len(html)))
        self.end_headers()
        self.wfile.write(html)

    def do_POST(self):
        with LOCK:
            self._post()

    def _post(self):
        n = int(self.headers.get("Content-Length") or 0)
        d = json.loads(self.rfile.read(n) or b"{}")
        mode = "live" if d.get("mode") == "live" else "demo"
        if not self._authed(mode):
            return self._json({"error": "code"}, 401)
        s = get_session(self.sessions, mode, self.headers.get("X-Masar-Visitor"))
        path = self.path
        try:
            if path == "/api/add":
                r = s.add_text(d["text"])
            elif path == "/api/add_place":
                p, _ = resolve(d["place"])
                t = s.store.add(d["title"], datetime.fromisoformat(d["start"]), p)
                r = {"saved": [t.id]}
            elif path == "/api/location":
                s.store.set_location(float(d["lat"]), float(d["lon"]), s.now())
                r = {"ok": True}
            elif path == "/api/action":
                (s.agent.leaving_now if d["action"] == "go" else s.agent.skip)(int(d["id"]))
                r = {"ok": True}
            elif path == "/api/demo" and s.demo:
                a = d["action"]
                if a == "load":
                    demo_reset(s)
                    s.add_text(LAYLA)
                elif a == "advance":
                    s.offset += timedelta(minutes=int(d["minutes"]))
                elif a == "jump":   # jump the simulated clock to HH:MM today (for filming)
                    h, m = (int(x) for x in str(d["to"]).split(":"))
                    cur = s.now()
                    target = cur.replace(hour=h, minute=m, second=0, microsecond=0)
                    s.offset += target - cur
                elif a == "incident":
                    s.provider.set_incident(float(d["minutes"]), "an accident ahead (simulated)")
                elif a == "clear":
                    s.provider.set_incident(0)
                s.tick()
                r = {"ok": True}
            elif path == "/api/delete":
                s.store.delete_all()
                s.msgs.clear()
                r = {"ok": True}
            else:
                return self._json({"error": "unknown"}, 404)
        except (parser.ParseError, KeyError, ValueError) as e:
            return self._json({"error": str(e)}, 400)
        self._json(r)


def serve(live_provider, host="127.0.0.1", port=8080):
    Handler.sessions = make_sessions(live_provider)
    Handler.code = os.environ.get("MASAR_WEB_CODE")

    def loop():
        while True:
            Handler.sessions["live"].tick()
            time.sleep(20)
    threading.Thread(target=loop, daemon=True).start()
    srv = ThreadingHTTPServer((host, port), Handler)
    print(f"Masar web on http://{host}:{port}  (demo = synthetic; live provider: {live_provider.name})")
    srv.serve_forever()
