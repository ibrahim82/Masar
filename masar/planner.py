"""Deterministic leave-time maths. The LLM (if any) never touches this."""
from datetime import datetime, timedelta
from typing import List, Optional, Tuple
from .models import Task, Plan, Place
from .traffic import TrafficProvider

CHAIN_WINDOW_MIN = 180   # previous task within this gap => trip starts from its place
DEFAULT_TASK_LEN_MIN = 60
FRESH_LOCATION_MIN = 10   # a shared location older than this is stale: Masar falls back to home and asks again


def choose_origin(task: Task, all_tasks: List[Task], home: Place, live=None, now: Optional[datetime] = None) -> Place:
    """Origin priority:
    1. Chained: previous task is still ahead of (or happening at) `now` => you will be there, start from its place.
    2. Fresh live location (<= FRESH_LOCATION_MIN old).
    3. Previous task within CHAIN_WINDOW_MIN (legacy chain when no clock/location given).
    4. Fixed home/work fallback."""
    prev = None
    for t in all_tasks:
        if t.id == task.id or t.status == "skipped" or t.start >= task.start:
            continue
        if prev is None or t.start > prev.start:
            prev = t
    chain = None
    if prev:
        gap = (task.start - prev.start).total_seconds() / 60 - DEFAULT_TASK_LEN_MIN
        if 0 <= gap <= CHAIN_WINDOW_MIN:
            chain = prev.place
    if chain and now is not None and now < prev.start + timedelta(minutes=DEFAULT_TASK_LEN_MIN):
        return chain
    fresh = location_fresh(live, now)
    if fresh:
        return live[0]
    return chain or home


def location_fresh(live: Optional[Tuple[Place, datetime]], now: Optional[datetime]) -> bool:
    if not live or now is None:
        return False
    return timedelta(0) <= now - live[1] <= timedelta(minutes=FRESH_LOCATION_MIN)


def make_plan(task: Task, origin: Place, provider: TrafficProvider, now: datetime) -> Plan:
    # estimate for a departure around the planned leave time, not for "now", so rush hour is respected
    first = provider.estimate(origin, task.place, max(now, task.start - timedelta(minutes=60)))
    depart_guess = task.start - timedelta(minutes=first.duration_min + task.buffer_min)
    route = provider.estimate(origin, task.place, max(now, depart_guess))
    dur = timedelta(minutes=route.duration_min)
    leave_by = task.start - dur - timedelta(minutes=task.buffer_min)
    leave_by = leave_by.replace(second=0, microsecond=0)
    eta = (leave_by + dur).replace(second=0, microsecond=0)
    late = now + dur > task.start
    return Plan(task, origin, route, leave_by, eta,
                delay_min=max(0, round(route.duration_min - route.typical_min)),
                slack_min=task.buffer_min, late=late, now=now)


def moved_enough(old: Optional[datetime], new: datetime, threshold_min=5) -> bool:
    return old is None or abs((new - old).total_seconds()) >= threshold_min * 60
