import sqlite3
from datetime import datetime
from typing import List, Optional
from .models import Task, Place, TZ
from .places import GAZETTEER


def _dt(s):
    return datetime.fromisoformat(s).astimezone(TZ) if s else None


class Store:
    def __init__(self, path=":memory:"):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS tasks(id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT, start TEXT,
          place TEXT, lat REAL, lon REAL, area TEXT, buffer_min INTEGER, status TEXT,
          last_leave_by TEXT, last_check TEXT, notified INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY, v TEXT);""")

    def add(self, title, start, place: Place, buffer_min=10) -> Task:
        cur = self.db.execute(
            "INSERT INTO tasks(title,start,place,lat,lon,area,buffer_min,status) VALUES(?,?,?,?,?,?,?, 'scheduled')",
            (title, start.isoformat(), place.name, place.lat, place.lon, place.area, buffer_min))
        self.db.commit()
        return self.get(cur.lastrowid)

    def _row(self, r) -> Task:
        return Task(r["id"], r["title"], _dt(r["start"]), Place(r["place"], r["lat"], r["lon"], r["area"]),
                    r["buffer_min"], r["status"], _dt(r["last_leave_by"]), _dt(r["last_check"]), bool(r["notified"]))

    def get(self, tid) -> Optional[Task]:
        r = self.db.execute("SELECT * FROM tasks WHERE id=?", (tid,)).fetchone()
        return self._row(r) if r else None

    def all(self, status=None) -> List[Task]:
        q = "SELECT * FROM tasks" + (" WHERE status=?" if status else "") + " ORDER BY start"
        return [self._row(r) for r in self.db.execute(q, (status,) if status else ())]

    def update(self, tid, **kw):
        for k, v in kw.items():
            if isinstance(v, datetime):
                v = v.isoformat()
            self.db.execute(f"UPDATE tasks SET {k}=? WHERE id=?", (v, tid))
        self.db.commit()

    def set(self, k, v):
        self.db.execute("INSERT OR REPLACE INTO settings VALUES(?,?)", (k, v))
        self.db.commit()

    def getset(self, k, default=None):
        r = self.db.execute("SELECT v FROM settings WHERE k=?", (k,)).fetchone()
        return r["v"] if r else default

    def home(self) -> Place:
        n = self.getset("home", "Synthetic Home (demo)")
        return GAZETTEER.get(n.lower(), GAZETTEER["synthetic home (demo)"])

    def set_location(self, lat, lon, when):
        self.set("loc", f"{lat},{lon},{when.isoformat()}")

    def location(self):
        """Return (Place, timestamp) of the last shared location, or None."""
        v = self.getset("loc")
        if not v:
            return None
        lat, lon, ts = v.split(",", 2)
        return Place("Your live location", float(lat), float(lon), "live"), _dt(ts)

    def delete_all(self):
        self.db.execute("DELETE FROM tasks")
        self.db.execute("DELETE FROM settings")
        self.db.commit()
