"""Sprint 15 / 31 + v2 - granular cost engine.

Total Fulfillment Cost =
    Dispatch Cost
  + Distance Cost
  + Toll Cost            (UNKNOWN_TOLL_COST -> toll_default)
  + Driver/Time Cost
  + Picking Cost
  + Packaging Cost
  + Split Cost
  + Inventory Holding Cost
  + Stock Scarcity Penalty   (soft safety-stock violation)
  + SLA Penalty
  + Unfulfilled Penalty

All coefficients are SIMULATION ASSUMPTIONS (config/cost in simulation.yaml),
never presented as real Özdilek tariffs.

Backward compatibility: if the granular dispatch/packaging keys are absent,
shipment_fixed_cost is used as the whole fixed shipment charge.
"""

from __future__ import annotations

from src.config.config import Config
from src.domain.models import OrderItem, ShipmentAssignment
from src.simulation.inventory import InventoryState


class CostModel:
    def __init__(self, config: Config):
        cost = config.section("cost")
        self.cost_per_km = float(cost["cost_per_km"])
        self.cost_per_minute = float(cost.get("cost_per_minute", 0.0))
        self.handling_cost_per_line = float(cost.get("handling_cost_per_line", 0.0))
        self.split_penalty = float(cost["split_penalty"])
        self.unfulfilled_penalty_per_unit = float(cost["unfulfilled_penalty_per_unit"])

        # v2 granular components (fall back to legacy fixed shipment cost)
        self.dispatch_cost = float(cost.get("dispatch_cost", cost.get("shipment_fixed_cost", 30.0)))
        self.packaging_cost = float(cost.get("packaging_cost_per_shipment", 0.0))
        self.picking_cost_per_line = float(cost.get("picking_cost_per_line", 0.0))
        self.driver_cost_per_minute = float(cost.get("driver_cost_per_hour", 0.0)) / 60.0
        self.toll_default = float(cost.get("toll_default", 0.0))
        self.sla_penalty_per_minute = float(cost.get("sla_penalty_per_minute", 0.0))
        self.inventory_holding_per_unit = float(cost.get("inventory_holding_cost_per_unit", 0.0))

        self.scarcity_penalty_weight = float(config.get("inventory.scarcity_penalty_weight", 60.0))
        self.scarcity_abc_multipliers = config.section("inventory.scarcity_abc_multipliers")
        self.express_max_minutes = float(config.get("orders.express_max_minutes", 60.0))
        self.standard_max_minutes = float(config.get("orders.standard_max_minutes", 240.0))

    # ---- shipment level --------------------------------------------------
    def shipment_cost(
        self,
        distance_km: float,
        line_count: int,
        duration_minutes: float | None = None,
        toll_cost: float | None = None,
    ) -> float:
        duration = duration_minutes or 0.0
        toll = toll_cost if toll_cost is not None else self.toll_default
        return (
            self.dispatch_cost
            + self.packaging_cost
            + distance_km * self.cost_per_km
            + duration * (self.cost_per_minute + self.driver_cost_per_minute)
            + line_count * (self.handling_cost_per_line + self.picking_cost_per_line)
            + toll
        )

    def assignment_cost(self, assignment: ShipmentAssignment) -> float:
        return self.shipment_cost(
            assignment.distance_km, len(assignment.items), assignment.duration_minutes,
            getattr(assignment, "toll_cost", None),
        )

    def split_cost(self, shipment_count: int) -> float:
        """Parcalama cezasi: her EK sevkiyat icin bir kez.

        Tek kaynak: optimizer amac fonksiyonu, plan siralamasi ve raporlanan
        maliyet ayni formulu kullanmak ZORUNDA - aksi halde optimize edilen ile
        raporlanan maliyet birbirini tutmaz (3 sevkiyatta 15 vs 30 birim fark).
        """
        return self.split_penalty * max(0, shipment_count - 1)

    def order_logistics_cost(self, assignments: list[ShipmentAssignment]) -> float:
        total = sum(a.estimated_cost for a in assignments)
        total += self.split_cost(len(assignments))
        return round(total, 2)

    # ---- penalties -------------------------------------------------------
    def unfulfilled_penalty(self, items: list[OrderItem]) -> float:
        return round(sum(i.quantity for i in items) * self.unfulfilled_penalty_per_unit, 2)

    def scarcity_penalty(self, inventory: InventoryState, warehouse_id: str, sku: str, quantity: int, abc_segment: str = "C") -> float:
        """Soft penalty for consuming stock that would breach safety stock."""
        breach = inventory.breach_units(warehouse_id, sku, quantity)
        if breach <= 0:
            return 0.0
        multiplier = float(self.scarcity_abc_multipliers.get(abc_segment, 1.0))
        return round(breach * self.scarcity_penalty_weight * multiplier, 2)

    def sla_penalty(self, duration_minutes: float | None, service_level: str = "STANDARD") -> float:
        if duration_minutes is None:
            return 0.0
        limit = self.express_max_minutes if service_level == "EXPRESS" else self.standard_max_minutes
        if self.sla_penalty_per_minute <= 0:
            return 0.0
        return round(max(0.0, duration_minutes - limit) * self.sla_penalty_per_minute, 2)

    def inventory_holding_cost(self, inventory: InventoryState, warehouse_id: str, sku: str, quantity: int) -> float:
        unit = inventory.unit_inventory_cost(warehouse_id, sku)
        return round(quantity * unit * self.inventory_holding_per_unit, 3)

    # ---- contribution margin (Sprint 23) --------------------------------
    @staticmethod
    def contribution_margin(revenue: float, cogs: float, logistics_cost: float) -> float:
        """Contribution = Revenue - COGS - FulfillmentCost. NOT profit."""
        return revenue - cogs - logistics_cost

    def order_contribution(self, products_by_sku: dict, items: list[OrderItem], logistics_cost: float) -> float:
        revenue = sum(products_by_sku[i.sku].sale_price * i.quantity for i in items)
        cogs = sum(products_by_sku[i.sku].unit_cost * i.quantity for i in items)
        return self.contribution_margin(revenue, cogs, logistics_cost)
