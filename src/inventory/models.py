"""v2 inventory domain models.

WarehouseInventory carries everything a sourcing decision needs:
physical stock (on_hand), reservations, safety stock and the derived
Available-To-Promise (ATP = on_hand - reserved).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class WarehouseInventory:
    warehouse_id: str
    sku: str
    on_hand: int
    reserved: int = 0
    safety_stock: int = 0
    unit_inventory_cost: float = 0.0
    last_restock_at: datetime | None = None
    expected_restock_at: datetime | None = None

    def __post_init__(self) -> None:
        if self.on_hand < 0:
            raise ValueError(f"on_hand cannot be negative: {self.on_hand}")
        if self.reserved < 0:
            raise ValueError(f"reserved cannot be negative: {self.reserved}")
        if self.reserved > self.on_hand:
            raise ValueError(f"reserved ({self.reserved}) exceeds on_hand ({self.on_hand})")

    @property
    def available_to_promise(self) -> int:
        """ATP = on_hand - reserved: quantity that can really be promised."""
        return self.on_hand - self.reserved

    @property
    def below_safety_stock(self) -> bool:
        return self.available_to_promise < self.safety_stock

    def breach_units_for(self, quantity: int) -> int:
        """Units of `quantity` that would take ATP below safety stock."""
        return max(0, quantity - max(0, self.available_to_promise - self.safety_stock))


@dataclass
class PlacementResult:
    """Output of the inventory placement generator."""

    records: list  # list[WarehouseInventory]
    inventory_records: list  # list[InventoryRecord] (on_hand view, backwards compatible)
