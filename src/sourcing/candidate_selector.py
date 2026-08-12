"""Phase 2 - inventory-aware candidate selector (spec 8, 36).

26 warehouses -> inventory relevance filter (drop NONE)
              -> SKU coverage ordering (coverage desc, distance asc)
              -> Haversine approximate pre-filter (cheap, never shown on maps)
              -> candidate_count candidates (FULL warehouses always kept)

Keeps the optimizer/routing away from calling expensive road APIs for all 26
warehouses. Pure application service: knows inventory + haversine only.
"""

from __future__ import annotations

from dataclasses import dataclass

from src.domain.models import Customer, Order
from src.inventory.availability import FulfillmentClass, classify_warehouse
from src.simulation.inventory import InventoryState
from src.sourcing.base import SourcingContext


@dataclass
class Candidate:
    warehouse_id: str
    classification: str
    coverage_rate: float
    haversine_km: float
    is_full: bool

    def as_dict(self) -> dict:
        return {
            "warehouse_id": self.warehouse_id,
            "classification": self.classification,
            "coverage_rate": round(self.coverage_rate, 4),
            "haversine_km": round(self.haversine_km, 2),
            "is_full": self.is_full,
        }


def select_candidates(
    order: Order,
    customer: Customer,
    ctx: SourcingContext,
    candidate_count: int | None = None,
) -> list[Candidate]:
    count = candidate_count or int(ctx.config.get("sourcing.candidate_count", 6))
    full_ids: list[str] = []
    relevant: list[Candidate] = []

    for w in ctx.warehouses:
        avail = classify_warehouse(ctx.inventory, w.warehouse_id, order)
        if avail.classification == FulfillmentClass.NONE:
            continue
        km = ctx.distance_provider.distance(customer.location, w.location)
        cand = Candidate(
            warehouse_id=w.warehouse_id,
            classification=avail.classification.value,
            coverage_rate=avail.coverage_rate,
            haversine_km=km,
            is_full=avail.classification == FulfillmentClass.FULL,
        )
        if cand.is_full:
            full_ids.append(cand.warehouse_id)
        relevant.append(cand)

    # order: coverage desc, then distance asc (Haversine pre-filter)
    relevant.sort(key=lambda c: (-c.coverage_rate, c.haversine_km))
    selected = relevant[:count]

    # FULL warehouses must never be filtered out by the cheap pre-filter
    for c in relevant[count:]:
        if c.is_full and len(selected) < count + 3:
            selected.append(c)

    selected.sort(key=lambda c: (-c.coverage_rate, c.haversine_km))
    return selected
