"""Phase 1 - inventory availability classification.

For every order, each warehouse is classified by quantity-level ATP checks:

    available_to_promise = on_hand - reserved
    allocated_quantity   = min(atp, requested)     (never exceeds ATP)
    remaining_stock      = atp - allocated_quantity

Hard constraint: allocated_quantity <= available_to_promise (stock never
goes negative). Safety stock is a SOFT target: remaining below it is
allowed but reported as a shortage (penalty comes from the cost engine).

Classes:
    FULL    - every requested line is fully coverable from ATP
    PARTIAL - at least one unit coverable, but not the whole basket
    NONE    - no meaningful stock for this basket

Pure domain service: knows nothing about routes, costs or providers.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from src.domain.models import Order, OrderItem
from src.simulation.inventory import InventoryState


class FulfillmentClass(str, Enum):
    FULL = "FULL"
    PARTIAL = "PARTIAL"
    NONE = "NONE"


class ItemStockStatus(str, Enum):
    SAFE = "SAFE"          # remaining >= safety stock
    BELOW = "BELOW"        # remaining < safety stock
    EMPTY = "EMPTY"        # no stock at all


@dataclass(frozen=True)
class ItemAvailability:
    sku: str
    requested_quantity: int
    atp: int
    allocated_quantity: int
    remaining_stock: int
    safety_stock: int
    shortage: int
    stock_status: str  # ItemStockStatus

    @property
    def fully_covered(self) -> bool:
        return self.allocated_quantity >= self.requested_quantity


@dataclass
class WarehouseAvailability:
    warehouse_id: str
    classification: str  # FulfillmentClass
    items: list[ItemAvailability] = field(default_factory=list)
    coverable_units: int = 0
    total_units: int = 0
    fully_covered_lines: int = 0
    total_lines: int = 0

    @property
    def coverage_rate(self) -> float:
        return (self.coverable_units / self.total_units) if self.total_units else 0.0

    def item(self, sku: str) -> ItemAvailability | None:
        return next((i for i in self.items if i.sku == sku), None)

    def remaining_stock_map(self) -> dict[str, int]:
        return {i.sku: i.remaining_stock for i in self.items}


def _classify_item(inventory: InventoryState, warehouse_id: str, item: OrderItem) -> ItemAvailability:
    atp = inventory.atp(warehouse_id, item.sku)
    allocated = min(atp, item.quantity) if atp > 0 else 0
    remaining = atp - allocated
    safety = inventory.safety_stock(warehouse_id, item.sku)
    shortage = max(0, safety - remaining)
    if atp <= 0:
        status = ItemStockStatus.EMPTY
    elif remaining < safety:
        status = ItemStockStatus.BELOW
    else:
        status = ItemStockStatus.SAFE
    return ItemAvailability(
        sku=item.sku,
        requested_quantity=item.quantity,
        atp=atp,
        allocated_quantity=allocated,
        remaining_stock=remaining,
        safety_stock=safety,
        shortage=shortage,
        stock_status=status,
    )


def classify_warehouse(
    inventory: InventoryState, warehouse_id: str, order: Order
) -> WarehouseAvailability:
    items = [_classify_item(inventory, warehouse_id, i) for i in order.items]
    fully = [i for i in items if i.fully_covered]
    coverable = sum(i.allocated_quantity for i in items)
    total = order.total_units
    if len(fully) == len(items) and total > 0:
        cls = FulfillmentClass.FULL
    elif coverable > 0:
        cls = FulfillmentClass.PARTIAL
    else:
        cls = FulfillmentClass.NONE
    return WarehouseAvailability(
        warehouse_id=warehouse_id,
        classification=cls,
        items=items,
        coverable_units=coverable,
        total_units=total,
        fully_covered_lines=len(fully),
        total_lines=len(items),
    )


def classify_all(
    inventory: InventoryState, warehouse_ids: list[str], order: Order
) -> list[WarehouseAvailability]:
    return [classify_warehouse(inventory, wid, order) for wid in warehouse_ids]
