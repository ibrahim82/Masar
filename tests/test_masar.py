import unittest
from datetime import datetime, timedelta
from masar.models import TZ, Place
from masar.store import Store
from masar.traffic import SyntheticProvider, GoogleRoutesProvider, FallbackProvider, TrafficProvider
from masar.agent import Agent
from masar import parser, planner
from masar.places import resolve
from masar.telegram_bot import Bot

NOW = datetime(2026, 12, 10, 8, 0, tzinfo=TZ)  # Thursday


class Parsing(unittest.TestCase):
    def test_basic(self):
        (title, start, place), = parser.parse("Dentist Thursday 3 PM, Dubai Healthcare City", NOW)
        self.assertEqual((title, start.hour, place), ("Dentist", 15, "Dubai Healthcare City"))
        self.assertEqual(start.date(), NOW.date())

    def test_tomorrow_24h_at(self):
        (t, s, p), = parser.parse("Client meeting tomorrow 14:30 at DIFC", NOW)
        self.assertEqual((s.day, s.hour, s.minute, p), (11, 14, 30, "DIFC"))

    def test_past_weekday_rolls_to_next_week(self):
        (_, s, _), = parser.parse("Gym Thursday 6 AM, Dubai Marina", NOW)
        self.assertEqual((s - NOW).days, 6)

    def test_multi(self):
        items = parser.parse("Dentist 3 PM Dubai Healthcare City, then kids 5 PM Jumeirah, dinner 8 PM DIFC", NOW)
        self.assertEqual([i[2] for i in items], ["Dubai Healthcare City", "Jumeirah", "DIFC"])

    def test_errors(self):
        with self.assertRaises(parser.ParseError):
            parser.parse("buy milk", NOW)
        with self.assertRaises(parser.ParseError):
            parser.parse("Dentist 3 PM", NOW)


class Places(unittest.TestCase):
    def test_exact_and_fuzzy(self):
        self.assertEqual(resolve("DIFC")[0].name, "DIFC")
        p, c = resolve("Healthcare")
        self.assertEqual(p.name, "Dubai Healthcare City")
        p, c = resolve("Marnia")
        self.assertIsNone(p)
        self.assertTrue(any("Marina" in x.name for x in c))
        self.assertEqual(resolve("zzzz"), (None, []))


class Traffic(unittest.TestCase):
    def test_rush_hour_and_incident(self):
        a, b = resolve("DIFC")[0], resolve("Dubai Marina")[0]
        p = SyntheticProvider()
        off = p.estimate(a, b, NOW.replace(hour=11)).duration_min
        rush = p.estimate(a, b, NOW.replace(hour=18)).duration_min
        self.assertGreater(rush, off * 1.5)
        p.set_incident(10)
        self.assertAlmostEqual(p.estimate(a, b, NOW.replace(hour=11)).duration_min - off, 10, 1)

    def test_google_request_and_parse(self):
        seen = {}

        def fake(url, headers, body):
            seen.update(url=url, headers=headers, body=body)
            return {"routes": [{"duration": "2400s", "staticDuration": "1680s", "distanceMeters": 31000,
                                "description": "E11"}]}
        g = GoogleRoutesProvider("KEY", http_post=fake)
        est = g.estimate(resolve("DIFC")[0], resolve("Dubai Marina")[0], NOW)
        self.assertEqual((est.duration_min, est.typical_min, est.distance_km, est.source), (40.0, 28.0, 31.0, "google-routes"))
        self.assertEqual(seen["body"]["routingPreference"], "TRAFFIC_AWARE")
        self.assertIn("routes.duration", seen["headers"]["X-Goog-FieldMask"])
        with self.assertRaises(ValueError):
            GoogleRoutesProvider("")

    def test_fallback_is_flagged(self):
        class Boom(TrafficProvider):
            def estimate(self, *a):
                raise RuntimeError("down")
        f = FallbackProvider(Boom(), SyntheticProvider())
        est = f.estimate(resolve("DIFC")[0], resolve("Dubai Marina")[0], NOW)
        self.assertIn("live data unavailable", est.summary)


def setup(buffer=10, quiet=None):
    store, prov, sent = Store(), SyntheticProvider(), []
    store.set("home", "Synthetic Home (demo)")
    t = store.add("Dentist", NOW.replace(hour=15), resolve("Dubai Healthcare City")[0], buffer)
    return store, prov, sent, t, Agent(store, prov, lambda m, i: sent.append(m), quiet)


class Watcher(unittest.TestCase):
    def test_nothing_before_t60(self):
        _, _, sent, _, ag = setup()
        self.assertEqual(ag.tick(NOW.replace(hour=13, minute=59)), [])

    def test_first_message_at_t60_with_leave_by_maths(self):
        store, prov, sent, t, ag = setup()
        ag.tick(NOW.replace(hour=14))
        self.assertEqual(len(sent), 1)
        t = store.get(t.id)
        dur = prov.estimate(store.home(), t.place, NOW.replace(hour=14)).duration_min
        expected = (t.start - timedelta(minutes=dur + 10)).replace(second=0, microsecond=0)
        self.assertEqual(t.last_leave_by, expected)
        self.assertIn("Leave by", sent[0])

    def test_no_spam_when_unchanged_and_recheck_interval(self):
        _, _, sent, _, ag = setup()
        for m in range(0, 50, 5):
            ag.tick(NOW.replace(hour=14, minute=m))
        self.assertEqual(len(sent), 1)

    def test_update_only_if_moved_5_min(self):
        _, prov, sent, _, ag = setup()
        ag.tick(NOW.replace(hour=14))
        prov.set_incident(3)
        ag.tick(NOW.replace(hour=14, minute=10))
        self.assertEqual(len(sent), 1)       # 3 min: ignored
        prov.set_incident(10)
        ag.tick(NOW.replace(hour=14, minute=20))
        self.assertEqual(len(sent), 2)
        self.assertIn("Update", sent[1])
        self.assertIn("earlier", sent[1])

    def test_leaving_now_and_skip_stop_watching(self):
        _, prov, sent, t, ag = setup()
        ag.tick(NOW.replace(hour=14))
        ag.leaving_now(t.id)
        prov.set_incident(30)
        ag.tick(NOW.replace(hour=14, minute=30))
        self.assertEqual(len(sent), 1)
        store, prov, sent, t, ag = setup()
        ag.skip(t.id)
        ag.tick(NOW.replace(hour=14))
        self.assertEqual(sent, [])

    def test_late_warning(self):
        _, prov, sent, _, ag = setup()
        prov.set_incident(70)
        ag.tick(NOW.replace(hour=14, minute=5))
        self.assertIn("already tight", sent[0])

    def test_task_closes_at_start(self):
        store, _, sent, t, ag = setup()
        ag.tick(NOW.replace(hour=15, minute=1))
        self.assertEqual(store.get(t.id).status, "done")
        self.assertEqual(sent, [])

    def test_quiet_hours_suppress_send(self):
        store = Store()
        t = store.add("Flight", NOW.replace(day=11, hour=5, minute=0), resolve("Dubai Airport Terminal 3")[0])
        sent = []
        ag = Agent(store, SyntheticProvider(), lambda m, i: sent.append(m), quiet=(23, 6))
        ag.tick(NOW.replace(day=11, hour=4, minute=10))
        self.assertEqual(sent, [])


class Chain(unittest.TestCase):
    def test_chained_origin(self):
        store = Store()
        a = store.add("A", NOW.replace(hour=15), resolve("Dubai Healthcare City")[0])
        b = store.add("B", NOW.replace(hour=17), resolve("Jumeirah")[0])
        c = store.add("C", NOW.replace(hour=23), resolve("DIFC")[0])
        home = store.home()
        tasks = store.all()
        self.assertEqual(planner.choose_origin(b, tasks, home).name, "Dubai Healthcare City")
        self.assertEqual(planner.choose_origin(c, tasks, home), home)   # gap too large
        self.assertEqual(planner.choose_origin(a, tasks, home), home)


class LiveLocation(unittest.TestCase):
    def mk(self):
        store = Store()
        t = store.add("Meeting", NOW.replace(hour=15), resolve("DIFC")[0])
        return store, t

    def test_fresh_location_is_origin(self):
        store, t = self.mk()
        now = NOW.replace(hour=14)
        store.set_location(25.0800, 55.1403, now - timedelta(minutes=3))
        o = planner.choose_origin(t, store.all(), store.home(), store.location(), now)
        self.assertEqual(o.area, "live")

    def test_stale_location_falls_back_to_home_and_asks_once(self):
        store, t = self.mk()
        now = NOW.replace(hour=14)
        store.set_location(25.0800, 55.1403, now - timedelta(minutes=45))
        asked, sent = [], []
        ag = Agent(store, SyntheticProvider(), lambda m, i: sent.append(m), ask_location=lambda: asked.append(1))
        ag.tick(now)
        ag.tick(now.replace(minute=10))
        self.assertEqual(len(asked), 1)   # rate-limited to once per 30 min
        self.assertIn("fixed address", sent[0])

    def test_live_location_changes_leave_time(self):
        store, t = self.mk()
        sent = []
        ag = Agent(store, SyntheticProvider(), lambda m, i: sent.append(m))
        now = NOW.replace(hour=14)
        store.set_location(25.2100, 55.2800, now)   # next to DIFC
        ag.tick(now)
        near = store.get(t.id).last_leave_by
        store2, t2 = self.mk()
        ag2 = Agent(store2, SyntheticProvider(), lambda m, i: None)
        ag2.tick(now)  # home origin
        self.assertGreater(near, store2.get(t2.id).last_leave_by)

    def test_chain_beats_live_while_previous_task_ahead(self):
        store = Store()
        a = store.add("A", NOW.replace(hour=15), resolve("Dubai Healthcare City")[0])
        b = store.add("B", NOW.replace(hour=17), resolve("Jumeirah")[0])
        now = NOW.replace(hour=14)
        store.set_location(25.0800, 55.1403, now)
        o = planner.choose_origin(b, store.all(), store.home(), store.location(), now)
        self.assertEqual(o.name, "Dubai Healthcare City")
        later = NOW.replace(hour=16, minute=30)   # A is over: use live location
        store.set_location(25.2000, 55.2700, later)
        o = planner.choose_origin(b, store.all(), store.home(), store.location(), later)
        self.assertEqual(o.area, "live")


class FakeAPI:
    def __init__(self):
        self.calls = []

    def call(self, method, **kw):
        self.calls.append((method, kw))
        return {"result": []}


class BotTests(unittest.TestCase):
    def mk(self):
        api = FakeAPI()
        return api, Bot(api, Store(), SyntheticProvider(), 111, clock=lambda: NOW)

    def test_add_list_delete(self):
        api, bot = self.mk()
        bot.handle_text("/add Dentist Thursday 3 PM, Dubai Healthcare City")
        self.assertIn("Saved #1", api.calls[-1][1]["text"])
        bot.handle_text("/list")
        self.assertIn("Dentist", api.calls[-1][1]["text"])
        bot.handle_text("/delete_my_data")
        bot.handle_text("/list")
        self.assertIn("No upcoming", api.calls[-1][1]["text"])

    def test_place_confirmation_buttons(self):
        api, bot = self.mk()
        bot.handle_text("Lunch 1 PM Dubai Marnia")
        self.assertIn("reply_markup", api.calls[-1][1])
        bot.handle_callback("pick:1:0")
        self.assertIn("Saved #1", api.calls[-1][1]["text"])

    def test_location_message_and_live_edit(self):
        api, bot = self.mk()
        ups = [{"update_id": 1, "message": {"chat": {"id": 111}, "location": {"latitude": 25.2, "longitude": 55.27}}},
               {"update_id": 2, "edited_message": {"chat": {"id": 111}, "edit_date": 1, "location": {"latitude": 25.21, "longitude": 55.28}}}]
        bot.api.call = lambda m, **kw: {"result": ups} if m == "getUpdates" else api.calls.append((m, kw))
        bot.poll_once()
        self.assertEqual(bot.store.location()[0].lat, 25.21)
        self.assertEqual(len([c for c in api.calls if c[0] == "sendMessage"]), 1)  # only first share acknowledged

    def test_ignores_other_chats(self):
        api, bot = self.mk()
        bot.api.call = lambda m, **kw: {"result": [{"update_id": 5, "message": {"chat": {"id": 999}, "text": "/list"}}]} if m == "getUpdates" else api.calls.append((m, kw))
        off = bot.poll_once()
        self.assertEqual(off, 6)
        self.assertEqual(api.calls, [])


if __name__ == "__main__":
    unittest.main()


class WebTests(unittest.TestCase):
    def test_demo_flow_and_live_lock(self):
        import threading, json, urllib.request, urllib.error
        from http.server import ThreadingHTTPServer
        from masar import web
        web.Handler.sessions = web.make_sessions(SyntheticProvider())
        web.Handler.code = "secret"
        srv = ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{srv.server_port}"

        def call(path, body=None, code=None, vid=None):
            h = {"Content-Type": "application/json"}
            if vid:
                h["X-Masar-Visitor"] = vid
            if code:
                h["X-Masar-Code"] = code
            r = urllib.request.Request(base + path, data=json.dumps(body).encode() if body else None, headers=h)
            try:
                return json.loads(urllib.request.urlopen(r).read())
            except urllib.error.HTTPError as e:
                return e.code
        call("/api/demo", {"action": "load", "mode": "demo"})
        call("/api/demo", {"action": "advance", "minutes": 360, "mode": "demo"})
        call("/api/demo", {"action": "load", "mode": "demo"})
        call("/api/demo", {"action": "jump", "to": "14:00", "mode": "demo"})
        self.assertIn("2:00 PM", call("/api/state?mode=demo")["now"])
        call("/api/demo", {"action": "advance", "minutes": 360, "mode": "demo"})
        st = call("/api/state?mode=demo")
        self.assertEqual(len(st["tasks"]), 3)
        self.assertTrue(any("Leave by" in m["text"] for m in st["messages"]))
        self.assertEqual(call("/api/state?mode=live"), 401)
        self.assertEqual(call("/api/state?mode=live", None, "secret")["mode"], "live")
        self.assertEqual(call("/api/add", {"text": "buy milk", "mode": "demo"}), 400)
        # per-visitor demo sessions: A's clock jump must not move B's clock
        a = call("/api/state?mode=demo", vid="visitor-a")
        b0 = call("/api/state?mode=demo", vid="visitor-b")
        self.assertIn("8:00 AM", b0["now"])
        self.assertEqual(len(b0["tasks"]), 3)   # new visitors open on Layla's Thursday
        call("/api/demo", {"action": "jump", "to": "16:00", "mode": "demo"}, vid="visitor-a")
        self.assertIn("4:00 PM", call("/api/state?mode=demo", vid="visitor-a")["now"])
        self.assertIn("8:00 AM", call("/api/state?mode=demo", vid="visitor-b")["now"])
        self.assertEqual(call("/api/state?mode=demo", vid="visitor-b")["messages"], [])
        web.Handler.code = None   # no code configured => live stays locked
        self.assertEqual(call("/api/state?mode=live", None, "x"), 401)
        srv.shutdown()
