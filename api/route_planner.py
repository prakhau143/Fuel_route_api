"""
Core route planning logic.

Pipeline (one request):
  1. Geocode start + finish via Nominatim (2 calls, ~0.5 s total)
  2. Fetch driving route from OSRM   (1 call, ~0.3 s)
  3. Match CSV stations to route     (local, O(stations × sample_waypoints))
  4. Greedy cheapest-stop selection  (local, O(stops × candidates))
"""

import json
import math
from typing import NamedTuple

import numpy as np
import polyline as polyline_lib
import requests
from django.conf import settings

# ── constants ────────────────────────────────────────────────────────────────
TANK_MILES   = 500          # max range on a full tank
MPG          = 10           # miles per gallon
TANK_GALLONS = TANK_MILES / MPG   # = 50 gallons
RESERVE      = 50           # keep ~50 mi buffer before searching for next stop
SNAP_RADIUS  = 20           # miles: how far off-route a station may be

US_STATES = {
    "AL","AK","AZ","AR","CA","CO","CT","DE","FL","GA",
    "HI","ID","IL","IN","IA","KS","KY","LA","ME","MD",
    "MA","MI","MN","MS","MO","MT","NE","NV","NH","NJ",
    "NM","NY","NC","ND","OH","OK","OR","PA","RI","SC",
    "SD","TN","TX","UT","VT","VA","WA","WV","WI","WY","DC",
}


# ── data types ───────────────────────────────────────────────────────────────
class Station(NamedTuple):
    id: str
    name: str
    address: str
    city: str
    state: str
    price: float
    lat: float
    lon: float


# ── station cache (loaded once at startup) ───────────────────────────────────
_stations: list[Station] | None = None


def get_stations() -> list[Station]:
    global _stations
    if _stations is None:
        with open(settings.STATIONS_JSON) as f:
            raw = json.load(f)
        _stations = [
            Station(**s)
            for s in raw
            if s["lat"] is not None and s["lon"] is not None
            and s["state"].strip().upper() in US_STATES
        ]
    return _stations


# ── geometry helpers ─────────────────────────────────────────────────────────
def haversine_miles(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    R = 3958.8
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    a = (math.sin(math.radians(lat2 - lat1) / 2) ** 2
         + math.cos(phi1) * math.cos(phi2)
         * math.sin(math.radians(lon2 - lon1) / 2) ** 2)
    return R * 2 * math.asin(math.sqrt(a))


def decode_polyline(encoded: str) -> list[tuple[float, float]]:
    """Decode OSRM encoded polyline → list of (lat, lon)."""
    coords, index, lat, lon = [], 0, 0, 0
    while index < len(encoded):
        for is_lon in (False, True):
            shift = result = 0
            while True:
                b = ord(encoded[index]) - 63
                index += 1
                result |= (b & 0x1F) << shift
                shift += 5
                if b < 0x20:
                    break
            value = ~(result >> 1) if result & 1 else result >> 1
            if is_lon:
                lon += value
            else:
                lat += value
        coords.append((lat / 1e5, lon / 1e5))
    return coords


def cumulative_distances(waypoints: list[tuple[float, float]]) -> list[float]:
    dists = [0.0]
    for i in range(1, len(waypoints)):
        dists.append(dists[-1] + haversine_miles(*waypoints[i - 1], *waypoints[i]))
    return dists


# ── geocoding ────────────────────────────────────────────────────────────────
def geocode_address(location: str) -> tuple[float, float]:
    resp = requests.get(
        settings.NOMINATIM_URL,
        params={"q": location, "format": "json", "limit": 1, "countrycodes": "us"},
        headers={"User-Agent": "FuelRouteAPI/1.0"},
        timeout=10,
    )
    resp.raise_for_status()
    data = resp.json()
    if not data:
        raise ValueError(f"Could not geocode location: '{location}'. Try a city/state format like 'Chicago, IL'.")
    return float(data[0]["lat"]), float(data[0]["lon"])


# ── OSRM routing (1 external call) ───────────────────────────────────────────
def get_osrm_route(origin: tuple[float, float], destination: tuple[float, float]) -> dict:
    # polyline encoding is compact over the wire; polyline_lib decodes in ~35ms
    # for a 34k-point cross-country route (vs 1.6s in pure Python).
    url = (
        f"{settings.OSRM_BASE_URL}/route/v1/driving/"
        f"{origin[1]},{origin[0]};{destination[1]},{destination[0]}"
        "?overview=full&geometries=polyline&steps=false"
    )
    resp = requests.get(url, timeout=20)
    resp.raise_for_status()
    data = resp.json()

    if data.get("code") != "Ok" or not data.get("routes"):
        raise ValueError("OSRM could not find a driving route between these locations.")

    route      = data["routes"][0]
    dist_miles = route["distance"] / 1000 / 1.60934
    dur_sec    = int(route["duration"])
    waypoints  = polyline_lib.decode(route["geometry"])   # list of (lat, lon)
    cum_dists  = cumulative_distances(waypoints)

    return {
        "distance_miles":       round(dist_miles, 2),
        "duration_seconds":     dur_sec,
        "waypoints":            waypoints,
        "cumulative_distances": cum_dists,
    }


# ── cached numpy arrays for fast station matching ─────────────────────────────
_station_lats: np.ndarray | None = None
_station_lons: np.ndarray | None = None


def _station_arrays() -> tuple[np.ndarray, np.ndarray]:
    global _station_lats, _station_lons
    if _station_lats is None:
        sts = get_stations()
        _station_lats = np.radians([s.lat for s in sts])
        _station_lons = np.radians([s.lon for s in sts])
    return _station_lats, _station_lons


def _haversine_miles_vec(wlat_r: float, wlon_r: float,
                          lats_r: np.ndarray, lons_r: np.ndarray) -> np.ndarray:
    """Vectorised haversine: one waypoint → distances to all stations (miles)."""
    dlat = lats_r - wlat_r
    dlon = lons_r - wlon_r
    a = np.sin(dlat / 2) ** 2 + math.cos(wlat_r) * np.cos(lats_r) * np.sin(dlon / 2) ** 2
    return 3958.8 * 2 * np.arcsin(np.sqrt(np.clip(a, 0, 1)))


# ── station → route matching ──────────────────────────────────────────────────
def find_stations_near_route(
    waypoints: list[tuple[float, float]],
    cum_dists: list[float],
) -> list[dict]:
    """
    For each station, find its closest sampled route point.
    Uses numpy vectorisation: one haversine call per sampled waypoint
    computes distances to ALL stations simultaneously.

    Sampled every ~5 route miles → typically 100-600 waypoints for a
    cross-country route, giving fast sub-second matching.
    """
    stations    = get_stations()
    total_miles = cum_dists[-1]
    lats_r, lons_r = _station_arrays()

    # Sample waypoints ~every 5 miles, always include last
    step    = max(1, len(waypoints) // max(1, int(total_miles / 5)))
    indices = list(range(0, len(waypoints), step))
    if indices[-1] != len(waypoints) - 1:
        indices.append(len(waypoints) - 1)

    n_stations = len(stations)
    best_dist  = np.full(n_stations, np.inf)
    best_mile  = np.zeros(n_stations)

    for i in indices:
        wlat, wlon = waypoints[i]
        mile       = cum_dists[i]
        dists      = _haversine_miles_vec(math.radians(wlat), math.radians(wlon), lats_r, lons_r)
        improved   = dists < best_dist
        best_dist  = np.where(improved, dists, best_dist)
        best_mile  = np.where(improved, mile, best_mile)

    # Keep only stations within snap radius
    mask    = best_dist <= SNAP_RADIUS
    indices_in = np.where(mask)[0]

    results = []
    for idx in indices_in:
        results.append({
            "station":      stations[idx],
            "route_mile":   float(best_mile[idx]),
            "detour_miles": round(float(best_dist[idx]), 1),
        })

    results.sort(key=lambda x: x["route_mile"])
    return results


# ── greedy fuel-stop planner ──────────────────────────────────────────────────
# After a fill-up, don't look for the next stop until we've burned at least
# this fraction of the tank. Prevents back-to-back stops when many cheap
# stations cluster together (e.g., suburban Denver).
_MIN_TANK_FRACTION_USED = 0.50   # must use ≥50 % of tank between stops


def plan_fuel_stops(route_stations: list[dict], total_miles: float) -> list[dict]:
    """
    Greedy cheapest-stop algorithm.

    At each decision point we consider stations in three tiers (in order):
      1. Preferred window: [current + 50 % of tank, current + tank - RESERVE]
         — don't stop too early, stay comfortable before deadline.
      2. Full comfortable range: (current, current + tank - RESERVE]
         — needed when no preferred stations exist (remote stretch).
      3. Emergency range: (current, current + tank]
         — avoids running out when no comfortable option exists.

    The cheapest station in the first non-empty tier is chosen.
    Gallons = miles_driven_since_last_fill / MPG  (fill to full each time).
    """
    current_mile   = 0.0
    tank_remaining = TANK_MILES
    stops: list[dict] = []

    while True:
        comfortable_limit = current_mile + tank_remaining - RESERVE
        if comfortable_limit >= total_miles:
            break

        preferred_start = current_mile + TANK_MILES * _MIN_TANK_FRACTION_USED

        # Tier 1 – preferred window (avoid stopping too soon after a fill)
        candidates = [
            r for r in route_stations
            if preferred_start <= r["route_mile"] <= comfortable_limit
        ]
        # Tier 2 – any comfortable candidate
        if not candidates:
            candidates = [
                r for r in route_stations
                if current_mile < r["route_mile"] <= comfortable_limit
            ]
        # Tier 3 – emergency: anything reachable
        if not candidates:
            candidates = [
                r for r in route_stations
                if current_mile < r["route_mile"] <= current_mile + tank_remaining
            ]
        if not candidates:
            raise ValueError(
                f"No fuel station found within {TANK_MILES} miles after mile "
                f"{current_mile:.0f}. The route may pass through a very remote "
                "area not covered by the dataset."
            )

        best = min(candidates, key=lambda r: r["station"].price)
        s    = best["station"]
        leg  = best["route_mile"] - current_mile

        miles_on_arrival = tank_remaining - leg
        gallons_to_fill  = (TANK_MILES - miles_on_arrival) / MPG

        stops.append({
            "stop_number":      len(stops) + 1,
            "station_id":       s.id,
            "name":             s.name,
            "address":          s.address,
            "city":             s.city,
            "state":            s.state,
            "lat":              s.lat,
            "lon":              s.lon,
            "price_per_gallon": round(s.price, 3),
            "route_mile":       round(best["route_mile"], 1),
            "detour_miles":     best["detour_miles"],
            "gallons_added":    round(gallons_to_fill, 2),
            "cost_at_stop":     round(gallons_to_fill * s.price, 2),
        })

        current_mile   = best["route_mile"]
        tank_remaining = TANK_MILES  # refueled to full

    return stops


# ── cost summary ──────────────────────────────────────────────────────────────
def build_cost_summary(stops: list[dict], total_miles: float) -> dict:
    """
    Total fuel cost = fuel for every leg × price where it was purchased.

      Leg 0 → stop 1 :  price at stop 1 (bought here, covers the drive TO stop 1)
      Stop k → stop k+1: price at stop k+1
      Last stop → dest : price at last stop (tank was filled full at last stop)

    This accurately reflects what a driver actually pays at the pump.
    """
    total_gallons = total_miles / MPG
    total_cost    = 0.0

    if not stops:
        return {
            "total_miles":             round(total_miles, 2),
            "total_gallons":           round(total_gallons, 2),
            "total_fuel_cost":         None,
            "average_price_per_gallon": None,
            "num_fuel_stops":          0,
            "note": (
                f"Route is under {TANK_MILES} miles — no fuel stops required. "
                "Fill up before departure at your nearest station."
            ),
        }

    # Leg 0 → first stop: driver fills up AT the first stop to cover the drive there
    prev_mile = 0.0
    for stop in stops:
        leg_miles  = stop["route_mile"] - prev_mile
        total_cost += (leg_miles / MPG) * stop["price_per_gallon"]
        prev_mile   = stop["route_mile"]

    # Last stop → destination: fuel already in tank (covered by last fill-up)
    last_leg_miles  = total_miles - stops[-1]["route_mile"]
    total_cost     += (last_leg_miles / MPG) * stops[-1]["price_per_gallon"]

    avg_price = total_cost / total_gallons

    return {
        "total_miles":              round(total_miles, 2),
        "total_gallons":            round(total_gallons, 2),
        "total_fuel_cost":          round(total_cost, 2),
        "average_price_per_gallon": round(avg_price, 3),
        "num_fuel_stops":           len(stops),
    }


# ── map helpers ───────────────────────────────────────────────────────────────
def sample_polyline(waypoints: list[tuple[float, float]], n: int = 100) -> list[dict]:
    step = max(1, len(waypoints) // n)
    return [{"lat": lat, "lon": lon} for lat, lon in waypoints[::step]]


def build_map_url(
    start: tuple[float, float],
    finish: tuple[float, float],
    stops: list[dict],
) -> str:
    """
    Deep-link into the OSRM demo map showing the full route with waypoints.
    Format: https://map.project-osrm.org/?z=&loc=lat,lon&loc=lat,lon...
    """
    locs = [f"{start[0]:.5f},{start[1]:.5f}"]
    for s in stops:
        locs.append(f"{s['lat']:.5f},{s['lon']:.5f}")
    locs.append(f"{finish[0]:.5f},{finish[1]:.5f}")
    loc_params = "&".join(f"loc={l}" for l in locs)
    return f"https://map.project-osrm.org/?z=6&{loc_params}&srv=0"


# ── main entry point ──────────────────────────────────────────────────────────
def plan_route(start: str, finish: str) -> dict:
    """
    Full pipeline.  External API calls: 2 Nominatim + 1 OSRM = 3 total.
    Everything else is local computation.
    """
    start_coords  = geocode_address(start)
    finish_coords = geocode_address(finish)

    route_data = get_osrm_route(start_coords, finish_coords)

    route_stations = find_stations_near_route(
        route_data["waypoints"],
        route_data["cumulative_distances"],
    )

    fuel_stops   = plan_fuel_stops(route_stations, route_data["distance_miles"])
    cost_summary = build_cost_summary(fuel_stops, route_data["distance_miles"])

    return {
        "start":  {"input": start,  "lat": start_coords[0],  "lon": start_coords[1]},
        "finish": {"input": finish, "lat": finish_coords[0], "lon": finish_coords[1]},
        "route": {
            "distance_miles":   route_data["distance_miles"],
            "duration_hours":   round(route_data["duration_seconds"] / 3600, 2),
            "map_url":          build_map_url(start_coords, finish_coords, fuel_stops),
            "polyline_sample":  sample_polyline(route_data["waypoints"]),
        },
        "fuel_stops":   fuel_stops,
        "cost_summary": cost_summary,
    }
