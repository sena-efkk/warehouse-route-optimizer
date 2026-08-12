"""Sprint 15 / Sprint 31 - transport cost engine.

All coefficients are SIMULATION ASSUMPTIONS configured in simulation.yaml;
they are not Özdilek's real carrier tariffs.

    total_cost = shipment_fixed_cost
               + distance_km * cost_per_km
               + duration_minutes * cost_per_minute
               + handling_cost_per_line * line_count
               + split_penalty            (if more than one warehouse)
               + unfulfilled_penalty_per_unit * unfulfilled_units
"""

from __future__ import annotations

from src.config.config import Config
from src.domain.models import OrderItem, ShipmentAssignment


class CostModel:
    def __init__(self, config: Config):
        cost = config.section("cost")
        self.shipment_fixed_cost = float(cost["shipment_fixed_cost"])
        self.cost_per_km = float(cost["cost_per_km"])
        self.cost_per_minute = float(cost.get("cost_per_minute", 0.0))
        self.handling_cost_per_line = float(cost.get("handling_cost_per_line", 0.0))
        self.split_penalty = float(cost["split_penalty"])
        self.unfulfilled_penalty_per_unit = float(cost["unfulfilled_penalty_per_unit"])

    def shipment_cost(
        self,
        distance_km: float,
        line_count: int,
        duration_minutes: float | None = None,
    ) -> float:
        duration_cost = (duration_minutes or 0.0) * self.cost_per_minute
        return (
            self.shipment_fixed_cost
            + distance_km * self.cost_per_km
            + duration_cost
            + line_count * self.handling_cost_per_line
        )

    def assignment_cost(self, assignment: ShipmentAssignment) -> float:
        return self.shipment_cost(
            assignment.distance_km, len(assignment.items), assignment.duration_minutes
        )

    def order_logistics_cost(self, assignments: list[ShipmentAssignment]) -> float:
        total = sum(self.assignment_cost(a) for a in assignments)
        if len(assignments) > 1:
            total += self.split_penalty
        return round(total, 2)

    def unfulfilled_penalty(self, items: list[OrderItem]) -> float:
        return round(sum(i.quantity for i in items) * self.unfulfilled_penalty_per_unit, 2)
