"""Phase 1 - availability tests + the A/B/C acceptance fixture (spec 40).

Fixture semantics:
    SKU1 = "Kalem", SKU2 = "Kitap", SKU3 = "Defter", SKU4 = "Kağıt", SKU5 = "Makas"

    A: Kalem 3, Kitap 5, Defter 2, Kağıt 0
    B: Kağıt 3, Kalem 8, Kitap 10
    C: Makas 6, Kalem 3, Kağıt 3

Order: Kalem x2, Kağıt x2  ->  A=PARTIAL, B=FULL, C=FULL
"""

from __future__ import annotations

import pytest

from src.domain.models import InventoryRecord, Order, OrderItem
from src.inventory.availability import (
    FulfillmentClass,
    ItemStockStatus,
    classify_all,
    classify_warehouse,
)
from src.inventory.models import WarehouseInventory
from src.simulation.inventory import InventoryState

KALEM, KITAP, DEFTER, KAGIT, MAKAS = "SKU1", "SKU2", "SKU3", "SKU4", "SKU5"


@pytest.fixture()
def abc_inventory() -> InventoryState:
    records = [
        InventoryRecord("A", KALEM, 3), InventoryRecord("A", KITAP, 5),
        InventoryRecord("A", DEFTER, 2),
        InventoryRecord("B", KAGIT, 3), InventoryRecord("B", KALEM, 8), InventoryRecord("B", KITAP, 10),
        InventoryRecord("C", MAKAS, 6), InventoryRecord("C", KALEM, 3), InventoryRecord("C", KAGIT, 3),
    ]
    placement = [
        WarehouseInventory("A", KALEM, on_hand=3, safety_stock=2),
        WarehouseInventory("B", KALEM, on_hand=8, safety_stock=2),
        WarehouseInventory("C", KALEM, on_hand=3, safety_stock=2),
        WarehouseInventory("C", KAGIT, on_hand=3, safety_stock=1),
    ]
    return InventoryState(records, placement=placement)


@pytest.fixture()
def abc_order() -> Order:
    return Order("O1", "C1", None, [OrderItem(KALEM, 2), OrderItem(KAGIT, 2)], "STANDARD")


class TestAcceptanceFixture:
    """Spec 40 - the A/B/C example must classify exactly as expected."""

    def test_classification(self, abc_inventory, abc_order):
        avails = {a.warehouse_id: a for a in classify_all(abc_inventory, ["A", "B", "C"], abc_order)}
        assert avails["A"].classification == FulfillmentClass.PARTIAL
        assert avails["B"].classification == FulfillmentClass.FULL
        assert avails["C"].classification == FulfillmentClass.FULL

    def test_a_is_not_a_valid_single_warehouse_plan(self, abc_inventory, abc_order):
        av = classify_warehouse(abc_inventory, "A", abc_order)
        assert not av.items[0].fully_covered or not av.items[1].fully_covered
        assert av.coverable_units < av.total_units
        # PARTIAL by definition cannot fulfil the whole basket alone
        assert av.classification != FulfillmentClass.FULL

    def test_b_post_order_stock(self, abc_inventory, abc_order):
        av = classify_warehouse(abc_inventory, "B", abc_order)
        kalem = av.item(KALEM)
        kagit = av.item(KAGIT)
        assert kalem.atp == 8 and kalem.remaining_stock == 6
        assert kagit.atp == 3 and kagit.remaining_stock == 1

    def test_c_breaches_safety_stock_for_kalem(self, abc_inventory, abc_order):
        av = classify_warehouse(abc_inventory, "C", abc_order)
        kalem = av.item(KALEM)
        assert kalem.remaining_stock == 1
        assert kalem.safety_stock == 2
        assert kalem.shortage == 1
        assert kalem.stock_status == ItemStockStatus.BELOW


class TestClassification:
    def test_full_found(self):
        inv = InventoryState([InventoryRecord("W1", "S1", 5), InventoryRecord("W1", "S2", 5)])
        order = Order("O", "C", None, [OrderItem("S1", 2), OrderItem("S2", 3)])
        av = classify_warehouse(inv, "W1", order)
        assert av.classification == FulfillmentClass.FULL
        assert av.coverage_rate == 1.0

    def test_partial_found(self):
        inv = InventoryState([InventoryRecord("W1", "S1", 5), InventoryRecord("W1", "S2", 1)])
        order = Order("O", "C", None, [OrderItem("S1", 2), OrderItem("S2", 3)])
        av = classify_warehouse(inv, "W1", order)
        assert av.classification == FulfillmentClass.PARTIAL
        assert av.coverable_units == 3

    def test_none_found(self):
        inv = InventoryState([InventoryRecord("W1", "S1", 0), InventoryRecord("W1", "S2", 0)])
        order = Order("O", "C", None, [OrderItem("S1", 2)])
        av = classify_warehouse(inv, "W1", order)
        assert av.classification == FulfillmentClass.NONE
        assert av.coverable_units == 0

    def test_insufficient_quantity_is_partial_not_full(self):
        # stock exists (1) but requested is 3 -> NOT full, quantity-aware
        inv = InventoryState([InventoryRecord("W1", "S1", 1)])
        order = Order("O", "C", None, [OrderItem("S1", 3)])
        av = classify_warehouse(inv, "W1", order)
        assert av.classification == FulfillmentClass.PARTIAL
        assert not av.item("S1").fully_covered

    def test_empty_item_flagged(self):
        inv = InventoryState([])
        order = Order("O", "C", None, [OrderItem("S1", 1)])
        av = classify_warehouse(inv, "W1", order)
        assert av.item("S1").stock_status == ItemStockStatus.EMPTY


class TestAtpAndValidation:
    def test_reserved_deducted_from_atp(self):
        inv = InventoryState(
            [InventoryRecord("W1", "S1", 10)],
            placement=[WarehouseInventory("W1", "S1", on_hand=10, reserved=4)],
        )
        order = Order("O", "C", None, [OrderItem("S1", 7)])
        av = classify_warehouse(inv, "W1", order)
        item = av.item("S1")
        assert item.atp == 6
        assert item.allocated_quantity == 6  # capped at ATP
        assert item.remaining_stock == 0
        assert not item.fully_covered  # 6 < 7 requested

    def test_allocated_never_exceeds_atp(self):
        inv = InventoryState([InventoryRecord("W1", "S1", 3)])
        order = Order("O", "C", None, [OrderItem("S1", 100)])
        item = classify_warehouse(inv, "W1", order).item("S1")
        assert item.allocated_quantity <= item.atp == 3
        assert item.remaining_stock == 0  # never negative

    def test_post_order_stock_correct(self):
        inv = InventoryState([InventoryRecord("W1", "S1", 8)])
        order = Order("O", "C", None, [OrderItem("S1", 3)])
        item = classify_warehouse(inv, "W1", order).item("S1")
        assert item.atp == 8
        assert item.allocated_quantity == 3
        assert item.remaining_stock == 5
