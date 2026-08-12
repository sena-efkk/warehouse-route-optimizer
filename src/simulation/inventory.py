"""Live inventory state (v2): ATP-aware with reservations and safety stock.

Chronological consumption (Sprint 13) preserved. Each strategy run gets a
fresh copy from the same initial snapshot (isolation guarantee).
"""

from __future__ import annotations

from src.inventory.models import WarehouseInventory
from src.domain.models import InventoryRecord


class InventoryState:
    def __init__(
        self,
        records: list[InventoryRecord],
        placement: list[WarehouseInventory] | None = None,
    ):
        self._on_hand: dict[tuple[str, str], int] = {
            (r.warehouse_id, r.sku): r.available_quantity for r in records
        }
        self._reserved: dict[tuple[str, str], int] = {}
        self._safety: dict[tuple[str, str], int] = {}
        self._unit_cost: dict[tuple[str, str], float] = {}
        if placement:
            for inv in placement:
                key = (inv.warehouse_id, inv.sku)
                self._on_hand[key] = inv.on_hand
                self._reserved[key] = inv.reserved
                self._safety[key] = inv.safety_stock
                self._unit_cost[key] = inv.unit_inventory_cost

    # ---- read ------------------------------------------------------------
    def atp(self, warehouse_id: str, sku: str) -> int:
        """Available-To-Promise = on_hand - reserved."""
        return max(0, self._on_hand.get((warehouse_id, sku), 0) - self._reserved.get((warehouse_id, sku), 0))

    def get(self, warehouse_id: str, sku: str) -> int:
        return self.atp(warehouse_id, sku)

    def on_hand(self, warehouse_id: str, sku: str) -> int:
        return self._on_hand.get((warehouse_id, sku), 0)

    def reserved_for(self, warehouse_id: str, sku: str) -> int:
        return self._reserved.get((warehouse_id, sku), 0)

    def safety_stock(self, warehouse_id: str, sku: str) -> int:
        return self._safety.get((warehouse_id, sku), 0)

    def unit_inventory_cost(self, warehouse_id: str, sku: str) -> float:
        return self._unit_cost.get((warehouse_id, sku), 0.0)

    def breach_units(self, warehouse_id: str, sku: str, quantity: int) -> int:
        """Units that would push ATP below the safety stock level."""
        return max(0, quantity - max(0, self.atp(warehouse_id, sku) - self.safety_stock(warehouse_id, sku)))

    # ---- write -----------------------------------------------------------
    def consume(self, warehouse_id: str, sku: str, quantity: int) -> None:
        key = (warehouse_id, sku)
        current_atp = self.atp(warehouse_id, sku)
        if quantity > current_atp:
            raise ValueError(
                f"cannot consume {quantity} of {sku} at {warehouse_id}, ATP only {current_atp}"
            )
        self._on_hand[key] = self._on_hand.get(key, 0) - quantity
        if self._on_hand.get(key, 0) <= 0:
            self._on_hand.pop(key, None)
            self._reserved.pop(key, None)
            self._safety.pop(key, None)

    def add(self, warehouse_id: str, sku: str, quantity: int) -> None:
        key = (warehouse_id, sku)
        self._on_hand[key] = self._on_hand.get(key, 0) + quantity

    def snapshot(self) -> dict[tuple[str, str], int]:
        return {k: self.atp(*k) for k in self._on_hand}

    def copy(self) -> "InventoryState":
        new = InventoryState.__new__(InventoryState)
        new._on_hand = dict(self._on_hand)
        new._reserved = dict(self._reserved)
        new._safety = dict(self._safety)
        new._unit_cost = dict(self._unit_cost)
        return new
