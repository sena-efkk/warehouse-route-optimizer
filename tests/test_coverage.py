"""Coverage ranking tests (the user's 3-warehouse example, productized).

A depo: SKU1=3, SKU2=0    B depo: SKU1=8, SKU2=3    C depo: SKU1=3, SKU2=3
Sipariş: SKU1 x2 + SKU2 x2
B ve C tam karşılar (en ucuz olan önce), A kısmi karşılar (en sonda).
"""

from __future__ import annotations

from datetime import datetime

from src.config.config import load_config
from src.distance.base import DistanceInfo
from src.distance.haversine import HaversineDistanceProvider
from src.domain.models import Customer, InventoryRecord, Order, OrderItem, Product, Warehouse
from src.simulation.cost import CostModel
from src.simulation.inventory import InventoryState
from src.sourcing.base import SourcingContext
from src.sourcing.coverage import coverage_rows_for_order, least_cost_split


def _build():
    warehouses = [
        Warehouse("A", "Depo A", 40.000, 29.000, "SATELLITE"),
        Warehouse("B", "Depo B", 40.010, 29.010, "SATELLITE"),
        Warehouse("C", "Depo C", 40.100, 29.100, "SATELLITE"),
    ]
    inventory = InventoryState(
        [
            InventoryRecord("A", "SKU1", 3),
            InventoryRecord("B", "SKU1", 8), InventoryRecord("B", "SKU2", 3),
            InventoryRecord("C", "SKU1", 3), InventoryRecord("C", "SKU2", 3),
        ]
    )
    config = load_config()
    customer = Customer("C1", 40.005, 29.005, "TEST")
    products = {
        "SKU1": Product("SKU1", "KIRTASIYE", "A", 0.9, 0.1, 0.1),
        "SKU2": Product("SKU2", "KIRTASIYE", "B", 0.6, 0.1, 0.1),
    }
    info = {
        "A": DistanceInfo(distance_km=0.8),
        "B": DistanceInfo(distance_km=1.0),
        "C": DistanceInfo(distance_km=11.0),
    }
    ctx = SourcingContext(
        warehouses=warehouses, inventory=inventory,
        distance_provider=HaversineDistanceProvider(), cost_model=CostModel(config),
        config=config, distance_info=info, products=products,
    )
    order = Order("O1", "C1", datetime(2025, 1, 1), [OrderItem("SKU1", 2), OrderItem("SKU2", 2)], "STANDARD")
    return ctx, order, customer


class TestCoverageRanking:
    def test_full_coverage_first_and_cheapest_prioritized(self):
        ctx, order, customer = _build()
        rows = coverage_rows_for_order(order, customer, ctx)
        assert [r.warehouse_id for r in rows] == ["B", "C", "A"], [r.warehouse_id for r in rows]
        assert rows[0].coverage_rate == 1.0
        assert rows[0].rank_label.startswith("ÖNCELİKLİ")
        assert rows[1].coverage_rate == 1.0
        assert rows[2].coverage_rate == 0.5
        assert rows[2].rank_label.startswith("KISMİ")

    def test_item_quantity_checked_not_just_presence(self):
        # A has SKU1=3 (>=2) but SKU2=0 -> only half the units coverable
        ctx, order, customer = _build()
        rows = coverage_rows_for_order(order, customer, ctx)
        row_a = next(r for r in rows if r.warehouse_id == "A")
        stock, status = row_a.stock_cell("SKU2", 2)
        assert stock == 0 and status == "yok"
        stock1, status1 = row_a.stock_cell("SKU1", 2)
        assert stock1 == 3 and status1 == "tam"

    def test_partial_stock_flagged(self):
        ctx, order, customer = _build()
        # force partial: only 1 unit of SKU1 at A
        ctx.inventory.consume("A", "SKU1", 2)
        rows = coverage_rows_for_order(order, customer, ctx)
        row_a = next(r for r in rows if r.warehouse_id == "A")
        stock, status = row_a.stock_cell("SKU1", 2)
        assert stock == 1 and status == "kismi"

    def test_least_cost_split_covers_basket(self):
        ctx, order, customer = _build()
        # force a real split: A only SKU1, B only SKU2, C empty
        ctx.inventory.consume("B", "SKU1", 8)
        ctx.inventory.consume("C", "SKU1", 3)
        ctx.inventory.consume("C", "SKU2", 3)
        split = least_cost_split(order, customer, ctx)
        result = split["result"]
        assert result.fulfilled
        assert result.warehouse_count == 2  # SKU1 from A, SKU2 from B
        shipped = {a.warehouse_id: sum(i.quantity for i in a.items) for a in result.assignments}
        assert sum(shipped.values()) == 4
        assert set(shipped.keys()) == {"A", "B"}
        # no assignment may exceed stock
        for a in result.assignments:
            for item in a.items:
                assert ctx.inventory.on_hand(a.warehouse_id, item.sku) >= item.quantity
        # reasons present for every used warehouse
        assert len(split["reasons"]) == result.warehouse_count
