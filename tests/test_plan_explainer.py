"""Phase 5 - plan explainability tests (spec 39 items 20-23)."""

from __future__ import annotations

from datetime import datetime

import pytest

from src.config.config import load_config
from src.distance.base import DistanceInfo
from src.distance.haversine import HaversineDistanceProvider
from src.domain.models import Customer, InventoryRecord, Order, OrderItem, Product, Warehouse
from src.inventory.models import WarehouseInventory
from src.explainability.reason_codes import ReasonCode
from src.explainability.plan_explainer import compare_plans, explain_plan
from src.simulation.cost import CostModel
from src.simulation.inventory import InventoryState
from src.sourcing.base import SourcingContext
from src.sourcing.plan_generator import generate_plans

KALEM, KAGIT = "SKU1", "SKU4"


@pytest.fixture()
def ctx():
    warehouses = [
        Warehouse("A", "Depo A", 40.000, 29.000, "SATELLITE"),
        Warehouse("B", "Depo B", 40.010, 29.010, "SATELLITE"),
        Warehouse("C", "Depo C", 40.100, 29.100, "SATELLITE"),
    ]
    inventory = InventoryState(
        [
            InventoryRecord("A", KALEM, 3),
            InventoryRecord("B", KAGIT, 3), InventoryRecord("B", KALEM, 8),
            InventoryRecord("C", KALEM, 3), InventoryRecord("C", KAGIT, 3),
        ],
        placement=[
            WarehouseInventory("B", KALEM, on_hand=8, safety_stock=2),
            WarehouseInventory("C", KALEM, on_hand=3, safety_stock=2),
            WarehouseInventory("C", KAGIT, on_hand=3, safety_stock=1),
        ],
    )
    config = load_config().with_overrides(
        {"inventory": {"scarcity_penalty_weight": 60.0, "scarcity_abc_multipliers": {"A": 4.0, "B": 2.0, "C": 1.0}}}
    )
    products = {sku: Product(sku, "KIRTASIYE", "A" if sku == KALEM else "B", 0.8, 0.1, 0.1) for sku in [KALEM, KAGIT]}
    return SourcingContext(
        warehouses=warehouses, inventory=inventory,
        distance_provider=HaversineDistanceProvider(), cost_model=CostModel(config),
        config=config,
        distance_info={"A": DistanceInfo(distance_km=2.0), "B": DistanceInfo(distance_km=12.0), "C": DistanceInfo(distance_km=8.0)},
        products=products,
    )


def _order():
    return Order("O", "C1", datetime(2025, 1, 1), [OrderItem(KALEM, 2), OrderItem(KAGIT, 2)], "STANDARD")


def _customer():
    return Customer("C1", 40.005, 29.005, "TEST")


class TestPlanExplanation:
    def test_insufficient_stock_for_partial_candidate(self, ctx):
        order, customer = _order(), _customer()
        plans = generate_plans(order, customer, ctx)
        b_plan = next(p for p in plans if p.warehouses_used == ["B"])
        c_plan = next(p for p in plans if p.warehouses_used == ["C"])
        explanation = explain_plan(b_plan, order, customer, ctx, alternatives=[c_plan])
        # C is closer (8 vs 12 km) yet B wins on total cost / stock risk
        assert ReasonCode.LOWER_TOTAL_COST in explanation.reasons
        assert ReasonCode.LOWER_STOCK_RISK in explanation.reasons or ReasonCode.FULL_BASKET_SINGLE_WAREHOUSE in explanation.reasons
        assert any("safety stock" in b for b in explanation.warnings) or explanation.plan.inventory_risk <= c_plan.inventory_risk

    def test_preserved_safety_stock_reason(self, ctx):
        order, customer = _order(), _customer()
        plans = generate_plans(order, customer, ctx)
        assert plans[0].warehouses_used == ["B"]
        c_plan = next(p for p in plans if p.warehouses_used == ["C"])
        explanation = explain_plan(plans[0], order, customer, ctx, alternatives=[c_plan])
        assert ReasonCode.PRESERVED_CRITICAL_STOCK in explanation.reasons or ReasonCode.LOWER_STOCK_RISK in explanation.reasons
        # C's kalem breaches safety: its risk must exceed B's
        assert c_plan.inventory_risk > plans[0].inventory_risk

    def test_avoided_split_reason(self):
        from src.domain.models import OrderItem as OI

        warehouses = [Warehouse("W1", "W1", 40.0, 29.0, "SATELLITE"), Warehouse("W2", "W2", 40.1, 29.1, "SATELLITE"), Warehouse("W3", "W3", 40.2, 29.2, "HUB")]
        inv = InventoryState(
            [InventoryRecord("W1", "S1", 10), InventoryRecord("W2", "S2", 10), InventoryRecord("W3", "S1", 10), InventoryRecord("W3", "S2", 10)]
        )
        config = load_config()
        ctx = SourcingContext(
            warehouses=warehouses, inventory=inv, distance_provider=HaversineDistanceProvider(),
            cost_model=CostModel(config), config=config,
            distance_info={"W1": DistanceInfo(distance_km=3.0), "W2": DistanceInfo(distance_km=4.0), "W3": DistanceInfo(distance_km=5.0)},
        )
        order = Order("O", "C1", datetime(2025, 1, 1), [OI("S1", 1), OI("S2", 1)])
        customer = Customer("C1", 40.005, 29.005, "TEST")
        plans = generate_plans(order, customer, ctx)
        # W3 single (1 shipment, 1 split=0) vs W1+W2 combination
        singles = [p for p in plans if p.source == "SINGLE"]
        combos = [p for p in plans if p.source == "COMBINATION"]
        assert singles and combos
        explanation = explain_plan(singles[0], order, customer, ctx, alternatives=combos)
        assert ReasonCode.AVOIDED_ORDER_SPLIT in explanation.reasons

    def test_ranking_explanation_consistent_with_costs(self, ctx):
        order, customer = _order(), _customer()
        plans = generate_plans(order, customer, ctx)
        comparison = compare_plans(plans[0], plans[1], order, customer, ctx)
        # narrative numbers must match the actual totals
        diff = plans[1].total_cost - plans[0].total_cost
        assert abs(comparison["difference"] - diff) < 0.5
        # anlati Turkce sayi bicimi kullanir (binlik '.', ondalik ',')
        narrative = comparison["narrative"]
        tr_number = f"{diff:,.1f}".replace(",", "\x00").replace(".", ",").replace("\x00", ".")
        assert tr_number in narrative, f"{tr_number!r} not in {narrative!r}"
        # metric table contains the real totals
        totals = [r for r in comparison["rows"] if r["Metrik"].startswith("TOPLAM MALİYET")]
        assert totals and float(totals[0]["#1 (seçilen)"]) == plans[0].total_cost
        assert float(totals[0]["#2 (alternatif)"]) == plans[1].total_cost
        # her satirda fark sutunu olmali (yonetici okunabilirligi)
        assert all("Fark" in r for r in comparison["rows"])
