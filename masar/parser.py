"""Rule-based task parser (offline, deterministic). An LLM parser can be swapped in behind the same
`parse(text, now)` signature; the leave-time maths never depends on it.
Handles: "Dentist Thursday 3 PM, Dubai Healthcare City", "Meeting tomorrow 10:30am at DIFC",
several tasks separated by newline, ';' or ', then '."""
import re
from datetime import datetime, timedelta
from .models import TZ

DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
TIME_RE = re.compile(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b|\b([01]?\d|2[0-3]):([0-5]\d)\b", re.I)
DAY_RE = re.compile(r"\b(today|tomorrow|" + "|".join(DAYS) + r")\b", re.I)


class ParseError(ValueError):
    pass


def split_tasks(text):
    parts = re.split(r"\n|;|,\s*then\s+|\bthen\b|\.\s+(?=[A-Z])", text)
    out = []
    for part in parts:
        for chunk in (part or "").split(","):
            chunk = chunk.strip(" .")
            if not chunk:
                continue
            if TIME_RE.search(chunk) or not out:
                out.append(chunk)
            else:  # no time => continuation (the place) of the previous task
                out[-1] += ", " + chunk
    return out


def parse_one(text, now):
    tm = TIME_RE.search(text)
    if not tm:
        raise ParseError(f"No time found in: {text!r}")
    if tm.group(3):
        h, m = int(tm.group(1)), int(tm.group(2) or 0)
        if not 1 <= h <= 12:
            raise ParseError(f"Bad hour in: {text!r}")
        h = h % 12 + (12 if tm.group(3).lower() == "pm" else 0)
    else:
        h, m = int(tm.group(4)), int(tm.group(5))
    dm = DAY_RE.search(text)
    day = dm.group(1).lower() if dm else "today"
    base = now.replace(hour=h, minute=m, second=0, microsecond=0)
    if day == "today":
        start = base
    elif day == "tomorrow":
        start = base + timedelta(days=1)
    else:
        delta = (DAYS.index(day) - now.weekday()) % 7
        start = base + timedelta(days=delta)
        if start <= now:
            start += timedelta(days=7)
    # title = text before the first of day/time token; place = text after the last of them (or after "at")
    first = min(x.start() for x in (tm, dm) if x)
    last = max(x.end() for x in (tm, dm) if x)
    title = text[:first].strip(" ,-@").strip()
    rest = text[last:].strip(" ,-")
    rest = re.sub(r"^(at|in|@)\s+", "", rest, flags=re.I)
    if not title:  # "3 PM dentist at DIFC"
        title, rest = rest, ""
    m_at = re.search(r"\b(?:at|@)\s+(.+)$", title, re.I)
    if not rest and m_at:
        rest, title = m_at.group(1), title[:m_at.start()].strip()
    if not rest:
        raise ParseError(f"No place found in: {text!r}")
    return title.strip().title() if title.islower() else title.strip(), start.astimezone(TZ), rest.strip()


def parse(text, now):
    return [parse_one(p, now) for p in split_tasks(text)]
