"""Phase 2 - candidate selector tests."""

from __future__ import annotations

from datetime import datetime

import pytest

from src.config.config import load_config
from src.distance.haversine import HaversineDistanceProvider
from src.domain.models import Customer, InventoryRecord, Order, OrderItem, Warehouse
from src.inventory.models import WarehouseInventory
from src.simulation.cost import CostModel
from src.simulation.inventory import InventoryState
from src.sourcing.base import SourcingContext
from src.sourcing.candidate_selector import select_candidates


def _ctx(warehouses, inventory):
    config = load_config()
    return SourcingContext(
        warehouses=warehouses,
        inventory=inventory,
        distance_provider=HaversineDistanceProvider(),
        cost_model=CostModel(config),
        config=config,
    )


class TestCandidateSelector:
    def _setup(self):
        # W1 near but NONE, W2 near FULL, W3 far FULL, W4 mid PARTIAL, W5 far NONE
        warehouses = [
            Warehouse("W1", "W1", 40.000, 29.000, "SATELLITE"),
            Warehouse("W2", "W2", 40.010, 29.010, "SATELLITE"),
            Warehouse("W3", "W3", 40.500, 29.500, "HUB"),
            Warehouse("W4", "W4", 40.050, 29.050, "SATELLITE"),
            Warehouse("W5", "W5", 40.600, 29.600, "SATELLITE"),
        ]
        inventory = InventoryState(
            [
                InventoryRecord("W2", "S1", 5), InventoryRecord("W2", "S2", 5),
                InventoryRecord("W3", "S1", 50), InventoryRecord("W3", "S2", 50),
                InventoryRecord("W4", "S1", 2),
            ]
        )
        order = Order("O", "C", datetime(2025, 1, 1), [OrderItem("S1", 2), OrderItem("S2", 2)])
        customer = Customer("C", 40.005, 29.005, "TEST")
        return warehouses, inventory, order, customer

    def test_none_warehouses_excluded(self):
        warehouses, inventory, order, customer = self._setup()
        ctx = _ctx(warehouses, inventory)
        candidates = select_candidates(order, customer, ctx, candidate_count=6)
        ids = {c.warehouse_id for c in candidates}
        assert "W1" not in ids and "W5" not in ids
        assert "W2" in ids and "W3" in ids and "W4" in ids

    def test_full_warehouse_never_filtered_out(self):
        # many relevant partial warehouses, one far FULL -> FULL must survive
        warehouses = [
            Warehouse(f"P{i}", f"P{i}", 40.000 + i * 0.001, 29.000, "SATELLITE") for i in range(6)
        ]
        warehouses.append(Warehouse("FAR_FULL", "FAR", 41.000, 30.000, "HUB"))
        records = [InventoryRecord(f"P{i}", "S1", 1) for i in range(6)]
        records.append(InventoryRecord("FAR_FULL", "S1", 50))
        records.append(InventoryRecord("FAR_FULL", "S2", 50))
        inventory = InventoryState(records)
        order = Order("O", "C", datetime(2025, 1, 1), [OrderItem("S1", 2), OrderItem("S2", 2)])
        customer = Customer("C", 40.005, 29.005, "TEST")
        ctx = _ctx(warehouses, inventory)
        candidates = select_candidates(order, customer, ctx, candidate_count=4)
        ids = {c.warehouse_id for c in candidates}
        assert "FAR_FULL" in ids
        assert len(candidates) <= 4 + 3

    def test_candidate_limit_respected(self):
        warehouses, inventory, order, customer = self._setup()
        ctx = _ctx(warehouses, inventory)
        candidates = select_candidates(order, customer, ctx, candidate_count=2)
        assert len(candidates) <= 5  # 2 + up to 3 full extras
        assert candidates[0].is_full  # best coverage first

    def test_ordering_coverage_first_then_distance(self):
        warehouses, inventory, order, customer = self._setup()
        ctx = _ctx(warehouses, inventory)
        candidates = select_candidates(order, customer, ctx, candidate_count=6)
        assert candidates[0].warehouse_id == "W2"  # FULL + nearest full
        assert candidates[0].coverage_rate == 1.0
        rates = [c.coverage_rate for c in candidates]
        assert rates == sorted(rates, reverse=True)
