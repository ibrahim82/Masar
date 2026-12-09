from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Optional

TZ = timezone(timedelta(hours=4))  # Gulf Standard Time (Dubai / Abu Dhabi)


@dataclass(frozen=True)
class Place:
    name: str
    lat: float
    lon: float
    area: str = ""


@dataclass
class Task:
    id: int
    title: str
    start: datetime
    place: Place
    buffer_min: int = 10
    status: str = "scheduled"  # scheduled | leaving | skipped | done | late
    last_leave_by: Optional[datetime] = None
    last_check: Optional[datetime] = None
    notified: bool = False


@dataclass
class RouteEstimate:
    duration_min: float       # traffic-aware
    typical_min: float        # no-traffic / typical
    distance_km: float
    summary: str = ""
    source: str = "synthetic"  # synthetic | google-routes


@dataclass
class Plan:
    task: Task
    origin: Place
    route: RouteEstimate
    leave_by: datetime
    eta: datetime
    delay_min: int
    slack_min: int           # minutes to spare if leaving at leave_by (== buffer)
    late: bool               # leaving at `now` still misses start
    now: datetime = field(default=None)
