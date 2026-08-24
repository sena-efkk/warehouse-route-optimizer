"""v2 route cache - extended with route profile, vehicle, toll and expiry.

Cache key = rounded coordinates + travel_mode + route_profile + vehicle_type.
FASTEST and NO_TOLL are DIFFERENT routes and must never share a key.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from src.domain.models import GeoPoint
from src.routing.route_profiles import RouteProfile


class RouteCache:
    SCHEMA_SQL = """
        CREATE TABLE IF NOT EXISTS routes (
            origin_lat REAL, origin_lon REAL,
            dest_lat REAL, dest_lon REAL,
            travel_mode TEXT,
            route_profile TEXT,
            vehicle_type TEXT,
            distance_meters REAL,
            duration_seconds REAL,
            polyline TEXT,
            provider TEXT,
            toll_cost REAL,
            toll_currency TEXT,
            created_at TEXT,
            expires_at TEXT,
            uses_toll INTEGER,
            uses_highway INTEGER,
            toll_cost_type TEXT,
            PRIMARY KEY (origin_lat, origin_lon, dest_lat, dest_lon,
                         travel_mode, route_profile, vehicle_type)
        )
        """

    EXPECTED_COLUMNS = [
        "origin_lat", "origin_lon", "dest_lat", "dest_lon", "travel_mode",
        "route_profile", "vehicle_type", "distance_meters", "duration_seconds",
        "polyline", "provider", "toll_cost", "toll_currency", "created_at",
        "expires_at", "uses_toll", "uses_highway", "toll_cost_type",
    ]

    def __init__(self, db_path: str | Path, precision: int = 3):
        self.db_path = Path(db_path)
        self.precision = precision
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.db_path))
        self._conn.execute(self.SCHEMA_SQL)
        # v3 migration: add columns to pre-existing databases
        existing = {r[1] for r in self._conn.execute("PRAGMA table_info(routes)").fetchall()}
        for col, decl in [
            ("route_profile", "TEXT"),
            ("vehicle_type", "TEXT"),
            ("expires_at", "TEXT"),
            ("toll_cost", "REAL"),
            ("toll_currency", "TEXT"),
            ("uses_toll", "INTEGER"),
            ("uses_highway", "INTEGER"),
            ("toll_cost_type", "TEXT"),
        ]:
            if col not in existing:
                try:
                    self._conn.execute(f"ALTER TABLE routes ADD COLUMN {col} {decl}")
                except sqlite3.OperationalError:
                    pass
        # column ORDER must match the INSERT VALUES layout; old databases may
        # have a different order (cache is disposable - rebuild on mismatch)
        cols = [r[1] for r in self._conn.execute("PRAGMA table_info(routes)").fetchall()]
        if cols != self.EXPECTED_COLUMNS:
            self._conn.execute("DROP TABLE routes")
            self._conn.execute(self.SCHEMA_SQL)
        self._conn.commit()
        self._stats: dict[str, int] = {"hits": 0, "misses": 0, "writes": 0}

    def _round(self, value: float) -> float:
        return round(value, self.precision)

    def key(self, origin: GeoPoint, destination: GeoPoint, travel_mode: str, route_profile: str, vehicle_type: str) -> tuple:
        return (
            self._round(origin.latitude),
            self._round(origin.longitude),
            self._round(destination.latitude),
            self._round(destination.longitude),
            travel_mode,
            route_profile,
            vehicle_type,
        )

    def get(self, origin, destination, travel_mode, route_profile=RouteProfile.FASTEST.value, vehicle_type="TRUCK"):
        key = self.key(origin, destination, travel_mode, route_profile, vehicle_type)
        row = self._conn.execute(
            "SELECT distance_meters, duration_seconds, polyline, provider, toll_cost, toll_currency, "
            "uses_toll, uses_highway, toll_cost_type "
            "FROM routes WHERE origin_lat=? AND origin_lon=? AND dest_lat=? AND dest_lon=? "
            "AND travel_mode=? AND route_profile=? AND vehicle_type=?",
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
            "toll_cost": row[4],
            "toll_currency": row[5],
            "uses_toll": bool(row[6]) if row[6] is not None else None,
            "uses_highway": bool(row[7]) if row[7] is not None else None,
            "toll_cost_type": row[8],
            "cache_hit": True,
        }

    def put(self, origin, destination, travel_mode, entry: dict, route_profile=RouteProfile.FASTEST.value, vehicle_type="TRUCK"):
        key = self.key(origin, destination, travel_mode, route_profile, vehicle_type)
        self._conn.execute(
            "INSERT OR REPLACE INTO routes VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,datetime('now'),?,?,?,?)",
            (
                *key,
                entry["distance_meters"],
                entry.get("duration_seconds"),
                entry.get("polyline"),
                entry["provider"],
                entry.get("toll_cost"),
                entry.get("toll_currency"),
                entry.get("expires_at"),
                entry.get("uses_toll"),
                entry.get("uses_highway"),
                entry.get("toll_cost_type"),
            ),
        )
        self._conn.commit()
        self._stats["writes"] += 1

    def stats(self) -> dict[str, int]:
        return dict(self._stats)

    def close(self) -> None:
        self._conn.close()
