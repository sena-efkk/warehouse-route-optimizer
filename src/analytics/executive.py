"""v2 - executive analytics (Sprint 24-29).

Aggregates per-order results into the numbers a manager opens the app for:
total savings, split impact, distance reduction, savings distribution,
contribution uplift and the biggest inventory opportunity.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from src.domain.models import Order, Product, SourcingResult


@dataclass
class ExecutiveSummary:
    total_orders: int = 0
    savings_total: float = 0.0
    savings_per_order: float = 0.0
    savings_pct: float = 0.0
    distance_reduction_pct: float = 0.0
    split_reduction_pct: float = 0.0
    avoided_splits: int = 0
    extra_packages_avoided: int = 0
    orders_changed: int = 0
    contribution_uplift: float = 0.0
    split_cost_savings: float = 0.0
    savings_buckets: dict[str, int] = field(default_factory=dict)
    biggest_opportunity: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {
            "total_orders": self.total_orders,
            "savings_total": round(self.savings_total, 2),
            "savings_per_order": round(self.savings_per_order, 2),
            "savings_pct": round(self.savings_pct, 2),
            "distance_reduction_pct": round(self.distance_reduction_pct, 2),
            "split_reduction_pct": round(self.split_reduction_pct, 2),
            "avoided_splits": self.avoided_splits,
            "extra_packages_avoided": self.extra_packages_avoided,
            "orders_changed": self.orders_changed,
            "contribution_uplift": round(self.contribution_uplift, 2),
            "split_cost_savings": round(self.split_cost_savings, 2),
        }


def _result_map(results: dict[str, list[SourcingResult]]) -> dict[str, dict[str, SourcingResult]]:
    by_order: dict[str, dict[str, SourcingResult]] = {}
    for strategy, result_list in results.items():
        for r in result_list:
            by_order.setdefault(r.order_id, {})[strategy] = r
    return by_order


def compute_executive_summary(
    results: dict[str, list[SourcingResult]],
    orders: list[Order],
    products: list[Product] | None = None,
    packaging_cost: float = 5.0,
) -> ExecutiveSummary:
    summary = ExecutiveSummary()
    by_order = _result_map(results)
    near = results.get("NearestAvailable") or []
    opt = results.get("Optimizer") or []
    if not near or not opt:
        return summary

    summary.total_orders = len(near)
    near_cost = sum(r.estimated_cost for r in near)
    opt_cost = sum(r.estimated_cost for r in opt)
    summary.savings_total = near_cost - opt_cost
    summary.savings_per_order = summary.savings_total / max(1, len(near))
    summary.savings_pct = (summary.savings_total / near_cost * 100) if near_cost else 0.0

    near_split = sum(1 for r in near if r.split)
    opt_split = sum(1 for r in opt if r.split)
    summary.avoided_splits = max(0, near_split - opt_split)
    summary.split_reduction_pct = ((near_split - opt_split) / near_split * 100) if near_split else 0.0

    near_km = sum(r.total_distance for r in near)
    opt_km = sum(r.total_distance for r in opt)
    summary.distance_reduction_pct = ((near_km - opt_km) / near_km * 100) if near_km else 0.0

    # package-level and per-order deltas
    savings_buckets = {"0-10": 0, "10-25": 0, "25-50": 0, "50-100": 0, "100+": 0}
    orders_changed = 0
    for oid, strat in by_order.items():
        n = strat.get("NearestAvailable")
        o = strat.get("Optimizer")
        if not n or not o:
            continue
        delta = n.estimated_cost - o.estimated_cost
        if delta < 0.01 and abs(n.warehouse_count - o.warehouse_count) == 0 and abs(n.total_distance - o.total_distance) < 0.01:
            continue
        orders_changed += 1
        if delta < 10:
            savings_buckets["0-10"] += 1
        elif delta < 25:
            savings_buckets["10-25"] += 1
        elif delta < 50:
            savings_buckets["25-50"] += 1
        elif delta < 100:
            savings_buckets["50-100"] += 1
        else:
            savings_buckets["100+"] += 1
        if n.split and not o.split:
            summary.extra_packages_avoided += max(0, n.warehouse_count - o.warehouse_count)
            summary.split_cost_savings += delta
    summary.orders_changed = orders_changed
    summary.savings_buckets = savings_buckets

    # contribution uplift (only when products carry prices)
    if products:
        p_by_sku = {p.sku: p for p in products}
        near_cont = sum(_contribution(p_by_sku, o, r) for oid, strat in by_order.items() for o in orders if False)  # placeholder
        near_cont = 0.0
        opt_cont = 0.0
        for oid, strat in by_order.items():
            order = next((o for o in orders if o.order_id == oid), None)
            if order is None:
                continue
            n = strat.get("NearestAvailable")
            o = strat.get("Optimizer")
            if not n or not o:
                continue
            revenue = sum(p_by_sku[i.sku].sale_price * i.quantity for i in order.items)
            cogs = sum(p_by_sku[i.sku].unit_cost * i.quantity for i in order.items)
            near_cont += revenue - cogs - n.estimated_cost
            opt_cont += revenue - cogs - o.estimated_cost
        summary.contribution_uplift = opt_cont - near_cont

    # biggest opportunity: SKUs frequently fulfilled from far warehouses
    if products and orders:
        sku_counter: dict[str, int] = {}
        customer_by_id = {o.customer_id: None for o in orders}
        for oid, strat in by_order.items():
            order = next((o for o in orders if o.order_id == oid), None)
            if order is None:
                continue
            o = strat.get("Optimizer")
            if not o:
                continue
            for a in o.assignments:
                if a.distance_km > 80:  # heuristic threshold
                    for item in a.items:
                        sku_counter[item.sku] = sku_counter.get(item.sku, 0) + 1
        if sku_counter:
            worst_sku, worst_count = max(sku_counter.items(), key=lambda kv: kv[1])
            summary.biggest_opportunity = {
                "sku": worst_sku,
                "far_fulfillment_count": worst_count,
                "suggestion": (
                    f"{worst_sku} stoğu müşteri yoğun bölgelere yakın depolara kaydırılırsa "
                    f"{worst_count} siparişte uzak gönderim önlenebilir."
                ),
            }
    return summary


def _contribution(p_by_sku: dict, order: Order, result: SourcingResult) -> float:
    revenue = sum(p_by_sku[i.sku].sale_price * i.quantity for i in order.items)
    cogs = sum(p_by_sku[i.sku].unit_cost * i.quantity for i in order.items)
    return revenue - cogs - result.estimated_cost
