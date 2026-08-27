"""Sourcing strategy behaviour tests (including optimizer validation)."""

from __future__ import annotations

from datetime import datetime

from src.config.config import Config, load_config
from src.distance.base import DistanceInfo
from src.distance.haversine import HaversineDistanceProvider
from src.domain.models import (
    Customer,
    GeoPoint,
    InventoryRecord,
    Order,
    OrderItem,
    Product,
    Warehouse,
)
from src.simulation.cost import CostModel
from src.simulation.inventory import InventoryState
from src.sourcing.base import SourcingContext
from src.sourcing.greedy_sourcing import GreedyStrategy
from src.sourcing.nearest_warehouse import NearestAvailableStrategy
from src.sourcing.optimization_sourcing import OptimizationStrategy

STRATEGIES = [NearestAvailableStrategy(), GreedyStrategy(), OptimizationStrategy()]


def make_ctx(
    warehouses,
    inventory,
    config=None,
    distance_info: dict[str, DistanceInfo] | None = None,
):
    config = config or load_config()
    return SourcingContext(
        warehouses=warehouses,
        inventory=inventory,
        distance_provider=HaversineDistanceProvider(),
        cost_model=CostModel(config),
        config=config,
        distance_info=distance_info or {},
    )


def make_order(items):
    return Order("O1", "C1", datetime(2025, 1, 1), [OrderItem(s, q) for s, q in items])


class TestSingleWarehouse:
    def test_no_unnecessary_split_when_one_warehouse_covers(self):
        warehouses = [
            Warehouse("W1", "A", 40.10, 29.00, "HUB"),
            Warehouse("W2", "B", 40.30, 29.30, "SATELLITE"),
        ]
        inventory = InventoryState(
            [
                InventoryRecord("W1", "SKU1", 5),
                InventoryRecord("W1", "SKU2", 5),
                InventoryRecord("W2", "SKU1", 5),
                InventoryRecord("W2", "SKU2", 5),
            ]
        )
        customer = Customer("C1", 40.11, 29.01, "TEST")
        order = make_order([("SKU1", 2), ("SKU2", 1)])
        ctx = make_ctx(warehouses, inventory)

        for strategy in STRATEGIES:
            result = strategy.source(order, customer, ctx)
            assert result.fulfilled, strategy.name
            assert result.warehouse_count == 1, (
                f"{strategy.name} split unnecessarily: {result.assignments}"
            )
            assert result.assignments[0].warehouse_id == "W1"


class TestMultiWarehouseSplit:
    def test_multiple_warehouses_used_when_needed(self):
        warehouses = [
            Warehouse("W1", "A", 40.10, 29.00, "HUB"),
            Warehouse("W2", "B", 40.30, 29.30, "SATELLITE"),
        ]
        inventory = InventoryState(
            [
                InventoryRecord("W1", "SKU1", 5),
                InventoryRecord("W2", "SKU2", 5),
            ]
        )
        customer = Customer("C1", 40.11, 29.01, "TEST")
        order = make_order([("SKU1", 1), ("SKU2", 1)])
        ctx = make_ctx(warehouses, inventory)

        for strategy in STRATEGIES:
            result = strategy.source(order, customer, ctx)
            assert result.fulfilled, strategy.name
            assert result.warehouse_count == 2, strategy.name
            skus_from = {a.warehouse_id: [i.sku for i in a.items] for a in result.assignments}
            assert "SKU1" in skus_from["W1"]
            assert "SKU2" in skus_from["W2"]


class TestNoStock:
    def test_nothing_shipped_without_stock(self):
        warehouses = [Warehouse("W1", "A", 40.10, 29.00, "HUB")]
        inventory = InventoryState([InventoryRecord("W1", "SKU1", 1)])
        customer = Customer("C1", 40.11, 29.01, "TEST")
        order = make_order([("SKU1", 1), ("SKU999", 2)])
        ctx = make_ctx(warehouses, inventory)

        for strategy in STRATEGIES:
            result = strategy.source(order, customer, ctx)
            shipped = [(a.warehouse_id, i.sku) for a in result.assignments for i in a.items]
            assert not any(sku == "SKU999" for _, sku in shipped), strategy.name
            assert not result.fulfilled, strategy.name
            assert [i.sku for i in result.unfulfilled_items] == ["SKU999"]

    def test_optimizer_never_ships_beyond_stock(self):
        warehouses = [Warehouse("W1", "A", 40.10, 29.00, "HUB")]
        inventory = InventoryState([InventoryRecord("W1", "SKU1", 2)])
        customer = Customer("C1", 40.11, 29.01, "TEST")
        order = make_order([("SKU1", 5)])
        ctx = make_ctx(warehouses, inventory)
        result = OptimizationStrategy().source(order, customer, ctx)
        shipped = sum(i.quantity for a in result.assignments for i in a.items)
        assert shipped <= 2
        assert result.unfulfilled_items[0].quantity >= 3


class TestOptimizerValidation:
    """Hand-verifiable scenario proving the objective function works.

    A(5km): SKU1=1  B(7km): SKU2=1  C(30km): SKU1+SKU2
    costs: fixed=15, per_km=1.2, handling=2
      A+B with low split penalty  -> cheaper than C
      A+B with high split penalty -> more expensive than C
    """

    def _build(self, split_penalty: float):
        warehouses = [
            Warehouse("A", "Wh A", 0, 0, "HUB"),
            Warehouse("B", "Wh B", 0, 0, "SATELLITE"),
            Warehouse("C", "Wh C", 0, 0, "SATELLITE"),
        ]
        inventory = InventoryState(
            [
                InventoryRecord("A", "SKU1", 1),
                InventoryRecord("B", "SKU2", 1),
                InventoryRecord("C", "SKU1", 1),
                InventoryRecord("C", "SKU2", 1),
            ]
        )
        config = load_config().with_overrides(
            {
                "cost": {
                    "dispatch_cost": 15.0,
                    "packaging_cost_per_shipment": 0.0,
                    "picking_cost_per_line": 0.0,
                    "driver_cost_per_hour": 0.0,
                    "cost_per_km": 1.2,
                    "handling_cost_per_line": 2.0,
                    "split_penalty": split_penalty,
                }
            }
        )
        info = {
            "A": DistanceInfo(distance_km=5.0),
            "B": DistanceInfo(distance_km=7.0),
            "C": DistanceInfo(distance_km=30.0),
        }
        ctx = make_ctx(warehouses, inventory, config, info)
        customer = Customer("C1", 40.0, 29.0, "TEST")
        order = make_order([("SKU1", 1), ("SKU2", 1)])
        return ctx, customer, order

    def test_low_split_penalty_prefers_two_close_warehouses(self):
        ctx, customer, order = self._build(split_penalty=2.0)
        result = OptimizationStrategy().source(order, customer, ctx)
        ids = sorted(a.warehouse_id for a in result.assignments)
        assert ids == ["A", "B"], f"expected A+B, got {ids}"

    def test_high_split_penalty_prefers_consolidated_warehouse(self):
        ctx, customer, order = self._build(split_penalty=100.0)
        result = OptimizationStrategy().source(order, customer, ctx)
        ids = [a.warehouse_id for a in result.assignments]
        assert ids == ["C"], f"expected single warehouse C, got {ids}"

    def test_lexicographic_mode_minimizes_warehouse_count_first(self):
        ctx, customer, order = self._build(split_penalty=2.0)
        strategy = OptimizationStrategy(mode="warehouse_count_first")
        result = strategy.source(order, customer, ctx)
        assert result.warehouse_count == 1, result.assignments


class TestPartialFulfilmentConfig:
    def test_partial_mode_allows_partial_line_fill(self):
        warehouses = [Warehouse("W1", "A", 40.10, 29.00, "HUB")]
        inventory = InventoryState([InventoryRecord("W1", "SKU1", 2)])
        customer = Customer("C1", 40.11, 29.01, "TEST")
        order = make_order([("SKU1", 5)])
        config = load_config().with_overrides({"sourcing": {"require_full_line": False}})
        ctx = make_ctx(warehouses, inventory, config)
        result = GreedyStrategy().source(order, customer, ctx)
        shipped = sum(i.quantity for a in result.assignments for i in a.items)
        assert shipped == 2
        assert result.unfulfilled_items[0].quantity == 3
