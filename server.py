#!/usr/bin/env python3
"""Departure board for Älvsjö pendeltåg (northbound), with the weather.

Fetches realtime departures, trips and disruptions from Trafiklab's SL APIs
and the weather from Open-Meteo (no API keys needed) and serves a full-screen web page for a kiosk browser.

Standard library only. Configure with environment variables:
  SITE_ID         SL site id (default 9529 = Älvsjö)
  DIRECTION_CODE  1 or 2 (default 2 = northbound toward Stockholm City)
  STATION_NAME    Title shown on screen (default "Älvsjö")
  TRIP_ORIGIN_ID  Journey planner id of the station (default Älvsjö)
  TRIP_DESTS      Trip screens, as id=Name pairs separated by ';'
                  (default Alviks strand and Universitetet)
  LAT, LON        Weather location (default Älvsjö)
  PORT            HTTP port (default 8080)
"""

import json
import os
import threading
import time
import urllib.request
from datetime import datetime
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

SITE_ID = int(os.environ.get("SITE_ID", "9529"))
DIRECTION_CODE = int(os.environ.get("DIRECTION_CODE", "2"))
STATION_NAME = os.environ.get("STATION_NAME", "Älvsjö")
PORT = int(os.environ.get("PORT", "8080"))
# Second screen: trip from the station to a destination (SL journey planner ids).
TRIP_ORIGIN_ID = os.environ.get("TRIP_ORIGIN_ID", "9091001000009529")  # Älvsjö
TRIP_DESTS = [
    tuple(part.split("=", 1))
    for part in os.environ.get(
        "TRIP_DESTS",
        "9091001000009812=Alviks strand;9091001000009203=Universitetet",
    ).split(";")
    if "=" in part
]

# Weather from Open-Meteo (no key). Times come back as unix seconds.
LAT = os.environ.get("LAT", "59.278")
LON = os.environ.get("LON", "18.010")
WEATHER_QUERY = (
    f"://api.open-meteo.com/v1/forecast?latitude={LAT}&longitude={LON}"
    "&current=temperature_2m,weather_code,is_day,wind_speed_10m"
    "&hourly=temperature_2m,weather_code,is_day,precipitation_probability"
    "&daily=temperature_2m_max,temperature_2m_min,precipitation_sum,sunrise,sunset"
    "&wind_speed_unit=ms&timezone=Europe%2FStockholm&timeformat=unixtime&forecast_days=2"
)

DEPARTURES_URL = (
    f"https://transport.integration.sl.se/v1/sites/{SITE_ID}/departures"
    "?transport=TRAIN&forecast=120"
)
# Times are Stockholm time. zoneinfo needs Python 3.9+; older systems (e.g. Raspberry Pi OS
# Buster, Python 3.7) and Windows without tzdata fall back to the system clock's local time,
# which install.sh sets to Europe/Stockholm.
try:
    from zoneinfo import ZoneInfo
    TZ = ZoneInfo("Europe/Stockholm")
except Exception:
    TZ = None


def local_now():
    return datetime.now(TZ) if TZ else datetime.now()


def local_from_epoch(seconds):
    return datetime.fromtimestamp(seconds, TZ) if TZ else datetime.fromtimestamp(seconds)


def local_to_epoch(naive):
    if TZ:
        return naive.replace(tzinfo=TZ).timestamp()
    return time.mktime(naive.timetuple())  # local time, daylight saving included


STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")


def get_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": "alvsjo-board/1.1"})
    with urllib.request.urlopen(req, timeout=10) as resp:
        return json.load(resp)


def to_epoch_ms(local_iso):
    """SL returns local Stockholm time without offset, e.g. 2026-12-05T19:03:00."""
    if not local_iso:
        return None
    return int(local_to_epoch(datetime.fromisoformat(local_iso)) * 1000)


def fetch_departures():
    data = get_json(DEPARTURES_URL)
    departures = []
    for d in data.get("departures", []):
        line = d.get("line", {})
        if d.get("direction_code") != DIRECTION_CODE:
            continue
        if line.get("group_of_lines") != "Pendeltåg":
            continue
        departures.append({
            "line": line.get("designation"),
            "destination": d.get("destination"),
            "platform": (d.get("stop_point") or {}).get("designation"),
            "scheduled": to_epoch_ms(d.get("scheduled")),
            "expected": to_epoch_ms(d.get("expected") or d.get("scheduled")),
            "state": d.get("state"),
            "deviations": [
                x.get("message") for x in d.get("deviations", []) if x.get("message")
            ],
        })
    departures.sort(key=lambda x: x["expected"] or 0)

    # Station-wide messages (e.g. track work, disruptions), de-duplicated.
    messages = []
    for dev in data.get("stop_deviations", []):
        msg = dev.get("message")
        if msg and msg not in messages:
            messages.append(msg)

    return {
        "station": STATION_NAME,
        "departures": departures,
        "messages": messages,
        "fetched": int(time.time() * 1000),
    }


def iso_utc_ms(s):
    """Journey planner times are UTC, e.g. 2026-12-05T18:45:06Z."""
    if not s:
        return None
    return int(datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp() * 1000)


WALK_CLASSES = {97, 98, 99, 100}


def simplify_journey(j):
    legs = []
    for leg in j.get("legs", []):
        tr = leg.get("transportation") or {}
        product = tr.get("product") or {}
        if product.get("class") in WALK_CLASSES or product.get("name") == "footpath":
            continue
        o, d = leg.get("origin", {}), leg.get("destination", {})
        stops = [
            (s.get("parent") or {}).get("disassembledName") or s.get("name")
            for s in leg.get("stopSequence", [])
        ]
        legs.append({
            "stops": [s for s in stops if s],
            "mode": product.get("name"),
            "line": tr.get("disassembledName"),
            "from": (o.get("parent") or {}).get("disassembledName") or o.get("name"),
            "to": (d.get("parent") or {}).get("disassembledName") or d.get("name"),
            "dep": iso_utc_ms(o.get("departureTimeEstimated") or o.get("departureTimePlanned")),
            "arr": iso_utc_ms(d.get("arrivalTimeEstimated") or d.get("arrivalTimePlanned")),
            "arr_planned": iso_utc_ms(d.get("arrivalTimePlanned")),
            "class": product.get("class"),
            "cancelled": bool(leg.get("isCancelled")),
        })
    return legs


def fetch_trips(dest_id, dest_name):
    """Trips from the station to dest_id that start with a pendeltåg from the origin.

    The planner returns at most 3 trips per request, so it is asked a few times,
    each time starting one minute after the last train it returned.
    """
    journeys, seen = [], set()
    start = local_now()
    for _ in range(4):
        url = (
            "https://journeyplanner.integration.sl.se/v2/trips"
            f"?type_origin=any&name_origin={TRIP_ORIGIN_ID}"
            f"&type_destination=any&name_destination={dest_id}"
            f"&calc_number_of_trips=3&itd_trip_date_time_dep_arr=dep"
            f"&itd_date={start:%Y%m%d}&itd_time={start:%H%M}"
        )
        data = get_json(url)
        last_dep = None
        for j in data.get("journeys", []):
            legs = simplify_journey(j)
            # First ride must be a train (pendeltåg) from the origin.
            if not legs or legs[0]["class"] != 0 or legs[0]["dep"] is None:
                continue
            key = (legs[0]["dep"], legs[0]["line"])
            last_dep = max(last_dep or 0, legs[0]["dep"])
            if key in seen or any(l["cancelled"] for l in legs):
                continue
            seen.add(key)
            journeys.append({
                "train_dep": legs[0]["dep"],
                "arr": legs[-1]["arr"],
                "arr_planned": legs[-1]["arr_planned"],
                "legs": legs,
            })
        if last_dep is None:
            break
        start = local_from_epoch(last_dep / 1000 + 60)
        if last_dep > time.time() * 1000 + 75 * 60000:
            break
    journeys.sort(key=lambda x: x["train_dep"])
    return {"destination": dest_name, "journeys": journeys, "fetched": int(time.time() * 1000)}


def fetch_disruptions():
    """Current SL disruption messages for trains and trams (pendeltåg, Tvärbanan).

    The page decides which ones matter: those on a line it shows, either for the
    whole line or at a station on the route.
    """
    data = get_json(
        "https://deviations.integration.sl.se/v1/messages"
        "?future=false&transport_mode=TRAIN&transport_mode=TRAM&transport_mode=METRO"
    )
    out = []
    for m in data:
        variants = m.get("message_variants", [])
        v = next((x for x in variants if x.get("language") == "sv"), variants[0] if variants else None)
        if not v:
            continue
        scope = m.get("scope", {})
        out.append({
            "id": m.get("deviation_case_id"),
            "header": v.get("header"),
            "details": v.get("details"),
            "lines": [l.get("designation") for l in scope.get("lines", [])],
            "stops": [s.get("name") for s in scope.get("stop_areas", [])],
        })
    return {"messages": out, "fetched": int(time.time() * 1000)}


def fetch_weather():
    """Current weather, today's summary and the coming hours.

    Older systems (Raspberry Pi OS Buster) don't trust Open-Meteo's certificate,
    so plain HTTP is used if HTTPS fails.
    """
    try:
        data = get_json("https" + WEATHER_QUERY)
    except Exception as e:
        print(f"weather over https failed ({e}), trying http", flush=True)
        data = get_json("http" + WEATHER_QUERY)
    cur, h, d = data["current"], data["hourly"], data["daily"]
    hour_start = cur["time"] - cur["time"] % 3600
    hours = [
        {
            "t": t * 1000,
            "temp": h["temperature_2m"][i],
            "code": h["weather_code"][i],
            "day": h["is_day"][i],
            "rain": h["precipitation_probability"][i],
        }
        for i, t in enumerate(h["time"])
        if t >= hour_start
    ]
    return {
        "now": {
            "temp": cur["temperature_2m"],
            "code": cur["weather_code"],
            "day": cur["is_day"],
            "wind": cur["wind_speed_10m"],
        },
        "today": {
            "max": d["temperature_2m_max"][0],
            "min": d["temperature_2m_min"][0],
            "precip": d["precipitation_sum"][0],
            "sunrise": d["sunrise"][0] * 1000,
            "sunset": d["sunset"][0] * 1000,
        },
        "hours": hours[:24],
        "fetched": int(time.time() * 1000),
    }


class Cached:
    """Calls fetch() at most every `seconds`; keeps serving the last good result on errors."""

    def __init__(self, fetch, seconds):
        self.fetch, self.seconds = fetch, seconds
        self.at, self.body = 0.0, None
        self.lock = threading.Lock()

    def get(self):
        with self.lock:
            if self.body is None or time.time() - self.at > self.seconds:
                try:
                    self.body = json.dumps(self.fetch()).encode()
                    self.at = time.time()
                except Exception as e:
                    print(f"{self.fetch.__name__} failed: {e}", flush=True)
                    if self.body is None:
                        raise
            return self.body


ROUTES = {
    "/api/departures": Cached(fetch_departures, 20),
    "/api/disruptions": Cached(fetch_disruptions, 120),
    "/api/weather": Cached(fetch_weather, 600),
    "/api/config": Cached(lambda: {"trips": [name for _, name in TRIP_DESTS]}, 3600),
}
for _i, (_id, _name) in enumerate(TRIP_DESTS):
    # Default arguments pin this destination to its own fetcher.
    def _fetch(_id=_id, _name=_name):
        return fetch_trips(_id, _name)
    _fetch.__name__ = f"fetch_trips_{_i}"
    ROUTES[f"/api/trips/{_i}"] = Cached(_fetch, 60)


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=STATIC_DIR, **kwargs)

    def do_GET(self):
        route = ROUTES.get(self.path.split("?")[0])
        if route is None:
            return super().do_GET()
        try:
            body = route.get()
            self.send_response(200)
        except Exception as e:
            body = json.dumps({"error": str(e)}).encode()
            self.send_response(502)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        pass  # keep the journal quiet


if __name__ == "__main__":
    print(f"Serving {STATION_NAME} board on http://localhost:{PORT}", flush=True)
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
