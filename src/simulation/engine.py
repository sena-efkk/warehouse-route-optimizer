"""Sprint 13 - chronological simulation engine.

Flow:
    initial inventory snapshot
      -> order 1 (in created_at order)
      -> strategy.source(order)
      -> inventory consumption applied
      -> order 2 ...

Every strategy run receives a FRESH copy of the initial inventory, so one
strategy's consumption never leaks into another strategy's run.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from src.config.config import Config
from src.distance.base import IDistanceProvider
from src.domain.models import Customer, Order, SourcingResult, Warehouse
from src.simulation.cost import CostModel
from src.simulation.inventory import InventoryState
from src.simulation.restock import maybe_restock
from src.sourcing.base import SourcingContext, SourcingStrategy


@dataclass
class SimulationRun:
    strategy: str
    results: dict[str, SourcingResult] = field(default_factory=dict)
    final_inventory: dict[tuple[str, str], int] = field(default_factory=dict)
    orders_processed: int = 0


class SimulationEngine:
    def __init__(
        self,
        config: Config,
        warehouses: list[Warehouse],
        customers: list[Customer],
        orders: list[Order],
        initial_inventory: InventoryState,
        distance_provider: IDistanceProvider,
        routing_builder=None,
        products: dict[str, object] | None = None,
    ):
        self.config = config
        self.warehouses = warehouses
        self.customers_by_id = {c.customer_id: c for c in customers}
        self.orders = sorted(orders, key=lambda o: o.created_at)
        self.initial_inventory = initial_inventory
        self.distance_provider = distance_provider
        self.routing_builder = routing_builder  # callable(order, customer) -> dict[wid, DistanceInfo] | None
        self.products = products or {}

    def run(self, strategy: SourcingStrategy) -> SimulationRun:
        inventory = self.initial_inventory.copy()
        cost_model = CostModel(self.config)
        run = SimulationRun(strategy=strategy.name)

        restock_enabled = bool(self.config.get("restocking.enabled", False))
        last_restock_day: int | None = None

        for order in self.orders:
            customer = self.customers_by_id[order.customer_id]

            distance_info: dict[str, object] = {}
            if self.routing_builder is not None:
                distance_info = self.routing_builder(order, customer) or {}

            ctx = SourcingContext(
                warehouses=self.warehouses,
                inventory=inventory,
                distance_provider=self.distance_provider,
                cost_model=cost_model,
                config=self.config,
                distance_info=distance_info,
                products=self.products,
                customer=customer,
            )

            result = strategy.source(order, customer, ctx)
            run.results[order.order_id] = result

            for assignment in result.assignments:
                for item in assignment.items:
                    inventory.consume(assignment.warehouse_id, item.sku, item.quantity)

            if restock_enabled:
                day = order.created_at.date()
                if last_restock_day is None or (day - last_restock_day).days >= int(self.config.get("restocking.interval_days", 7)):
                    maybe_restock(inventory, self.config, self.warehouses)
                    last_restock_day = day

        run.final_inventory = inventory.snapshot()
        run.orders_processed = len(self.orders)
        return run
