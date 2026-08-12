"""Inventory consumption, isolation and reproducibility tests."""

from __future__ import annotations

from datetime import datetime

from src.config.config import Config
from src.distance.haversine import HaversineDistanceProvider
from src.domain.models import InventoryRecord, Order, OrderItem
from src.simulation.engine import SimulationEngine
from src.simulation.inventory import InventoryState
from src.sourcing.greedy_sourcing import GreedyStrategy
from src.sourcing.nearest_warehouse import NearestAvailableStrategy
from src.sourcing.optimization_sourcing import OptimizationStrategy
from src.simulation.comparison import run_comparison


class TestInventoryConsumption:
    def test_order_fulfillment_decrements_stock(self, small_world, config):
        inv = small_world["inventory"]
        assert inv.get("W01", "SKU1") == 1
        inv.consume("W01", "SKU1", 1)
        assert inv.get("W01", "SKU1") == 0

    def test_consume_beyond_stock_raises(self, small_world):
        inv = small_world["inventory"]
        try:
            inv.consume("W01", "SKU1", 5)
            raise AssertionError("expected ValueError")
        except ValueError:
            pass

    def test_engine_applies_consumption(self, small_world, config):
        warehouses = small_world["warehouses"]
        customers = small_world["customers"]
        order = Order("O1", "C1", datetime(2025, 1, 1), [OrderItem("SKU1", 1)])
        inventory = InventoryState(
            [InventoryRecord(w.warehouse_id, "SKU1", 10) for w in warehouses]
        )
        engine = SimulationEngine(
            config, warehouses, customers, [order], inventory, HaversineDistanceProvider()
        )
        run = engine.run(NearestAvailableStrategy())
        assert run.results["O1"].fulfilled
        # W01 is nearest: its stock of SKU1 must have dropped by exactly 1
        assert engine.initial_inventory.get("W01", "SKU1") == 10
        assert run.final_inventory[("W01", "SKU1")] == 9


class TestIsolation:
    def test_strategy_a_changes_do_not_leak_into_strategy_b(self, dataset, config):
        before = dataset.inventory_state()
        strategies = [
            NearestAvailableStrategy(),
            GreedyStrategy(),
            OptimizationStrategy(mode=config.get("optimization.mode", "weighted")),
        ]
        comparison = run_comparison(
            config,
            dataset.warehouses,
            dataset.customers,
            dataset.orders,
            dataset.inventory_state(),
            strategies,
            HaversineDistanceProvider(),
        )
        assert comparison.metrics["NearestAvailable"].total_orders == len(dataset.orders)
        assert comparison.metrics["Greedy"].total_orders == len(dataset.orders)
        assert comparison.metrics["Optimizer"].total_orders == len(dataset.orders)

        # initial snapshot must be untouched after all runs
        after = dataset.inventory_state()
        assert before.snapshot() == after.snapshot()


class TestReproducibility:
    def test_same_seed_same_dataset(self, config):
        from src.data_generation.pipeline import generate_dataset

        d1 = generate_dataset(config, seed=7)
        d2 = generate_dataset(config, seed=7)
        assert [o.order_id for o in d1.orders] == [o.order_id for o in d2.orders]
        assert [o.items for o in d1.orders] == [o.items for o in d2.orders]
        assert [r.available_quantity for r in d1.inventory_records] == [
            r.available_quantity for r in d2.inventory_records
        ]
        assert [c.customer_id for c in d1.customers] == [c.customer_id for c in d2.customers]

    def test_different_seed_different_dataset(self, config):
        from src.data_generation.pipeline import generate_dataset

        d1 = generate_dataset(config, seed=7)
        d2 = generate_dataset(config, seed=8)
        assert [r.available_quantity for r in d1.inventory_records] != [
            r.available_quantity for r in d2.inventory_records
        ]


class TestInventoryCopy:
    def test_copy_is_independent(self):
        inv = InventoryState([InventoryRecord("W1", "S", 5)])
        inv2 = inv.copy()
        inv2.consume("W1", "S", 5)
        assert inv.get("W1", "S") == 5
        assert inv2.get("W1", "S") == 0
