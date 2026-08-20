"""Loaders that read generated (or later real) CSV files back into domain
objects. These are the integration points where synthetic generators can be
replaced by historical data without touching the simulation engine.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from src.domain.models import Customer, InventoryRecord, Order, OrderItem, Product


def load_products(path: str | Path) -> list[Product]:
    df = pd.read_csv(path, dtype={"sku": str}, encoding="utf-8-sig")
    return [
        Product(
            sku=str(r["sku"]),
            category=str(r["category"]),
            abc_segment=str(r["abc_segment"]),
            popularity_score=float(r["popularity_score"]),
            unit_weight=float(r["unit_weight"]),
            unit_volume=float(r["unit_volume"]),
            handling_cost=float(r.get("handling_cost", 0.0)),
            sale_price=float(r.get("sale_price", 0.0)),
            unit_cost=float(r.get("unit_cost", 0.0)),
            unit_length_cm=float(r.get("unit_length_cm", 10.0)),
            unit_width_cm=float(r.get("unit_width_cm", 10.0)),
            unit_height_cm=float(r.get("unit_height_cm", 10.0)),
        )
        for _, r in df.iterrows()
    ]


def load_customers(path: str | Path) -> list[Customer]:
    df = pd.read_csv(path, dtype={"customer_id": str}, encoding="utf-8-sig")
    return [
        Customer(
            customer_id=str(r["customer_id"]),
            latitude=float(r["latitude"]),
            longitude=float(r["longitude"]),
            region=str(r["region"]),
        )
        for _, r in df.iterrows()
    ]


def load_orders(path: str | Path, items_path: str | Path) -> list[Order]:
    order_df = pd.read_csv(path, dtype={"order_id": str, "customer_id": str}, encoding="utf-8-sig")
    item_df = pd.read_csv(items_path, dtype={"order_id": str, "sku": str}, encoding="utf-8-sig")
    items_by_order: dict[str, list[OrderItem]] = {}
    for _, row in item_df.iterrows():
        items_by_order.setdefault(str(row["order_id"]), []).append(
            OrderItem(sku=str(row["sku"]), quantity=int(row["quantity"]))
        )
    orders = []
    for _, row in order_df.iterrows():
        oid = str(row["order_id"])
        orders.append(
            Order(
                order_id=oid,
                customer_id=str(row["customer_id"]),
                created_at=pd.Timestamp(row["created_at"]).to_pydatetime(),
                items=items_by_order.get(oid, []),
                service_level=str(row.get("service_level", "STANDARD")),
            )
        )
    return orders


def load_inventory(path: str | Path) -> list[InventoryRecord]:
    df = pd.read_csv(path, dtype={"warehouse_id": str, "sku": str}, encoding="utf-8-sig")
    return [
        InventoryRecord(
            warehouse_id=str(r["warehouse_id"]),
            sku=str(r["sku"]),
            available_quantity=int(r["available_quantity"]),
        )
        for _, r in df.iterrows()
    ]


def load_inventory_placement(path: str | Path) -> list["WarehouseInventory"]:
    from src.inventory.models import WarehouseInventory

    df = pd.read_csv(path, dtype={"warehouse_id": str, "sku": str}, encoding="utf-8-sig")
    return [
        WarehouseInventory(
            warehouse_id=str(r["warehouse_id"]),
            sku=str(r["sku"]),
            on_hand=int(r["on_hand"]),
            reserved=int(r.get("reserved", 0)),
            safety_stock=int(r.get("safety_stock", 0)),
            unit_inventory_cost=float(r.get("unit_inventory_cost", 0.0)),
        )
        for _, r in df.iterrows()
    ]
