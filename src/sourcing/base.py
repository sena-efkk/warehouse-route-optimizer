"""Sourcing strategies - Strategy Pattern over a shared interface."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from src.config.config import Config
from src.distance.base import IDistanceProvider
from src.domain.models import Customer, Order, OrderItem, ShipmentAssignment, SourcingResult, Warehouse
from src.simulation.cost import CostModel
from src.simulation.inventory import InventoryState


def build_assignment(
    ctx: SourcingContext, customer: Customer, warehouse_id: str, items: list[OrderItem], order: Order
) -> ShipmentAssignment:
    """Create a fully-priced ShipmentAssignment (v2 cost components)."""
    assignment = ShipmentAssignment(
        warehouse_id=warehouse_id,
        items=items,
        distance_km=round(ctx.distance_km(warehouse_id, customer), 3),
        duration_minutes=ctx.duration_minutes(warehouse_id),
        route_provider=getattr(ctx.distance_info.get(warehouse_id), "provider", "") if ctx.distance_info else "",
        toll_cost=ctx.toll_cost(warehouse_id),
    )
    for item in items:
        assignment.scarcity_cost += ctx.cost_model.scarcity_penalty(
            ctx.inventory, warehouse_id, item.sku, item.quantity, ctx.abc_segment(item.sku)
        )
        assignment.holding_cost += ctx.cost_model.inventory_holding_cost(
            ctx.inventory, warehouse_id, item.sku, item.quantity
        )
    assignment.sla_cost = ctx.cost_model.sla_penalty(assignment.duration_minutes, order.service_level)
    assignment.scarcity_cost = round(assignment.scarcity_cost, 2)
    assignment.holding_cost = round(assignment.holding_cost, 2)
    assignment.estimated_cost = round(
        ctx.cost_model.assignment_cost(assignment)
        + assignment.scarcity_cost
        + assignment.sla_cost
        + assignment.holding_cost,
        2,
    )
    return assignment


@dataclass
class SourcingContext:
    warehouses: list[Warehouse]
    inventory: InventoryState
    distance_provider: IDistanceProvider
    cost_model: CostModel
    config: Config
    # optional rich per-warehouse distance info (road routing mode)
    distance_info: dict[str, object] = field(default_factory=dict)
    # optional products by sku (needed for ABC-aware scarcity penalties)
    products: dict[str, object] = field(default_factory=dict)

    def distance_km(self, warehouse_id: str, customer: Customer) -> float:
        info = self.distance_info.get(warehouse_id)
        if info is not None:
            return float(info.distance_km)
        wh = self.warehouse_by_id(warehouse_id)
        return self.distance_provider.distance(customer.location, wh.location)

    def duration_minutes(self, warehouse_id: str) -> float | None:
        info = self.distance_info.get(warehouse_id)
        if info is not None:
            return getattr(info, "duration_minutes", None)
        return None

    def toll_cost(self, warehouse_id: str) -> float | None:
        info = self.distance_info.get(warehouse_id)
        if info is not None:
            return getattr(info, "toll_cost", None)
        return None

    def abc_segment(self, sku: str) -> str:
        product = self.products.get(sku)
        return getattr(product, "abc_segment", "C") if product else "C"

    def warehouse_by_id(self, warehouse_id: str) -> Warehouse:
        for w in self.warehouses:
            if w.warehouse_id == warehouse_id:
                return w
        raise KeyError(f"unknown warehouse: {warehouse_id}")


class SourcingStrategy(ABC):
    name: str = "strategy"

    @abstractmethod
    def source(self, order: Order, customer: Customer, ctx: SourcingContext) -> SourcingResult:
        """Decide which warehouses fulfil which order lines.

        MUST NOT mutate `ctx.inventory`; the simulation engine applies
        consumption afterwards based on the returned assignments.
        """
