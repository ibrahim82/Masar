"""Pluggable traffic providers. SyntheticProvider is deterministic and offline; GoogleRoutesProvider
calls the Google Routes API (computeRoutes, traffic-aware) and needs GOOGLE_MAPS_API_KEY."""
import json
import math
import urllib.request
from datetime import datetime
from .models import Place, RouteEstimate


def haversine_km(a: Place, b: Place) -> float:
    r = 6371.0
    p1, p2 = math.radians(a.lat), math.radians(b.lat)
    dphi = p2 - p1
    dl = math.radians(b.lon - a.lon)
    h = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


class TrafficProvider:
    name = "base"

    def estimate(self, origin: Place, dest: Place, depart: datetime) -> RouteEstimate:
        raise NotImplementedError


class SyntheticProvider(TrafficProvider):
    """Deterministic fake traffic: road distance = 1.3 x crow-flies, 50 km/h free flow,
    rush-hour multipliers, plus injectable incidents (minutes added) for the demo/replay."""
    name = "synthetic"

    def __init__(self):
        self.incident_min = 0.0
        self.incident_note = ""

    def set_incident(self, minutes: float, note: str = "an incident ahead"):
        self.incident_min, self.incident_note = minutes, note

    @staticmethod
    def multiplier(dt: datetime) -> float:
        h = dt.hour + dt.minute / 60
        if 7 <= h < 9.5:
            return 1.5
        if 16.5 <= h < 20:
            return 1.7
        if 12 <= h < 14:
            return 1.2
        return 1.0

    def estimate(self, origin, dest, depart):
        km = max(1.0, haversine_km(origin, dest) * 1.3)
        typical = km / 50 * 60 + 3
        dur = typical * self.multiplier(depart) + self.incident_min
        summary = "via Sheikh Zayed Road (synthetic)"
        if self.incident_min:
            summary += f", {self.incident_note}"
        return RouteEstimate(round(dur, 1), round(typical, 1), round(km, 1), summary, "synthetic")


class GoogleRoutesProvider(TrafficProvider):
    name = "google-routes"
    URL = "https://routes.googleapis.com/directions/v2:computeRoutes"

    def __init__(self, api_key: str, http_post=None):
        if not api_key:
            raise ValueError("GOOGLE_MAPS_API_KEY is empty")
        self.api_key = api_key
        self._post = http_post or self._default_post

    def _default_post(self, url, headers, body):
        req = urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=15) as r:
            return json.loads(r.read())

    @staticmethod
    def _secs(v):
        return float(str(v).rstrip("s"))

    def estimate(self, origin, dest, depart):
        body = {
            "origin": {"location": {"latLng": {"latitude": origin.lat, "longitude": origin.lon}}},
            "destination": {"location": {"latLng": {"latitude": dest.lat, "longitude": dest.lon}}},
            "travelMode": "DRIVE",
            "routingPreference": "TRAFFIC_AWARE",
            "languageCode": "en-US",
            "departureTime": depart.astimezone().isoformat() if depart.tzinfo else depart.isoformat() + "Z",
        }
        headers = {
            "Content-Type": "application/json",
            "X-Goog-Api-Key": self.api_key,
            "X-Goog-FieldMask": "routes.duration,routes.staticDuration,routes.distanceMeters,routes.description",
        }
        data = self._post(self.URL, headers, body)
        routes = data.get("routes") or []
        if not routes:
            raise RuntimeError("Routes API returned no route")
        r = routes[0]
        dur = self._secs(r["duration"]) / 60
        typ = self._secs(r.get("staticDuration", r["duration"])) / 60
        return RouteEstimate(round(dur, 1), round(typ, 1), round(r.get("distanceMeters", 0) / 1000, 1),
                             r.get("description", ""), "google-routes")


class FallbackProvider(TrafficProvider):
    """Try the primary provider; on any error fall back to synthetic and flag the source honestly."""

    def __init__(self, primary: TrafficProvider, fallback: TrafficProvider):
        self.primary, self.fallback, self.name = primary, fallback, primary.name + "+fallback"

    def estimate(self, origin, dest, depart):
        try:
            return self.primary.estimate(origin, dest, depart)
        except Exception:
            est = self.fallback.estimate(origin, dest, depart)
            est.summary += " [live data unavailable, estimate only]"
            return est
