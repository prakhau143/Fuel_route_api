"""
Fast geocoding using US Cities database (no API calls for city-level coords).
Falls back to Nominatim only for unmatched cities.

Run once: python3 build_stations_db.py
Produces: api/stations_geocoded.json
"""
import csv
import json
import time
import re
import os
import requests

INPUT_CSV = "fuel_prices.csv"
OUTPUT_JSON = "api/stations_geocoded.json"
US_CITIES_URL = "https://raw.githubusercontent.com/kelvins/US-Cities-Database/main/csv/us_cities.csv"
CITY_CACHE_FILE = "city_coords_cache.json"
NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
HEADERS = {"User-Agent": "FuelRouteAPI/1.0"}


def load_us_cities():
    """Download US cities DB or load from cache."""
    if os.path.exists(CITY_CACHE_FILE):
        print("Loading city cache...")
        with open(CITY_CACHE_FILE) as f:
            return json.load(f)

    print("Downloading US Cities database...")
    resp = requests.get(US_CITIES_URL, timeout=30)
    city_map = {}
    lines = resp.text.strip().split("\n")
    reader = csv.DictReader(lines)
    for row in reader:
        key = f"{row.get('CITY','').strip().lower()}|{row.get('STATE_CODE','').strip().upper()}"
        try:
            city_map[key] = {
                "lat": float(row.get("LATITUDE") or row.get("lat") or 0),
                "lon": float(row.get("LONGITUDE") or row.get("lng") or 0),
            }
        except (ValueError, KeyError):
            pass

    with open(CITY_CACHE_FILE, "w") as f:
        json.dump(city_map, f)
    print(f"Cached {len(city_map)} cities.")
    return city_map


def nominatim_geocode(city: str, state: str) -> tuple[float, float] | None:
    try:
        resp = requests.get(
            NOMINATIM_URL,
            params={"q": f"{city}, {state}, USA", "format": "json", "limit": 1, "countrycodes": "us"},
            headers=HEADERS,
            timeout=10,
        )
        data = resp.json()
        if data:
            return float(data[0]["lat"]), float(data[0]["lon"])
    except Exception:
        pass
    time.sleep(1)
    return None


def main():
    city_map = load_us_cities()

    stations = []
    seen_ids = set()
    nominatim_fallbacks = 0

    with open(INPUT_CSV, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        rows = list(reader)

    print(f"Processing {len(rows)} CSV rows...")
    nominatim_cache = {}

    for row in rows:
        sid = row["OPIS Truckstop ID"].strip()
        if sid in seen_ids:
            continue
        seen_ids.add(sid)

        city = row["City"].strip()
        state = row["State"].strip().upper()
        key = f"{city.lower()}|{state}"

        coords = city_map.get(key)
        if coords:
            lat, lon = coords["lat"], coords["lon"]
        else:
            # Nominatim fallback for unmatched cities
            if key not in nominatim_cache:
                print(f"  Nominatim fallback: {city}, {state}")
                result = nominatim_geocode(city, state)
                nominatim_cache[key] = result
                nominatim_fallbacks += 1
            result = nominatim_cache[key]
            if result:
                lat, lon = result
            else:
                lat, lon = None, None

        stations.append({
            "id": sid,
            "name": row["Truckstop Name"].strip(),
            "address": row["Address"].strip(),
            "city": city,
            "state": state,
            "price": float(row["Retail Price"]),
            "lat": lat,
            "lon": lon,
        })

    os.makedirs("api", exist_ok=True)
    with open(OUTPUT_JSON, "w") as f:
        json.dump(stations, f, indent=2)

    geocoded = sum(1 for s in stations if s["lat"] is not None)
    print(f"\nDone! {geocoded}/{len(stations)} stations geocoded")
    print(f"Nominatim fallbacks used: {nominatim_fallbacks}")
    print(f"Output: {OUTPUT_JSON}")


if __name__ == "__main__":
    main()
