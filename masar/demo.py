"""Offline replay of the 2-minute demo: Layla's Thursday. All data synthetic. Simulated clock."""
from datetime import datetime
from .models import TZ
from .store import Store
from .traffic import SyntheticProvider
from .agent import Agent
from . import parser
from .places import resolve


def run_demo(out=print):
    now = datetime(2026, 12, 10, 8, 0, tzinfo=TZ)  # a Thursday
    store, prov = Store(), SyntheticProvider()
    out("[DEMO: synthetic data and simulated traffic, replay mode]")
    text = "Dentist 3 PM Dubai Healthcare City, then pick up kids 5 PM Jumeirah, dinner 8 PM DIFC Gate Village"
    out(f"Layla: {text}")
    for title, start, q in parser.parse(text, now):
        place, _ = resolve(q)
        t = store.add(title, start, place, 15 if "Health" in place.name else 10)
        out(f"Masar: Saved #{t.id}: {t.title}, {start:%-I:%M %p}, {place.name}")
    agent = Agent(store, prov, lambda m, tid: out(f"\n[{clock[0]:%H:%M}] Masar:\n{m}"))
    clock = [now.replace(hour=14, minute=0)]
    agent.tick(clock[0])
    prov.set_incident(10, "an accident on Sheikh Zayed Road")
    clock[0] = clock[0].replace(minute=10)
    agent.tick(clock[0])
    out("\nLayla taps: Leaving now")
    agent.leaving_now(1)
    prov.set_incident(0)
    clock[0] = now.replace(hour=16, minute=0)
    agent.tick(clock[0])


if __name__ == "__main__":
    run_demo()
