"""Sprint 9 - Baseline 1: Nearest Available Warehouse.

Naive approach: every order line is sourced from the closest warehouse
that has enough stock, even if that produces many shipments. Intentionally
naive - it is the baseline the advanced strategies are compared against.
"""

from __future__ import annotations

from src.domain.models import OrderItem
from src.sourcing.base import SourcingContext, SourcingStrategy, build_assignment
from src.domain.models import Customer, Order, SourcingResult


class NearestAvailableStrategy(SourcingStrategy):
    name = "NearestAvailable"

    def source(self, order: Order, customer: Customer, ctx: SourcingContext) -> SourcingResult:
        require_full_line = bool(ctx.config.get("sourcing.require_full_line", True))
        max_warehouses = int(ctx.config.get("sourcing.max_warehouses_per_order", 5))

        # all warehouses ordered by distance; the max_warehouses cap limits
        # warehouses USED per order, not the candidate scan
        ranked = sorted(
            ctx.warehouses,
            key=lambda w: ctx.distance_km(w.warehouse_id, customer),
        )

        assignments: dict[str, list[OrderItem]] = {}
        unfulfilled: list[OrderItem] = []

        def _try_place(wh, item) -> bool:
            stock = ctx.inventory.get(wh.warehouse_id, item.sku)
            if require_full_line:
                if stock >= item.quantity:
                    assignments.setdefault(wh.warehouse_id, []).append(item)
                    return True
                return False
            if stock > 0:
                assignments.setdefault(wh.warehouse_id, []).append(OrderItem(item.sku, min(stock, item.quantity)))
                return True
            return False

        for item in order.items:
            placed = False
            # try already-assigned warehouses first (they are the nearest ones)
            for wid in list(assignments.keys()):
                if _try_place(ctx.warehouse_by_id(wid), item):
                    placed = True
                    break
            if placed:
                continue
            for wh in ranked:
                if wh.warehouse_id in assignments:
                    continue
                if len(assignments) >= max_warehouses:
                    break
                if _try_place(wh, item):
                    placed = True
                    break
            if not placed:
                unfulfilled.append(item)

        result_assignments = []
        for wid, items in assignments.items():
            result_assignments.append(build_assignment(ctx, customer, wid, items, order))

        cost = ctx.cost_model.order_logistics_cost(result_assignments)
        if unfulfilled:
            cost += ctx.cost_model.unfulfilled_penalty(unfulfilled)
        return SourcingResult(
            order_id=order.order_id,
            assignments=result_assignments,
            estimated_cost=round(cost, 2),
            fulfilled=not unfulfilled,
            unfulfilled_items=unfulfilled,
            strategy=self.name,
        )
