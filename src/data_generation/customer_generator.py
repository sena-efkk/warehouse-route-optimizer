"""Sprint 5 - synthetic customer locations via region clusters.

SIMULATION ASSUMPTION: region centers, probabilities and spread are
configured in simulation.yaml and approximate urban population density.
They are NOT derived from real Özdilek customer data.
"""

from __future__ import annotations

import math
import random

from src.config.config import Config
from src.domain.models import Customer


def _km_to_deg_lat(km: float) -> float:
    return km / 111.0


def _km_to_deg_lon(km: float, latitude: float) -> float:
    return km / (111.0 * max(0.3, math.cos(math.radians(latitude))))


def generate_customers(config: Config, seed: int | None = None) -> list[Customer]:
    rng = random.Random(seed if seed is not None else config.get("simulation.seed", 42))
    count = int(config.get("customers.customer_count", 6000))
    regions = config.get("customers.regions", [])

    region_names = [r["name"] for r in regions]
    region_probs = [float(r["probability"]) for r in regions]
    total = sum(region_probs)
    region_probs = [p / total for p in region_probs]

    customers: list[Customer] = []
    for i in range(count):
        region = rng.choices(region_names, weights=region_probs, k=1)[0]
        cfg = next(r for r in regions if r["name"] == region)
        lat_off = rng.gauss(0, _km_to_deg_lat(float(cfg["spread_km"])))
        lon_off = rng.gauss(0, _km_to_deg_lon(float(cfg["spread_km"]), float(cfg["center_lat"])))
        customers.append(
            Customer(
                customer_id=f"CUS{i+1:05d}",
                latitude=round(float(cfg["center_lat"]) + lat_off, 6),
                longitude=round(float(cfg["center_lon"]) + lon_off, 6),
                region=region,
            )
        )
    return customers
