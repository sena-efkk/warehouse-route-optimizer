"""Live inventory state with chronological consumption (Sprint 13).

A fresh InventoryState is created per strategy run from the same initial
snapshot, so strategies never share consumed stock (isolation guarantee).
"""

from __future__ import annotations

from src.domain.models import InventoryRecord


class InventoryState:
    def __init__(self, records: list[InventoryRecord]):
        self._stock: dict[tuple[str, str], int] = {
            (r.warehouse_id, r.sku): r.available_quantity for r in records
        }

    def get(self, warehouse_id: str, sku: str) -> int:
        return self._stock.get((warehouse_id, sku), 0)

    def consume(self, warehouse_id: str, sku: str, quantity: int) -> None:
        key = (warehouse_id, sku)
        current = self._stock.get(key, 0)
        if quantity > current:
            raise ValueError(
                f"cannot consume {quantity} of {sku} at {warehouse_id}, only {current} available"
            )
        remaining = current - quantity
        if remaining <= 0:
            self._stock.pop(key, None)
        else:
            self._stock[key] = remaining

    def add(self, warehouse_id: str, sku: str, quantity: int) -> None:
        key = (warehouse_id, sku)
        self._stock[key] = self._stock.get(key, 0) + quantity

    def snapshot(self) -> dict[tuple[str, str], int]:
        return dict(self._stock)

    def copy(self) -> "InventoryState":
        new = InventoryState.__new__(InventoryState)
        new._stock = dict(self._stock)
        return new
