"""The watcher loop. `tick(now)` is pure w.r.t. an injected clock so it is testable and replayable.
Rule: T-60 first message, re-check every 10 min, message again only if leave-by moved >= 5 min,
stop on 'leaving now' / 'skip' / task start. Quiet hours suppress sends (not checks)."""
from datetime import timedelta
from .planner import choose_origin, make_plan, moved_enough, location_fresh
from . import messages

WATCH_MIN = 60
RECHECK_MIN = 10
ASK_LOCATION_EVERY_MIN = 30
THRESHOLD_MIN = 5


class Agent:
    def __init__(self, store, provider, send, quiet=None, ask_location=None):
        """send(text, task_id) -> None. quiet = (start_hour, end_hour) e.g. (23, 6) or None."""
        self.store, self.provider, self.send, self.quiet = store, provider, send, quiet
        self.ask_location = ask_location   # callable(): ask the user to share location
        self._last_ask = None

    def _is_quiet(self, now):
        if not self.quiet:
            return False
        a, b = self.quiet
        h = now.hour
        return (a <= h or h < b) if a > b else (a <= h < b)

    def tick(self, now):
        sent = []
        tasks = self.store.all()
        for t in tasks:
            if t.status != "scheduled":
                continue
            if now >= t.start:
                self.store.update(t.id, status="done")
                continue
            if now < t.start - timedelta(minutes=WATCH_MIN):
                continue
            if t.last_check and now - t.last_check < timedelta(minutes=RECHECK_MIN):
                continue
            live = self.store.location()
            origin = choose_origin(t, tasks, self.store.home(), live, now)
            if origin.area != "live" and not location_fresh(live, now) and not self._is_quiet(now):
                self._maybe_ask(now)
            plan = make_plan(t, origin, self.provider, now)
            self.store.update(t.id, last_check=now)
            if self._is_quiet(now):
                continue
            if not t.notified:
                msg = messages.first_message(plan)
            elif moved_enough(t.last_leave_by, plan.leave_by, THRESHOLD_MIN):
                msg = messages.update_message(plan, t.last_leave_by)
            else:
                continue
            self.send(msg, t.id)
            self.store.update(t.id, notified=1, last_leave_by=plan.leave_by)
            sent.append((t.id, msg))
        return sent

    def _maybe_ask(self, now):
        if self.ask_location and (self._last_ask is None or now - self._last_ask >= timedelta(minutes=ASK_LOCATION_EVERY_MIN)):
            self._last_ask = now
            self.ask_location()

    def leaving_now(self, tid):
        self.store.update(tid, status="leaving")

    def skip(self, tid):
        self.store.update(tid, status="skipped")
