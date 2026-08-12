"""Sprint 10 - Baseline 2: Greedy Sourcing.

Repeatedly pick the warehouse that can cover the most units of the
remaining basket (quantity-aware); ties broken by distance to the customer.
Stock is only consumed after the whole order is decided, and a warehouse is
never used twice.
"""

from __future__ import annotations

from src.domain.models import Customer, Order, OrderItem, ShipmentAssignment, SourcingResult
from src.sourcing.base import SourcingContext, SourcingStrategy


class GreedyStrategy(SourcingStrategy):
    name = "Greedy"

    def source(self, order: Order, customer: Customer, ctx: SourcingContext) -> SourcingResult:
        require_full_line = bool(ctx.config.get("sourcing.require_full_line", True))
        max_warehouses = int(ctx.config.get("sourcing.max_warehouses_per_order", 5))

        remaining = list(order.items)
        used_warehouses: list[str] = []
        assignments: dict[str, list[OrderItem]] = {}
        unfulfilled: list[OrderItem] = []

        while remaining and len(used_warehouses) < max_warehouses:
            best_wh = None
            best_score = -1
            best_distance = float("inf")
            covered_by_best: list[OrderItem] = []

            for wh in ctx.warehouses:
                if wh.warehouse_id in used_warehouses:
                    continue
                score = 0
                covered: list[OrderItem] = []
                for item in remaining:
                    stock = ctx.inventory.get(wh.warehouse_id, item.sku)
                    if require_full_line:
                        if stock >= item.quantity:
                            score += item.quantity
                            covered.append(item)
                    else:
                        if stock > 0:
                            score += min(stock, item.quantity)
                            covered.append(OrderItem(item.sku, min(stock, item.quantity)))
                if score > best_score or (score == best_score and score > 0 and ctx.distance_km(wh.warehouse_id, customer) < best_distance):
                    best_score = score
                    best_wh = wh
                    best_distance = ctx.distance_km(wh.warehouse_id, customer)
                    covered_by_best = covered

            if best_wh is None or best_score <= 0:
                break

            used_warehouses.append(best_wh.warehouse_id)
            for item in covered_by_best:
                assignments.setdefault(best_wh.warehouse_id, []).append(item)

            # remove fully covered lines (or the partial fill in partial mode)
            new_remaining: list[OrderItem] = []
            for item in remaining:
                stock = ctx.inventory.get(best_wh.warehouse_id, item.sku)
                if require_full_line:
                    if stock >= item.quantity:
                        continue
                    new_remaining.append(item)
                else:
                    if stock > 0:
                        leftover = item.quantity - min(stock, item.quantity)
                        if leftover > 0:
                            new_remaining.append(OrderItem(item.sku, leftover))
                    else:
                        new_remaining.append(item)
            remaining = new_remaining

        unfulfilled = remaining

        result_assignments = []
        for wid, items in assignments.items():
            distance = ctx.distance_km(wid, customer)
            assignment = ShipmentAssignment(warehouse_id=wid, items=items, distance_km=round(distance, 3))
            assignment.estimated_cost = ctx.cost_model.assignment_cost(assignment)
            result_assignments.append(assignment)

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
