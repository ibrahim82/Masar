from .models import Plan


def _t(dt):
    return dt.strftime("%-I:%M %p")


def first_message(p: Plan) -> str:
    t = p.task
    delay = f"+{p.delay_min} min from traffic" if p.delay_min >= 1 else "no traffic delay"
    s = (f"Heads up: {t.title} at {_t(t.start)}, {t.place.name}.\n"
         f"From: {p.origin.name}"
         + (" (fixed address, no fresh location shared)" if p.origin.area != "live" and p.origin.name.startswith("Synthetic Home") else "")
         + "\n")
    if p.late:
        s += (f"You are already tight: even leaving now, ETA is {_t(p.now + _td(p.route.duration_min))}, "
              f"after the {_t(t.start)} start. Want me to draft a note to the host?\n")
    else:
        s += f"Leave by {_t(p.leave_by)}. ETA {_t(p.eta)}.\n"
    s += (f"Trip {round(p.route.duration_min)} min (usually {round(p.route.typical_min)} min, {delay}). "
          f"{p.slack_min} min buffer.\n{p.route.summary}")
    if p.route.source == "synthetic":
        s += "\n[demo data: synthetic traffic]"
    return s


def update_message(p: Plan, old_leave_by) -> str:
    diff = round((p.leave_by - old_leave_by).total_seconds() / 60)
    way = "earlier" if diff < 0 else "later"
    s = (f"Update: {p.task.title}. Traffic changed. Leave by {_t(p.leave_by)} now "
         f"({abs(diff)} min {way}), ETA {_t(p.eta)}.\n{p.route.summary}")
    if p.late:
        s += "\nEven leaving now you will be late. Want me to draft a note to the host?"
    return s


def _td(m):
    from datetime import timedelta
    return timedelta(minutes=m)
