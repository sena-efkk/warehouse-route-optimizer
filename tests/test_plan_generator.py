"""Phase 4 - plan generation & ranking tests (spec 39 items 10-15, 40)."""

from __future__ import annotations

from datetime import datetime

import pytest

from src.config.config import load_config
from src.distance.base import DistanceInfo
from src.distance.haversine import HaversineDistanceProvider
from src.domain.models import Customer, InventoryRecord, Order, OrderItem, Product, Warehouse
from src.inventory.models import WarehouseInventory
from src.simulation.cost import CostModel
from src.simulation.inventory import InventoryState
from src.sourcing.base import SourcingContext
from src.sourcing.candidate_selector import select_candidates
from src.sourcing.plan_generator import generate_partial_report, generate_plans

KALEM, KITAP, DEFTER, KAGIT, MAKAS = "SKU1", "SKU2", "SKU3", "SKU4", "SKU5"
PEN_PENALTY = 60.0 * 4.0  # scarcity weight x A-multiplier


def _make_ctx(warehouses, inventory, info, config=None):
    config = config or load_config().with_overrides(
        {"inventory": {"scarcity_penalty_weight": 60.0, "scarcity_abc_multipliers": {"A": 4.0, "B": 2.0, "C": 1.0}}}
    )
    products = {sku: Product(sku, "KIRTASIYE", "A" if sku == KALEM else "B", 0.8, 0.1, 0.1) for sku in [KALEM, KITAP, DEFTER, KAGIT, MAKAS]}
    return SourcingContext(
        warehouses=warehouses, inventory=inventory,
        distance_provider=HaversineDistanceProvider(), cost_model=CostModel(config),
        config=config, distance_info=info, products=products,
    )


class TestABCPlans:
    """Spec 40 acceptance: B and C FULL, A PARTIAL; ranking by cost; A not a valid plan."""

    @pytest.fixture()
    def ctx(self):
        warehouses = [
            Warehouse("A", "Depo A", 40.000, 29.000, "SATELLITE"),
            Warehouse("B", "Depo B", 40.010, 29.010, "SATELLITE"),
            Warehouse("C", "Depo C", 40.100, 29.100, "SATELLITE"),
        ]
        inventory = InventoryState(
            [
                InventoryRecord("A", KALEM, 3), InventoryRecord("A", KITAP, 5), InventoryRecord("A", DEFTER, 2),
                InventoryRecord("B", KAGIT, 3), InventoryRecord("B", KALEM, 8), InventoryRecord("B", KITAP, 10),
                InventoryRecord("C", MAKAS, 6), InventoryRecord("C", KALEM, 3), InventoryRecord("C", KAGIT, 3),
            ],
            placement=[
                WarehouseInventory("A", KALEM, on_hand=3, safety_stock=2),
                WarehouseInventory("B", KALEM, on_hand=8, safety_stock=2),
                WarehouseInventory("C", KALEM, on_hand=3, safety_stock=2),
                WarehouseInventory("C", KAGIT, on_hand=3, safety_stock=1),
            ],
        )
        # B 12 km, C 8 km (closer!), A 2 km
        info = {"A": DistanceInfo(distance_km=2.0), "B": DistanceInfo(distance_km=12.0), "C": DistanceInfo(distance_km=8.0)}
        ctx = _make_ctx(warehouses, inventory, info)
        return ctx

    def test_classifications(self, ctx):
        order = Order("O", "C1", datetime(2025, 1, 1), [OrderItem(KALEM, 2), OrderItem(KAGIT, 2)])
        customer = Customer("C1", 40.005, 29.005, "TEST")
        report = generate_partial_report(order, customer, ctx)
        by_id = {r["warehouse_id"]: r for r in report}
        assert by_id["A"]["classification"] == "PARTIAL"
        assert by_id["B"]["classification"] == "FULL"
        assert by_id["C"]["classification"] == "FULL"
        # A stock after order: kalem 3->1, kagit yok
        assert by_id["A"]["stock_after"][KALEM] == 1
        assert by_id["A"]["stock_after"][KAGIT] == 0

    def test_c_breaches_safety_so_b_ranks_first_despite_farther(self, ctx):
        order = Order("O", "C1", datetime(2025, 1, 1), [OrderItem(KALEM, 2), OrderItem(KAGIT, 2)])
        customer = Customer("C1", 40.005, 29.005, "TEST")
        plans = generate_plans(order, customer, ctx)
        # B is #1 overall (single); C single plan exists; both are valid singles
        singles = {tuple(p.warehouses_used): p for p in plans if p.source == "SINGLE"}
        assert ("B",) in singles and ("C",) in singles
        assert plans[0].warehouses_used == ["B"]
        assert plans[0].total_cost < singles[("C",)].total_cost
        # C is closer but breaches kalem safety stock
        c_plan = singles[("C",)]
        assert c_plan.inventory_risk >= PEN_PENALTY
        assert plans[0].inventory_risk < c_plan.inventory_risk

    def test_a_is_not_a_valid_plan(self, ctx):
        order = Order("O", "C1", datetime(2025, 1, 1), [OrderItem(KALEM, 2), OrderItem(KAGIT, 2)])
        customer = Customer("C1", 40.005, 29.005, "TEST")
        plans = generate_plans(order, customer, ctx)
        # A must never appear as a SINGLE (full-basket) plan
        assert all(p.warehouses_used != ["A"] for p in plans)
        assert all(not (p.source == "SINGLE" and "A" in p.warehouses_used) for p in plans)


class TestRankingRules:
    def test_same_route_cost_better_stock_health_wins(self):
        warehouses = [Warehouse("W1", "W1", 0, 0, "SATELLITE"), Warehouse("W2", "W2", 0, 0, "SATELLITE")]
        inv = InventoryState(
            [InventoryRecord("W1", "S1", 3), InventoryRecord("W2", "S1", 50)],
            placement=[
                WarehouseInventory("W1", "S1", on_hand=3, safety_stock=3),
                WarehouseInventory("W2", "S1", on_hand=50, safety_stock=10),
            ],
        )
        # identical route economics -> stock health must decide
        info = {"W1": DistanceInfo(distance_km=10.0), "W2": DistanceInfo(distance_km=10.0)}
        ctx = _make_ctx(warehouses, inv, info)
        order = Order("O", "C1", datetime(2025, 1, 1), [OrderItem("S1", 1)])
        customer = Customer("C1", 40.0, 29.0, "TEST")
        plans = generate_plans(order, customer, ctx)
        assert plans[0].warehouses_used == ["W2"]  # W1 would breach safety stock
        assert plans[0].inventory_risk == 0
        assert plans[1].warehouses_used == ["W1"]
        assert plans[1].inventory_risk > 0

    def test_same_stock_health_cheaper_route_wins(self):
        warehouses = [Warehouse("W1", "W1", 0, 0, "SATELLITE"), Warehouse("W2", "W2", 0, 0, "HUB")]
        inv = InventoryState([InventoryRecord("W1", "S1", 50), InventoryRecord("W2", "S1", 50)])
        info = {"W1": DistanceInfo(distance_km=5.0), "W2": DistanceInfo(distance_km=30.0)}
        ctx = _make_ctx(warehouses, inv, info)
        order = Order("O", "C1", datetime(2025, 1, 1), [OrderItem("S1", 1)])
        customer = Customer("C1", 40.0, 29.0, "TEST")
        plans = generate_plans(order, customer, ctx)
        assert plans[0].warehouses_used == ["W1"]
        assert plans[0].route_cost < plans[1].route_cost

    def test_closer_but_risky_warehouse_loses(self):
        warehouses = [Warehouse("NEAR", "NEAR", 0, 0, "SATELLITE"), Warehouse("FAR", "FAR", 0, 0, "HUB")]
        inv = InventoryState(
            [InventoryRecord("NEAR", "S1", 4), InventoryRecord("FAR", "S1", 400)],
            placement=[
                WarehouseInventory("NEAR", "S1", on_hand=4, safety_stock=4),
                WarehouseInventory("FAR", "S1", on_hand=400, safety_stock=60),
            ],
        )
        info = {"NEAR": DistanceInfo(distance_km=2.0), "FAR": DistanceInfo(distance_km=15.0)}
        ctx = _make_ctx(warehouses, inv, info)
        order = Order("O", "C1", datetime(2025, 1, 1), [OrderItem("S1", 1)])
        customer = Customer("C1", 40.0, 29.0, "TEST")
        plans = generate_plans(order, customer, ctx)
        assert plans[0].warehouses_used == ["FAR"]
        # NEAR is 13 km closer yet loses because any use breaches its safety stock

    def test_split_plan_generated_when_needed(self):
        warehouses = [
            Warehouse("W1", "W1", 40.0, 29.0, "SATELLITE"),
            Warehouse("W2", "W2", 40.1, 29.1, "SATELLITE"),
        ]
        inv = InventoryState([InventoryRecord("W1", "S1", 10), InventoryRecord("W2", "S2", 10)])
        info = {"W1": DistanceInfo(distance_km=5.0), "W2": DistanceInfo(distance_km=6.0)}
        ctx = _make_ctx(warehouses, inv, info)
        order = Order("O", "C1", datetime(2025, 1, 1), [OrderItem("S1", 1), OrderItem("S2", 1)])
        customer = Customer("C1", 40.005, 29.005, "TEST")
        plans = generate_plans(order, customer, ctx)
        assert len(plans) == 1  # only the W1+W2 combination covers the basket
        assert plans[0].source == "COMBINATION"
        assert plans[0].shipments == 2
        assert plans[0].split_cost > 0
        assert plans[0].coverage == 1.0
