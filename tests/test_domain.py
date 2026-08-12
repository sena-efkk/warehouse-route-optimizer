"""Domain model validation tests."""

from __future__ import annotations

import pytest

from src.domain.models import (
    CopurchaseRule,
    Customer,
    GeoPoint,
    InventoryRecord,
    OrderItem,
    Product,
    Warehouse,
)


class TestGeoPoint:
    def test_valid_coordinates(self):
        GeoPoint(40.2, 29.1)

    @pytest.mark.parametrize("lat", [91.0, -91.0])
    def test_invalid_latitude_rejected(self, lat):
        with pytest.raises(ValueError):
            GeoPoint(lat, 29.0)

    @pytest.mark.parametrize("lon", [181.0, -181.0])
    def test_invalid_longitude_rejected(self, lon):
        with pytest.raises(ValueError):
            GeoPoint(40.0, lon)


class TestWarehouse:
    def test_invalid_coordinates_rejected(self):
        with pytest.raises(ValueError):
            Warehouse("W1", "X", 95.0, 29.0, "HUB")

    def test_invalid_type_rejected(self):
        with pytest.raises(ValueError):
            Warehouse("W1", "X", 40.0, 29.0, "MEGAWAREHOUSE")

    def test_nonpositive_capacity_rejected(self):
        with pytest.raises(ValueError):
            Warehouse("W1", "X", 40.0, 29.0, "HUB", 0.0)


class TestProduct:
    def test_popularity_out_of_range_rejected(self):
        with pytest.raises(ValueError):
            Product("S1", "CAT", "A", 1.5, 1.0, 1.0)

    def test_nonpositive_weight_rejected(self):
        with pytest.raises(ValueError):
            Product("S1", "CAT", "A", 0.5, 0.0, 1.0)

    def test_invalid_segment_rejected(self):
        with pytest.raises(ValueError):
            Product("S1", "CAT", "D", 0.5, 1.0, 1.0)


class TestOrderItem:
    def test_negative_quantity_rejected(self):
        with pytest.raises(ValueError):
            OrderItem("SKU1", -1)

    def test_zero_quantity_rejected(self):
        with pytest.raises(ValueError):
            OrderItem("SKU1", 0)

    def test_valid_quantity(self):
        item = OrderItem("SKU1", 3)
        assert item.quantity == 3


class TestInventoryRecord:
    def test_negative_stock_rejected(self):
        with pytest.raises(ValueError):
            InventoryRecord("W1", "SKU1", -5)


class TestCustomer:
    def test_invalid_coordinates_rejected(self):
        with pytest.raises(ValueError):
            Customer("C1", 200.0, 0.0, "X")


class TestCopurchaseRule:
    def test_probability_out_of_range_rejected(self):
        with pytest.raises(ValueError):
            CopurchaseRule("A", "B", 1.2)

    def test_self_reference_rejected(self):
        with pytest.raises(ValueError):
            CopurchaseRule("A", "A", 0.5)
