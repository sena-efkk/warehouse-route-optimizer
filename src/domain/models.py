"""Domain layer: pure data models with no dependency on pandas / optimizers / routing."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

VALID_WAREHOUSE_TYPES = ("HUB", "SATELLITE")


@dataclass(frozen=True)
class GeoPoint:
    latitude: float
    longitude: float

    def __post_init__(self) -> None:
        if not (-90.0 <= self.latitude <= 90.0):
            raise ValueError(f"latitude out of range: {self.latitude}")
        if not (-180.0 <= self.longitude <= 180.0):
            raise ValueError(f"longitude out of range: {self.longitude}")


@dataclass(frozen=True)
class Warehouse:
    warehouse_id: str
    name: str
    latitude: float
    longitude: float
    type: str
    capacity_weight: float = 1.0

    def __post_init__(self) -> None:
        GeoPoint(self.latitude, self.longitude)
        if self.type not in VALID_WAREHOUSE_TYPES:
            raise ValueError(f"invalid warehouse type: {self.type}")
        if self.capacity_weight <= 0:
            raise ValueError("capacity_weight must be positive")

    @property
    def location(self) -> GeoPoint:
        return GeoPoint(self.latitude, self.longitude)


@dataclass(frozen=True)
class Product:
    sku: str
    category: str
    abc_segment: str
    popularity_score: float
    unit_weight: float
    unit_volume: float
    handling_cost: float = 0.0
    sale_price: float = 0.0
    unit_cost: float = 0.0

    def __post_init__(self) -> None:
        if self.popularity_score < 0 or self.popularity_score > 1:
            raise ValueError("popularity_score must be within [0, 1]")
        if self.unit_weight <= 0 or self.unit_volume <= 0:
            raise ValueError("weight and volume must be positive")
        if self.abc_segment not in ("A", "B", "C"):
            raise ValueError(f"invalid abc segment: {self.abc_segment}")
        if self.sale_price < 0 or self.unit_cost < 0:
            raise ValueError("prices must be non-negative")

    @property
    def gross_margin_per_unit(self) -> float:
        return self.sale_price - self.unit_cost


@dataclass(frozen=True)
class Customer:
    customer_id: str
    latitude: float
    longitude: float
    region: str

    def __post_init__(self) -> None:
        GeoPoint(self.latitude, self.longitude)

    @property
    def location(self) -> GeoPoint:
        return GeoPoint(self.latitude, self.longitude)


@dataclass(frozen=True)
class OrderItem:
    sku: str
    quantity: int

    def __post_init__(self) -> None:
        if self.quantity <= 0:
            raise ValueError(f"quantity must be positive, got {self.quantity}")


VALID_SERVICE_LEVELS = ("STANDARD", "EXPRESS")


@dataclass
class Order:
    order_id: str
    customer_id: str
    created_at: datetime
    items: list[OrderItem] = field(default_factory=list)
    service_level: str = "STANDARD"

    def __post_init__(self) -> None:
        if self.service_level not in VALID_SERVICE_LEVELS:
            raise ValueError(f"invalid service level: {self.service_level}")

    @property
    def total_units(self) -> int:
        return sum(i.quantity for i in self.items)


@dataclass(frozen=True)
class InventoryRecord:
    warehouse_id: str
    sku: str
    available_quantity: int

    def __post_init__(self) -> None:
        if self.available_quantity < 0:
            raise ValueError(f"stock cannot be negative: {self.available_quantity}")


@dataclass
class ShipmentAssignment:
    warehouse_id: str
    items: list[OrderItem] = field(default_factory=list)
    distance_km: float = 0.0
    duration_minutes: float | None = None
    estimated_cost: float = 0.0
    route_provider: str = ""
    toll_cost: float | None = None
    scarcity_cost: float = 0.0
    sla_cost: float = 0.0
    holding_cost: float = 0.0

    @property
    def total_units(self) -> int:
        return sum(i.quantity for i in self.items)


@dataclass
class SourcingResult:
    order_id: str
    assignments: list[ShipmentAssignment] = field(default_factory=list)
    warehouse_count: int = 0
    total_distance: float = 0.0
    estimated_cost: float = 0.0
    fulfilled: bool = True
    unfulfilled_items: list[OrderItem] = field(default_factory=list)
    strategy: str = ""

    def __post_init__(self) -> None:
        self.warehouse_count = len(self.assignments)
        self.total_distance = sum(a.distance_km for a in self.assignments)

    @property
    def split(self) -> bool:
        return self.warehouse_count > 1


@dataclass(frozen=True)
class CopurchaseRule:
    source_sku: str
    target_sku: str
    probability: float

    def __post_init__(self) -> None:
        if not 0.0 <= self.probability <= 1.0:
            raise ValueError("copurchase probability must be within [0, 1]")
        if self.source_sku == self.target_sku:
            raise ValueError("source and target SKU cannot be identical")


@dataclass(frozen=True)
class InventoryTransfer:
    from_warehouse: str
    to_warehouse: str
    sku: str
    quantity: int
    distance: float
    transfer_cost: float
