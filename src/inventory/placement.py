"""v2 inventory placement generator (Sprint 19).

SIMULATION ASSUMPTION: stock placement follows the ABC segmentation -
A SKUs are wide and deep across the network, B medium, C narrow and thin.
Safety stock, reservations and unit inventory carrying costs are added.
Seeded, fully reproducible, config-driven.
"""

from __future__ import annotations

import random

from src.config.config import Config
from src.data_generation.product_generator import ProductCatalogue
from src.domain.models import InventoryRecord, Warehouse
from src.inventory.models import PlacementResult, WarehouseInventory

Segment = str


def _pick_skus(rng, skus_by_segment: dict, segment: str, coverage: float) -> list[str]:
    return [sku for sku in skus_by_segment[segment] if rng.random() < coverage]


def generate_placement(
    warehouses: list[Warehouse],
    catalogue: ProductCatalogue,
    config: Config,
    seed: int | None = None,
) -> PlacementResult:
    rng = random.Random(seed if seed is not None else config.get("simulation.seed", 42))
    stockout_probs = config.section("inventory.stockout_probability")
    hub_coverage = float(config.get("inventory.hub_sku_coverage", 0.95))
    sat_coverage = config.section("inventory.satellite_sku_coverage")
    hub_range = config.get("inventory.hub_stock_range", [50, 400])
    sat_range = config.get("inventory.satellite_stock_range", [10, 120])
    hub_count = int(config.get("inventory.hub_count", 3))
    safety_pct = float(config.get("inventory.safety_stock_percent", 0.15))
    res_lo, res_hi = config.get("inventory.reserved_ratio_range", [0.0, 0.08])
    unit_cost_range = config.get("inventory.unit_inventory_cost_range", [0.2, 2.5])

    by_segment: dict[str, list[str]] = {"A": [], "B": [], "C": []}
    for p in catalogue.products:
        by_segment[p.abc_segment].append(p.sku)

    hubs = [w for w in warehouses if w.type == "HUB"][:hub_count]
    satellites = [w for w in warehouses if w.type == "SATELLITE"]

    records: list[WarehouseInventory] = []

    def _stockout(segment: str) -> bool:
        return rng.random() < float(stockout_probs.get(segment, 0.0))

    def _make(wh: Warehouse, sku: str, lam: float) -> None:
        if _stockout(catalogue.by_sku()[sku].abc_segment):
            return
        popularity = catalogue.by_sku()[sku].popularity_score
        qty = int(rng.expovariate(1.0 / (lam * (0.5 + popularity))))
        on_hand = max(1, qty)
        reserved = int(on_hand * rng.uniform(res_lo, res_hi))
        reserved = min(reserved, max(0, on_hand - 1))
        safety = int(on_hand * safety_pct)
        records.append(
            WarehouseInventory(
                warehouse_id=wh.warehouse_id,
                sku=sku,
                on_hand=on_hand,
                reserved=reserved,
                safety_stock=safety,
                unit_inventory_cost=round(rng.uniform(*unit_cost_range), 3),
            )
        )

    for hub in hubs:
        for segment in ("A", "B", "C"):
            for sku in _pick_skus(rng, by_segment, segment, hub_coverage):
                _make(hub, sku, rng.uniform(*hub_range))

    for sat in satellites:
        for segment, coverage in sat_coverage.items():
            for sku in _pick_skus(rng, by_segment, segment, float(coverage)):
                _make(sat, sku, rng.uniform(*sat_range))

    inventory_records = [
        InventoryRecord(r.warehouse_id, r.sku, r.on_hand) for r in records
    ]
    return PlacementResult(records=records, inventory_records=inventory_records)
