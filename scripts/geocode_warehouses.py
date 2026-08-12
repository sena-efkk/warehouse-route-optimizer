"""Geocode warehouse addresses (Nominatim/OSM, no API key) into data/raw/warehouses.csv.

Usage:
    python scripts/geocode_warehouses.py

Policy:
    - Reads data/raw/warehouses_source.csv (warehouse_id,name,category,address,district,city)
    - 1 request/second (Nominatim fair use), valid User-Agent
    - On failure, falls back to a built-in city-center coordinate table and marks
      geocode_source=FALLBACK_CITY_CENTER so consumers know precision differs.
    - Output CSV follows the schema: warehouse_id,name,latitude,longitude,type,capacity_weight,...
"""
from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import csv
import json
import time
import urllib.parse
import urllib.request
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "data" / "raw" / "warehouses_source.csv"
OUTPUT = ROOT / "data" / "raw" / "warehouses.csv"

USER_AGENT = "ozdilek-logistics-simulation/1.0 (academic simulation; contact: local)"

# Approximate city/district centers (used ONLY when geocoding fails).
FALLBACK_COORDS: dict[str, tuple[float, float]] = {
    "İnegöl": (40.0785, 29.5133),
    "Osmangazi": (40.1950, 29.0570),
    "Çiftlikköy": (40.6654, 29.3307),
    "Şişli": (41.0580, 28.9770),
    "Kepez": (36.9380, 30.7100),
    "Nilüfer": (40.2440, 28.9560),
    "Balçova": (38.3790, 27.0900),
    "Tepebaşı": (39.7800, 30.5200),
    "Başiskele": (40.6400, 29.9500),
    "Afyonkarahisar": (38.7507, 30.5567),
    "Bolu": (40.7392, 31.6089),
    "Uşak": (38.6823, 29.4082),
    "Turgutlu": (38.5044, 27.7041),
    "Yıldırım": (40.1920, 29.1270),
    "Mudanya": (40.3750, 28.8820),
    "Gemlik": (40.4300, 29.1500),
    "Gürsu": (40.2180, 29.1950),
    "Efeler": (37.8450, 27.8396),
    "Çerkezköy": (41.2855, 28.0014),
    "Esenyurt": (41.0270, 28.6750),
    "Düzce": (40.8438, 31.1565),
    "Eyüpsultan": (41.0480, 28.9300),
}

HUB_CAPACITY = 1.5
SAT_CAPACITY = 1.0


def _normalize(query: str) -> str:
    """Nominatim matches full words far better than abbreviations."""
    replacements = {
        "Mah.": "Mahallesi",
        "Cad.": "Caddesi",
        "Cd.": "Caddesi",
        "Sok.": "Sokağı",
        "Sk.": "Sokağı",
        "Blv.": "Bulvarı",
    }
    for abbr, full in replacements.items():
        query = query.replace(abbr, full)
    return query


def geocode(query: str, district: str = "", city: str = "") -> tuple[float, float] | None:
    district_query = f"{district} {city}" if district and city else query
    candidates = [_normalize(query), district_query]
    for cand in candidates:
        url = "https://nominatim.openstreetmap.org/search?" + urllib.parse.urlencode(
            {"q": cand + " Türkiye", "format": "json", "limit": 1, "addressdetails": 0}
        )
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                results = json.loads(resp.read().decode("utf-8"))
            if results:
                return float(results[0]["lat"]), float(results[0]["lon"])
        except Exception as exc:  # noqa: BLE001 - any provider error falls back
            print(f"    geocode error for {cand!r}: {exc}")
        time.sleep(1.1)
    return None


def main() -> None:
    df = pd.read_csv(SOURCE, dtype=str, encoding="utf-8-sig")
    rows: list[dict] = []
    for _, r in df.iterrows():
        query = f"{r['address']}, {r['district']}, {r['city']}"
        print(f"geocoding {r['warehouse_id']}: {query}")
        coord = geocode(query, r["district"], r["city"])
        if coord is None:
            fallback = FALLBACK_COORDS.get(r["district"]) or FALLBACK_COORDS.get(r["city"])
            if fallback is None:
                raise RuntimeError(f"no fallback coordinate for {r['warehouse_id']}")
            coord = fallback
            source = "FALLBACK_CITY_CENTER"
        else:
            source = "NOMINATIM_OSM"
        wtype = "HUB" if r["category"] == "E-COMMERCE_HUB" else "SATELLITE"
        rows.append(
            {
                "warehouse_id": r["warehouse_id"],
                "name": r["name"],
                "latitude": coord[0],
                "longitude": coord[1],
                "type": wtype,
                "capacity_weight": HUB_CAPACITY if wtype == "HUB" else SAT_CAPACITY,
                "address": r["address"],
                "district": r["district"],
                "city": r["city"],
                "geocode_source": source,
            }
        )
    out = pd.DataFrame(rows)
    out.to_csv(OUTPUT, index=False, encoding="utf-8-sig")
    print(f"\nwrote {len(out)} rows -> {OUTPUT}")
    print(out[["warehouse_id", "latitude", "longitude", "type", "geocode_source"]].to_string(index=False))


if __name__ == "__main__":
    main()

