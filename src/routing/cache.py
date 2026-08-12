"""Sprint 29 - persistent route cache (SQLite).

Cache key = rounded coordinates (configurable precision) + travel mode.
Rounding buckets similar customer coordinates so repeated routes hit the
cache and API costs stay low during Monte Carlo / repeated scenarios.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from src.domain.models import GeoPoint


class RouteCache:
    def __init__(self, db_path: str | Path, precision: int = 3):
        self.db_path = Path(db_path)
        self.precision = precision
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.db_path))
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS routes (
                origin_lat REAL, origin_lon REAL,
                dest_lat REAL, dest_lon REAL,
                travel_mode TEXT,
                distance_meters REAL,
                duration_seconds REAL,
                polyline TEXT,
                provider TEXT,
                created_at TEXT,
                PRIMARY KEY (origin_lat, origin_lon, dest_lat, dest_lon, travel_mode)
            )
            """
        )
        self._conn.commit()
        self._stats: dict[str, int] = {"hits": 0, "misses": 0, "writes": 0}

    def _round(self, value: float) -> float:
        return round(value, self.precision)

    def key(self, origin: GeoPoint, destination: GeoPoint, travel_mode: str) -> tuple:
        return (
            self._round(origin.latitude),
            self._round(origin.longitude),
            self._round(destination.latitude),
            self._round(destination.longitude),
            travel_mode,
        )

    def get(self, origin: GeoPoint, destination: GeoPoint, travel_mode: str):
        key = self.key(origin, destination, travel_mode)
        row = self._conn.execute(
            "SELECT distance_meters, duration_seconds, polyline, provider FROM routes "
            "WHERE origin_lat=? AND origin_lon=? AND dest_lat=? AND dest_lon=? AND travel_mode=?",
            key,
        ).fetchone()
        if row is None:
            self._stats["misses"] += 1
            return None
        self._stats["hits"] += 1
        return {
            "distance_meters": row[0],
            "duration_seconds": row[1],
            "polyline": row[2],
            "provider": row[3],
            "cache_hit": True,
        }

    def put(self, origin: GeoPoint, destination: GeoPoint, travel_mode: str, entry: dict) -> None:
        key = self.key(origin, destination, travel_mode)
        self._conn.execute(
            "INSERT OR REPLACE INTO routes VALUES (?,?,?,?,?,?,?,?,?,datetime('now'))",
            (*key, entry["distance_meters"], entry.get("duration_seconds"), entry.get("polyline"), entry["provider"]),
        )
        self._conn.commit()
        self._stats["writes"] += 1

    def stats(self) -> dict[str, int]:
        return dict(self._stats)

    def close(self) -> None:
        self._conn.close()
