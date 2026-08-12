"""Sprint 7 - synthetic inventory generation driven by product popularity.

SIMULATION ASSUMPTION: stock levels follow popularity-biased Poisson draws,
HUBs carry wider assortments, SATELLITEs focus on fast movers. Explicit
per-segment stockout probabilities create realistic shortages so that the
order-splitting problem emerges naturally. None of this is Özdilek's real
inventory policy.
"""

from __future__ import annotations

import math
import random

from src.config.config import Config
from src.data_generation.product_generator import ProductCatalogue
from src.domain.models import InventoryRecord, Warehouse

Segment = str


def _pick_skus(
    rng: random.Random,
    skus_by_segment: dict[Segment, list[str]],
    segment: Segment,
    coverage: float,
) -> list[str]:
    pool = skus_by_segment[segment]
    return [sku for sku in pool if rng.random() < coverage]


def generate_inventory(
    warehouses: list[Warehouse],
    catalogue: ProductCatalogue,
    config: Config,
    seed: int | None = None,
) -> list[InventoryRecord]:
    rng = random.Random(seed if seed is not None else config.get("simulation.seed", 42))
    stockout_probs = config.section("inventory.stockout_probability")
    hub_coverage = float(config.get("inventory.hub_sku_coverage", 0.95))
    sat_coverage = config.section("inventory.satellite_sku_coverage")
    hub_range = config.get("inventory.hub_stock_range", [50, 400])
    sat_range = config.get("inventory.satellite_stock_range", [10, 120])
    hub_count = int(config.get("inventory.hub_count", 3))

    hubs = [w for w in warehouses if w.type == "HUB"]
    satellites = [w for w in warehouses if w.type == "SATELLITE"]

    by_segment: dict[Segment, list[str]] = {"A": [], "B": [], "C": []}
    for p in catalogue.products:
        by_segment[p.abc_segment].append(p.sku)

    records: list[InventoryRecord] = []

    def _stockout_roll(segment: Segment) -> bool:
        return rng.random() < float(stockout_probs.get(segment, 0.0))

    for hub in hubs[:hub_count]:
        for segment in ("A", "B", "C"):
            skus = _pick_skus(rng, by_segment, segment, hub_coverage)
            for sku in skus:
                if _stockout_roll(segment):
                    continue
                popularity = catalogue.by_sku()[sku].popularity_score
                lam = rng.uniform(*hub_range) * (0.5 + popularity)
                qty = int(rng.expovariate(1.0 / lam)) if config.get("inventory.stock_distribution") == "poisson" else rng.randint(*hub_range)
                records.append(InventoryRecord(hub.warehouse_id, sku, max(1, qty)))

    for sat in satellites:
        for segment, coverage in sat_coverage.items():
            skus = _pick_skus(rng, by_segment, segment, float(coverage))
            for sku in skus:
                if _stockout_roll(segment):
                    continue
                popularity = catalogue.by_sku()[sku].popularity_score
                lam = rng.uniform(*sat_range) * (0.5 + popularity)
                qty = int(rng.expovariate(1.0 / lam)) if config.get("inventory.stock_distribution") == "poisson" else rng.randint(*sat_range)
                records.append(InventoryRecord(sat.warehouse_id, sku, max(1, qty)))

    return records
