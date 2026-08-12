"""Sourcing strategies - Strategy Pattern over a shared interface."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from src.config.config import Config
from src.distance.base import IDistanceProvider
from src.domain.models import Customer, Order, SourcingResult, Warehouse
from src.simulation.cost import CostModel
from src.simulation.inventory import InventoryState


@dataclass
class SourcingContext:
    warehouses: list[Warehouse]
    inventory: InventoryState
    distance_provider: IDistanceProvider
    cost_model: CostModel
    config: Config
    # optional rich per-warehouse distance info (road routing mode)
    distance_info: dict[str, object] = field(default_factory=dict)

    def distance_km(self, warehouse_id: str, customer: Customer) -> float:
        info = self.distance_info.get(warehouse_id)
        if info is not None:
            return float(info.distance_km)
        wh = self.warehouse_by_id(warehouse_id)
        return self.distance_provider.distance(customer.location, wh.location)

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
