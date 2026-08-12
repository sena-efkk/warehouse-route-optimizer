"""Sprint 11-12 - mathematical optimization sourcing (OR-Tools CP-SAT).

Decision variables (per order):
    y[w]     : 1 if warehouse w is used
    x[w,l]   : units of line l shipped from warehouse w
    z[w,l]   : 1 if line l is (partially) shipped from warehouse w
    s[l]     : unfulfilled units of line l

Constraints:
    sum_w x[w,l] + s[l] == demand[l]      (demand coverage)
    x[w,l] <= stock[w,l]                  (inventory bound)
    x[w,l] <= demand[l] * z[w,l]          (line usage indicator)
    z[w,l] <= y[w]                        (no shipments from unused warehouse)
    sum_w y[w] <= max_warehouses_per_order

Objective (weighted mode):
    min  sum_w y[w]*(fixed_cost + km*w_km + minutes*w_min)
       + sum_{w,l} z[w,l]*handling_cost
       + split_penalty * max(0, sum_w y[w] - 1)
       + sum_l s[l] * unfulfilled_penalty_per_unit

Mode "warehouse_count_first" is a true two-phase lexicographic solve:
    1) minimize unfulfilled then warehouse count
    2) fix that warehouse count, minimize logistics cost

All coefficients are simulation parameters from simulation.yaml.
"""

from __future__ import annotations

from src.domain.models import Customer, Order, OrderItem, ShipmentAssignment, SourcingResult
from src.sourcing.base import SourcingContext, SourcingStrategy


class OptimizationStrategy(SourcingStrategy):
    name = "Optimizer"

    def __init__(self, mode: str | None = None):
        self.mode = mode  # None -> config value

    def source(self, order: Order, customer: Customer, ctx: SourcingContext) -> SourcingResult:
        from ortools.sat.python import cp_model  # imported lazily; hard dependency

        cost = ctx.cost_model
        require_full_line = bool(ctx.config.get("sourcing.require_full_line", True))
        max_warehouses = int(ctx.config.get("sourcing.max_warehouses_per_order", 5))
        mode = self.mode or ctx.config.get("optimization.mode", "weighted")

        needed_skus = {i.sku for i in order.items}
        candidates = [
            w
            for w in ctx.warehouses
            if any(ctx.inventory.get(w.warehouse_id, sku) > 0 for sku in needed_skus)
        ]

        lines = list(order.items)
        line_demand = [i.quantity for i in lines]
        stock = {
            (w.warehouse_id, idx): ctx.inventory.get(w.warehouse_id, item.sku)
            for w in candidates
            for idx, item in enumerate(lines)
        }
        distance = {w.warehouse_id: ctx.distance_km(w.warehouse_id, customer) for w in candidates}
        duration = {w.warehouse_id: (getattr(ctx.distance_info.get(w.warehouse_id), "duration_minutes", None) if ctx.distance_info else None) for w in candidates}

        model = cp_model.CpModel()
        y = {w.warehouse_id: model.NewBoolVar(f"y_{w.warehouse_id}") for w in candidates}
        x: dict[tuple[str, int], cp_model.IntVar] = {}
        z: dict[tuple[str, int], cp_model.IntVar] = {}
        s = [model.NewIntVar(0, line_demand[li], f"s_{li}") for li in range(len(lines))]

        for li, item in enumerate(lines):
            for w in candidates:
                cap = min(item.quantity, stock[(w.warehouse_id, li)])
                x[(w.warehouse_id, li)] = model.NewIntVar(0, cap, f"x_{w.warehouse_id}_{li}")
                z[(w.warehouse_id, li)] = model.NewBoolVar(f"z_{w.warehouse_id}_{li}")
                model.Add(x[(w.warehouse_id, li)] <= item.quantity * z[(w.warehouse_id, li)])
                model.Add(z[(w.warehouse_id, li)] <= y[w.warehouse_id])
                if require_full_line:
                    model.Add(x[(w.warehouse_id, li)] == item.quantity * z[(w.warehouse_id, li)])
            model.Add(sum(x[(w.warehouse_id, li)] for w in candidates) + s[li] == item.quantity)

        model.Add(sum(y.values()) <= max_warehouses)

        # Fulfilment is a hard priority for sourcing: the penalty weight is a
        # solver priority (config optimization.unfulfilled_penalty_weight), not
        # the economic unfulfilled cost used in the reported estimates.
        unfulfilled_weight = float(ctx.config.get("optimization.unfulfilled_penalty_weight", 1e6))
        logistics_cost = sum(
            y[w.warehouse_id]
            * (cost.shipment_fixed_cost + distance[w.warehouse_id] * cost.cost_per_km + (duration[w.warehouse_id] or 0.0) * cost.cost_per_minute)
            for w in candidates
        )
        logistics_cost += sum(z[(w.warehouse_id, li)] * cost.handling_cost_per_line for li in range(len(lines)) for w in candidates)
        split_terms = model.NewIntVar(0, max_warehouses, "split_terms")
        model.Add(split_terms >= sum(y.values()) - 1)
        logistics_cost += cost.split_penalty * split_terms
        logistics_cost += unfulfilled_weight * sum(s)

        solver = cp_model.CpSolver()
        solver.parameters.max_time_in_seconds = float(ctx.config.get("optimization.max_solve_seconds", 5))
        solver.parameters.num_search_workers = 4

        if mode == "warehouse_count_first":
            warehouse_count = model.NewIntVar(0, max_warehouses, "warehouse_count")
            model.Add(warehouse_count == sum(y.values()))
            model.Minimize(unfulfilled_weight * sum(s) + warehouse_count)
            status1 = solver.Solve(model)
            if status1 not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
                raise RuntimeError(f"CP-SAT phase 1 failed with status {status1}")
            opt_count = solver.Value(warehouse_count)
            model.Add(sum(y.values()) == opt_count)
            model.Minimize(logistics_cost)
            status2 = solver.Solve(model)
            if status2 not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
                raise RuntimeError(f"CP-SAT phase 2 failed with status {status2}")
        else:
            model.Minimize(logistics_cost)
            status = solver.Solve(model)
            if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
                raise RuntimeError(f"CP-SAT failed with status {status}")

        return self._build_result(order, lines, candidates, x, s, solver, ctx, customer)

    def _build_result(self, order, lines, candidates, x, s, solver, ctx, customer):
        assignments: dict[str, list[OrderItem]] = {}
        for li, item in enumerate(lines):
            shipped_to: dict[str, int] = {}
            for w in candidates:
                qty = solver.Value(x[(w.warehouse_id, li)])
                if qty > 0:
                    shipped_to[w.warehouse_id] = qty
            for wid, qty in shipped_to.items():
                assignments.setdefault(wid, []).append(OrderItem(item.sku, qty))
        unfulfilled = [
            OrderItem(item.sku, solver.Value(s[li])) for li, item in enumerate(lines) if solver.Value(s[li]) > 0
        ]

        result_assignments = []
        for wid, items in assignments.items():
            distance = ctx.distance_km(wid, customer)
            assignment = ShipmentAssignment(warehouse_id=wid, items=items, distance_km=round(distance, 3))
            assignment.estimated_cost = ctx.cost_model.assignment_cost(assignment)
            result_assignments.append(assignment)

        total_cost = ctx.cost_model.order_logistics_cost(result_assignments)
        if unfulfilled:
            total_cost += ctx.cost_model.unfulfilled_penalty(unfulfilled)
        return SourcingResult(
            order_id=order.order_id,
            assignments=result_assignments,
            estimated_cost=round(total_cost, 2),
            fulfilled=not unfulfilled,
            unfulfilled_items=unfulfilled,
            strategy=self.name,
        )
