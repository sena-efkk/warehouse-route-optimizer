"""Phase 2 - inventory-aware candidate selector (spec 8, 36).

26 warehouses -> inventory relevance filter (drop NONE)
              -> SKU coverage ordering (coverage desc, distance asc)
              -> Haversine approximate pre-filter (cheap, never shown on maps)
              -> candidate_count candidates (FULL warehouses always kept)

Keeps the optimizer/routing away from calling expensive road APIs for all 26
warehouses. Pure application service: knows inventory + haversine only.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from src.domain.models import Customer, Order
from src.inventory.availability import FulfillmentClass, classify_warehouse
from src.simulation.inventory import InventoryState
from src.sourcing.base import SourcingContext
from src.sourcing.critical_stock import CriticalStockPolicy


@dataclass
class Candidate:
    warehouse_id: str
    classification: str
    coverage_rate: float
    haversine_km: float
    is_full: bool
    # v5: critical stock protection
    is_critical: bool = False
    critical_skus: list[str] = field(default_factory=list)
    critical_demotion_km: float = 0.0

    def as_dict(self) -> dict:
        return {
            "warehouse_id": self.warehouse_id,
            "classification": self.classification,
            "coverage_rate": round(self.coverage_rate, 4),
            "haversine_km": round(self.haversine_km, 2),
            "is_full": self.is_full,
            "is_critical": self.is_critical,
            "critical_skus": self.critical_skus,
        }


def select_candidates(
    order: Order,
    customer: Customer,
    ctx: SourcingContext,
    candidate_count: int | None = None,
) -> list[Candidate]:
    count = candidate_count or int(ctx.config.get("sourcing.candidate_count", 6))
    policy = CriticalStockPolicy(ctx.config)
    full_ids: list[str] = []
    relevant: list[Candidate] = []

    for w in ctx.warehouses:
        avail = classify_warehouse(ctx.inventory, w.warehouse_id, order)
        if avail.classification == FulfillmentClass.NONE:
            continue
        km = ctx.distance_provider.distance(customer.location, w.location)
        critical_skus = [
            item.sku
            for item in order.items
            if policy.is_critical(ctx.inventory, w.warehouse_id, item.sku, w.type)
        ]
        cand = Candidate(
            warehouse_id=w.warehouse_id,
            classification=avail.classification.value,
            coverage_rate=avail.coverage_rate,
            haversine_km=km,
            is_full=avail.classification == FulfillmentClass.FULL,
            is_critical=bool(critical_skus),
            critical_skus=critical_skus,
            critical_demotion_km=policy.demotion(ctx.inventory, w, [i.sku for i in order.items], km),
        )
        if cand.is_full:
            full_ids.append(cand.warehouse_id)
        relevant.append(cand)

    # order: coverage desc, then critical-demotion penalty (v5: critical
    # warehouses pushed back by a virtual distance), then distance asc
    relevant.sort(key=lambda c: (-c.coverage_rate, c.critical_demotion_km, c.haversine_km))
    selected = relevant[:count]

    # FULL warehouses must never be filtered out by the cheap pre-filter
    for c in relevant[count:]:
        if c.is_full and len(selected) < count + 3:
            selected.append(c)

    selected.sort(key=lambda c: (-c.coverage_rate, c.critical_demotion_km, c.haversine_km))
    return selected
