"""Phase 4 - fulfillment plan generation and cost-based ranking (spec 25-26).

Valid fulfillment plans:
  - SINGLE plans: every FULL warehouse produces one plan.
  - COMBINATION plans: pairs/triples of candidates that jointly cover the
    whole basket (each line fully allocated to one warehouse). Generated
    from the candidate set only - never brute-force over all 26.

PARTIAL warehouses alone are NOT valid plans (they cannot fulfil the
basket) but are reported as partial candidates that can join splits.

Costs use the same semantics as the optimizer (build_assignment):
  plan cost = sum(assignment.estimated_cost) + split penalty
so the ranking panel and the optimizer recommendation never contradict.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from itertools import combinations

from src.domain.models import Customer, Order, OrderItem
from src.inventory.availability import FulfillmentClass, classify_warehouse
from src.sourcing.base import SourcingContext, build_assignment
from src.sourcing.candidate_selector import Candidate, select_candidates

MAX_COMBO_WAREHOUSES = 3
MAX_COMBOS = 40


@dataclass
class FulfillmentPlan:
    warehouses_used: list[str]
    shipments: int
    allocations: dict[str, list[OrderItem]] = field(default_factory=dict)
    route_cost: float = 0.0        # dispatch+paketleme+mesafe+sürücü+toplama+toll (kargo hariç)
    kargo_cost: float = 0.0        # kargo firmasi ucreti (sentetik tarife)
    split_cost: float = 0.0
    inventory_risk: float = 0.0
    sla_cost: float = 0.0
    holding_cost: float = 0.0
    total_cost: float = 0.0        # route + kargo + split + risk + sla + holding
    source: str = "SINGLE"          # SINGLE | COMBINATION
    coverage: float = 1.0

    def summary(self) -> dict:
        return {
            "warehouses_used": "+".join(self.warehouses_used) if self.warehouses_used else "-",
            "shipments": self.shipments,
            "route_cost": round(self.route_cost, 2),
            "kargo_cost": round(self.kargo_cost, 2),
            "split_cost": round(self.split_cost, 2),
            "inventory_risk": round(self.inventory_risk, 2),
            "sla_cost": round(self.sla_cost, 2),
            "total_cost": round(self.total_cost, 2),
            "source": self.source,
        }


def _plan_from_assignments(
    order: Order,
    customer: Customer,
    ctx: SourcingContext,
    allocations: dict[str, list[OrderItem]],
    source: str,
) -> FulfillmentPlan:
    """Component breakdown so the UI math adds up transparently:

    total = route + kargo + split + inventory_risk + sla + holding
    (route = dispatch+paketleme+mesafe+sürücü+toplama+toll; kargo ayrı satirda)
    """
    used = {wid: items for wid, items in allocations.items() if items}
    cost = ctx.cost_model
    route = kargo = risk = sla = holding = 0.0
    for wid, items in used.items():
        a = build_assignment(ctx, customer, wid, items, order)
        route += cost.shipment_cost(
            a.distance_km, len(items), a.duration_minutes, a.toll_cost
        )
        kargo += a.kargo_maliyeti
        risk += a.scarcity_cost
        sla += a.sla_cost
        holding += a.holding_cost
    split = cost.split_penalty * (len(used) - 1) if len(used) > 1 else 0.0
    return FulfillmentPlan(
        warehouses_used=sorted(used.keys()),
        shipments=len(used),
        allocations=used,
        route_cost=round(route, 2),
        kargo_cost=round(kargo, 2),
        split_cost=round(split, 2),
        inventory_risk=round(risk, 2),
        sla_cost=round(sla, 2),
        holding_cost=round(holding, 2),
        total_cost=round(route + kargo + split + risk + sla + holding, 2),
        source=source,
    )


def _covers_all(combo: list[str], order: Order, ctx: SourcingContext) -> bool:
    return all(
        any(ctx.inventory.get(wid, item.sku) >= item.quantity for wid in combo)
        for item in order.items
    )


def _allocate_combo(combo: list[str], order: Order, customer: Customer, ctx: SourcingContext) -> dict[str, list[OrderItem]]:
    """Line fully allocated to the combo member with the lowest marginal cost."""
    allocations: dict[str, list[OrderItem]] = {wid: [] for wid in combo}
    for item in order.items:
        feasible = [wid for wid in combo if ctx.inventory.get(wid, item.sku) >= item.quantity]
        if not feasible:
            return {}
        best = min(
            feasible,
            key=lambda wid: ctx.cost_model.shipment_cost(
                ctx.distance_km(wid, customer), 1, ctx.duration_minutes(wid), ctx.toll_cost(wid)
            ),
        )
        allocations[best].append(item)
    return allocations


def generate_plans(
    order: Order,
    customer: Customer,
    ctx: SourcingContext,
    candidates: list[Candidate] | None = None,
) -> list[FulfillmentPlan]:
    """All valid fulfillment plans ranked by total cost."""
    candidates = candidates or select_candidates(order, customer, ctx)
    plans: list[FulfillmentPlan] = []
    full_ids = [c.warehouse_id for c in candidates if c.is_full]

    # 1) single-warehouse plans from FULL candidates
    for wid in full_ids:
        plans.append(
            _plan_from_assignments(
                order, customer, ctx,
                {wid: list(order.items)},
                "SINGLE",
            )
        )

    # 2) combination plans from candidates (pairs always; triples only when
    #    no FULL warehouse exists) - the cost ranking decides, never a
    #    hard-coded "FULL beats combination" rule
    partial_ids = [c.warehouse_id for c in candidates if not c.is_full]
    combos: list[list[str]] = []
    pool = [c.warehouse_id for c in candidates if c.coverage_rate > 0][:6]
    combo_sizes = (2,) if full_ids else (2, 3)
    for r in combo_sizes:
        if r > len(pool):
            continue
        for combo in combinations(pool, r):
            if len(combos) >= MAX_COMBOS:
                break
            if _covers_all(list(combo), order, ctx):
                combos.append(list(combo))
    for combo in combos:
        allocations = _allocate_combo(combo, order, customer, ctx)
        if allocations:
            plans.append(_plan_from_assignments(order, customer, ctx, allocations, "COMBINATION"))

    # dedupe: a combination that collapses onto one warehouse is the single plan
    seen: set[tuple[str, ...]] = set()
    unique: list[FulfillmentPlan] = []
    for p in plans:
        key = tuple(p.warehouses_used)
        if key not in seen:
            seen.add(key)
            unique.append(p)
    unique.sort(key=lambda p: p.total_cost)
    return unique


def generate_partial_report(order: Order, customer: Customer, ctx: SourcingContext, candidates=None) -> dict:
    """FULL/PARTIAL/NONE classification report for the ranking panel."""
    candidates = candidates or select_candidates(order, customer, ctx)
    rows = []
    for c in candidates:
        avail = classify_warehouse(ctx.inventory, c.warehouse_id, order)
        rows.append(
            {
                "warehouse_id": c.warehouse_id,
                "classification": avail.classification.value,
                "coverage_rate": round(avail.coverage_rate, 4),
                "missing_skus": [i.sku for i in avail.items if not i.fully_covered],
                "stock_after": avail.remaining_stock_map(),
                "shortages": {i.sku: i.shortage for i in avail.items if i.shortage > 0},
            }
        )
    rows.sort(key=lambda r: (-r["coverage_rate"], r["warehouse_id"]))
    return rows
