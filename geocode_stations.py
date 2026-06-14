"""
One-time script to geocode fuel stations CSV and produce stations_geocoded.json.
Uses Nominatim (free, no API key needed). Rate-limited to 1 req/sec per ToS.
Run: python3 geocode_stations.py
"""
import csv
import json
import time
import re
import os

import requests

INPUT_CSV = "fuel_prices.csv"
OUTPUT_JSON = "api/stations_geocoded.json"
NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
HEADERS = {"User-Agent": "FuelRouteAPI/1.0 (assessment project)"}


def clean(text: str) -> str:
    return text.strip()


def geocode(address: str, city: str, state: str) -> tuple[float, float] | None:
    # Try full address first, fall back to city+state
    for query in [f"{address}, {city}, {state}, USA", f"{city}, {state}, USA"]:
        try:
            resp = requests.get(
                NOMINATIM_URL,
                params={"q": query, "format": "json", "limit": 1, "countrycodes": "us"},
                headers=HEADERS,
                timeout=10,
            )
            resp.raise_for_status()
            data = resp.json()
            if data:
                return float(data[0]["lat"]), float(data[0]["lon"])
        except Exception:
            pass
        time.sleep(1)
    return None


def main():
    stations = []
    seen_ids = set()

    with open(INPUT_CSV, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        rows = list(reader)

    total = len(rows)
    print(f"Processing {total} rows...")

    # Load existing progress if any
    existing = {}
    if os.path.exists(OUTPUT_JSON):
        with open(OUTPUT_JSON) as f:
            for s in json.load(f):
                existing[s["id"]] = s

    for i, row in enumerate(rows):
        station_id = clean(row["OPIS Truckstop ID"])
        # Skip duplicate IDs (same station listed twice)
        if station_id in seen_ids:
            continue
        seen_ids.add(station_id)

        if station_id in existing:
            stations.append(existing[station_id])
            continue

        address = clean(row["Address"])
        city = clean(row["City"])
        state = clean(row["State"])
        name = clean(row["Truckstop Name"])
        price = float(row["Retail Price"])

        print(f"[{i+1}/{total}] Geocoding: {name}, {city}, {state}")
        coords = geocode(address, city, state)

        station = {
            "id": station_id,
            "name": name,
            "address": address,
            "city": city,
            "state": state,
            "price": price,
            "lat": coords[0] if coords else None,
            "lon": coords[1] if coords else None,
        }
        stations.append(station)

        # Save progress every 50 stations
        if len(stations) % 50 == 0:
            with open(OUTPUT_JSON, "w") as f:
                json.dump(stations, f)
            print(f"  Saved checkpoint ({len(stations)} stations)")

        time.sleep(1)  # Nominatim rate limit

    with open(OUTPUT_JSON, "w") as f:
        json.dump(stations, f, indent=2)

    geocoded = sum(1 for s in stations if s["lat"] is not None)
    print(f"\nDone! {geocoded}/{len(stations)} stations geocoded → {OUTPUT_JSON}")


if __name__ == "__main__":
    main()
