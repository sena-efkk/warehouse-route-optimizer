"""Shared fixtures for the test suite."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.config.config import Config, load_config
from src.data_generation.pipeline import generate_dataset
from src.domain.models import (
    Customer,
    InventoryRecord,
    Order,
    OrderItem,
    Product,
    Warehouse,
)
from src.simulation.inventory import InventoryState


def pytest_addoption(parser):
    parser.addoption(
        "--snapshot-update",
        action="store_true",
        default=False,
        help="karakterizasyon snapshot'ini yeniden yaz (tests/snapshots/)",
    )


@pytest.fixture(scope="session")
def config() -> Config:
    return load_config()


@pytest.fixture(scope="session")
def dataset(config):
    return generate_dataset(config, seed=42)


@pytest.fixture()
def small_world() -> dict:
    """Tiny hand-built world for precise assertions."""
    warehouses = [
        Warehouse("W01", "Warehouse A", 40.20, 29.10, "HUB", 1.0),
        Warehouse("W02", "Warehouse B", 40.21, 29.11, "SATELLITE", 1.0),
        Warehouse("W03", "Warehouse C", 40.22, 29.12, "SATELLITE", 1.0),
    ]
    products = [
        Product("SKU1", "CAT", "A", 0.9, 1.0, 1.0, 1.0),
        Product("SKU2", "CAT", "B", 0.5, 1.0, 1.0, 1.0),
    ]
    customers = [Customer("C1", 40.195, 29.105, "TEST")]
    inventory = InventoryState(
        [
            InventoryRecord("W01", "SKU1", 1),
            InventoryRecord("W02", "SKU2", 1),
            InventoryRecord("W03", "SKU1", 1),
            InventoryRecord("W03", "SKU2", 1),
        ]
    )
    order = Order("O1", "C1", None, [OrderItem("SKU1", 1), OrderItem("SKU2", 1)])
    return {
        "warehouses": warehouses,
        "products": products,
        "customers": customers,
        "inventory": inventory,
        "order": order,
        "customer": customers[0],
    }
