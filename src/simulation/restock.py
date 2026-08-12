"""Sprint 14 - optional restocking model (disabled by default).

SIMULATION ASSUMPTION: at each restock interval, every SKU at a warehouse is
replenished by a configurable percentage of its current level. HUBs
replenish faster than SATELLITEs. This is intentionally simple and fully
configurable.
"""

from __future__ import annotations

from src.config.config import Config
from src.domain.models import Warehouse
from src.simulation.inventory import InventoryState


def maybe_restock(
    inventory: InventoryState,
    config: Config,
    warehouses: list[Warehouse],
) -> None:
    hub_pct = float(config.get("restocking.hub_replenish_percent", 0.15))
    sat_pct = float(config.get("restocking.satellite_replenish_percent", 0.05))
    hub_ids = {w.warehouse_id for w in warehouses if w.type == "HUB"}

    for (wid, sku), qty in list(inventory.snapshot().items()):
        pct = hub_pct if wid in hub_ids else sat_pct
        inventory.add(wid, sku, max(1, int(qty * pct)))
