"""Load warehouse master data from CSV into domain models.

Schema (data/raw/warehouses.csv):
    warehouse_id,name,latitude,longitude,type,capacity_weight,...
Coordinates are real, geocoded points (see scripts/geocode_warehouses.py);
exact street-level GPS can replace them later without code changes.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from src.domain.models import Warehouse


def load_warehouses(path: str | Path) -> list[Warehouse]:
    df = pd.read_csv(path, dtype={"warehouse_id": str}, encoding="utf-8-sig")
    required = ["warehouse_id", "name", "latitude", "longitude", "type"]
    missing = [c for c in required if c not in df.columns]
    if missing:
        raise ValueError(f"warehouses.csv missing columns: {missing}")
    warehouses = []
    for _, row in df.iterrows():
        warehouses.append(
            Warehouse(
                warehouse_id=str(row["warehouse_id"]).strip(),
                name=str(row["name"]).strip(),
                latitude=float(row["latitude"]),
                longitude=float(row["longitude"]),
                type=str(row["type"]).strip().upper(),
                capacity_weight=float(row.get("capacity_weight", 1.0)),
            )
        )
    return warehouses
