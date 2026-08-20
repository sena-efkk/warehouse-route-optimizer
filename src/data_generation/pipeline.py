"""Dataset generation pipeline: one deterministic, configurable entry point.

    generate_dataset(config, seed) -> Dataset

The same seed always reproduces the same synthetic dataset (tested).
Later, `Dataset` can be built from real files via src.data_generation.loaders
instead - the simulation engine only consumes the Dataset object.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from src.config.config import Config
from src.data_generation.copurchase import generate_copurchase_rules
from src.data_generation.customer_generator import generate_customers
from src.data_generation.loaders import (
    load_customers,
    load_inventory,
    load_orders,
    load_products,
)
from src.data_generation.order_generator import generate_orders
from src.data_generation.product_generator import ProductCatalogue, generate_products
from src.data_generation.warehouse_loader import load_warehouses
from src.domain.models import (
    CopurchaseRule,
    Customer,
    InventoryRecord,
    Order,
    Product,
    Warehouse,
)
from src.inventory.models import WarehouseInventory
from src.inventory.placement import generate_placement
from src.simulation.inventory import InventoryState


@dataclass
class Dataset:
    config: Config
    warehouses: list[Warehouse]
    products: list[Product]
    customers: list[Customer]
    orders: list[Order]
    inventory_records: list[InventoryRecord]
    inventory_placement: list[WarehouseInventory] = field(default_factory=list)
    copurchase_rules: list[CopurchaseRule] = field(default_factory=list)

    def product_by_sku(self) -> dict[str, Product]:
        return {p.sku: p for p in self.products}

    def customer_by_id(self) -> dict[str, Customer]:
        return {c.customer_id: c for c in self.customers}

    def inventory_state(self) -> InventoryState:
        return InventoryState(self.inventory_records, placement=self.inventory_placement)


def generate_dataset(config: Config, seed: int | None = None) -> Dataset:
    seed = seed if seed is not None else int(config.get("simulation.seed", 42))
    warehouse_path = config.get("paths.warehouses_file")
    warehouses = load_warehouses(warehouse_path)

    catalogue = generate_products(config, seed=seed)
    rules = generate_copurchase_rules(catalogue, config, seed=seed)
    customers = generate_customers(config, seed=seed)
    orders = generate_orders(catalogue, customers, rules, config, seed=seed)
    placement = generate_placement(warehouses, catalogue, config, seed=seed)

    return Dataset(
        config=config,
        warehouses=warehouses,
        products=catalogue.products,
        customers=customers,
        orders=orders,
        inventory_records=placement.inventory_records,
        inventory_placement=placement.records,
        copurchase_rules=rules,
    )


def load_dataset(config: Config) -> Dataset:
    """Load an already-generated dataset from disk (real-data hook)."""
    base = config.get("paths.generated_dir")
    placement_path = Path(base) / "inventory_placement.csv"
    placement = []
    if placement_path.exists():
        placement = load_inventory_placement(placement_path)
    return Dataset(
        config=config,
        warehouses=load_warehouses(config.get("paths.warehouses_file")),
        products=load_products(f"{base}/products.csv"),
        customers=load_customers(f"{base}/customers.csv"),
        orders=load_orders(f"{base}/orders.csv", f"{base}/order_items.csv"),
        inventory_records=load_inventory(f"{base}/inventory.csv"),
        inventory_placement=placement,
    )


def write_dataset_to_csv(dataset: Dataset) -> None:
    import pandas as pd

    base = dataset.config.get("paths.generated_dir")
    pd.DataFrame(
        [
            {
                "sku": p.sku,
                "category": p.category,
                "abc_segment": p.abc_segment,
                "popularity_score": p.popularity_score,
                "unit_weight": p.unit_weight,
                "unit_volume": p.unit_volume,
                "handling_cost": p.handling_cost,
                "sale_price": p.sale_price,
                "unit_cost": p.unit_cost,
                "unit_length_cm": p.unit_length_cm,
                "unit_width_cm": p.unit_width_cm,
                "unit_height_cm": p.unit_height_cm,
            }
            for p in dataset.products
        ]
    ).to_csv(f"{base}/products.csv", index=False, encoding="utf-8-sig")
    pd.DataFrame(
        [
            {
                "customer_id": c.customer_id,
                "latitude": c.latitude,
                "longitude": c.longitude,
                "region": c.region,
            }
            for c in dataset.customers
        ]
    ).to_csv(f"{base}/customers.csv", index=False, encoding="utf-8-sig")
    pd.DataFrame(
        [
            {
                "order_id": o.order_id,
                "customer_id": o.customer_id,
                "created_at": o.created_at.isoformat(),
                "service_level": o.service_level,
            }
            for o in dataset.orders
        ]
    ).to_csv(f"{base}/orders.csv", index=False, encoding="utf-8-sig")
    pd.DataFrame(
        [
            {"order_id": o.order_id, "sku": i.sku, "quantity": i.quantity}
            for o in dataset.orders
            for i in o.items
        ]
    ).to_csv(f"{base}/order_items.csv", index=False, encoding="utf-8-sig")
    pd.DataFrame(
        [
            {
                "warehouse_id": r.warehouse_id,
                "sku": r.sku,
                "available_quantity": r.available_quantity,
            }
            for r in dataset.inventory_records
        ]
    ).to_csv(f"{base}/inventory.csv", index=False, encoding="utf-8-sig")
    pd.DataFrame(
        [
            {
                "warehouse_id": r.warehouse_id,
                "sku": r.sku,
                "on_hand": r.on_hand,
                "reserved": r.reserved,
                "safety_stock": r.safety_stock,
                "unit_inventory_cost": r.unit_inventory_cost,
            }
            for r in dataset.inventory_placement
        ]
    ).to_csv(f"{base}/inventory_placement.csv", index=False, encoding="utf-8-sig")
    pd.DataFrame(
        [
            {"source_sku": r.source_sku, "target_sku": r.target_sku, "probability": r.probability}
            for r in dataset.copurchase_rules
        ]
    ).to_csv(f"{base}/copurchase_rules.csv", index=False, encoding="utf-8-sig")
