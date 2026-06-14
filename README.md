# Fuel Route API

Django REST API that finds the most cost-effective fuel stops along a US driving route.

## Stack
- **Django 6.0** + Django REST Framework
- **OSRM** (free, no key) — route geometry
- **Nominatim / OpenStreetMap** (free, no key) — address geocoding
- **NumPy** — vectorised station-to-route distance matching
- **8,151 fuel stations** from CSV, geocoded offline

## Setup

```bash
pip install -r requirements.txt
python3 build_stations_db.py   # one-time geocoding (already done)
python3 manage.py migrate
python3 manage.py runserver
```

## API

### `POST /api/route/`

```json
{
  "start":  "New York, NY",
  "finish": "Los Angeles, CA"
}
```

**Response**
```json
{
  "start":  { "input": "New York, NY", "lat": 40.71, "lon": -74.0 },
  "finish": { "input": "Los Angeles, CA", "lat": 34.05, "lon": -118.24 },
  "route": {
    "distance_miles": 2798.19,
    "duration_hours": 40.3,
    "map_url": "https://map.project-osrm.org/...",
    "polyline_sample": [...]
  },
  "fuel_stops": [
    {
      "stop_number": 1,
      "name": "SHEETZ #639",
      "city": "Youngstown", "state": "OH",
      "price_per_gallon": 3.059,
      "route_mile": 394.5,
      "gallons_added": 39.45,
      "cost_at_stop": 120.69
    }
  ],
  "cost_summary": {
    "total_miles": 2798.19,
    "total_gallons": 279.82,
    "total_fuel_cost": 871.14,
    "average_price_per_gallon": 3.113,
    "num_fuel_stops": 7
  },
  "processing_time_ms": 2897
}
```

## Algorithm

1. **Geocode** start + finish via Nominatim (2 HTTP calls)
2. **Route** via OSRM (1 HTTP call, full polyline geometry)
3. **Match stations** to route using numpy-vectorised haversine (6,700 US stations × sampled waypoints in ~50 ms)
4. **Greedy cheapest-stop selection**:
   - Start with full 500-mile tank
   - After each fill-up, skip stations until ≥50% of tank is used
   - Among reachable stations, pick cheapest price
   - Repeat until destination is within range
5. **Cost calculation**: each leg's miles ÷ 10 mpg × price at the stop that covers that leg

## Assumptions
- Vehicle starts and ends with a full tank
- 10 miles per gallon
- 500-mile maximum range per tank
- 50-mile reserve buffer before searching for next stop
