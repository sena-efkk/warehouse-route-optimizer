"""v5 - critical stock protection tests (threshold, gate, fallback, demotion)."""

from __future__ import annotations

from datetime import datetime

import pytest

from src.config.config import load_config
from src.distance.haversine import HaversineDistanceProvider
from src.domain.models import Customer, InventoryRecord, Order, OrderItem, Product, Warehouse
from src.simulation.cost import CostModel
from src.simulation.inventory import InventoryState
from src.sourcing.base import SourcingContext
from src.sourcing.candidate_selector import select_candidates
from src.sourcing.critical_stock import CriticalStockPolicy
from src.sourcing.optimization_sourcing import OptimizationStrategy


def _policy(overrides: dict | None = None) -> CriticalStockPolicy:
    config = load_config()
    if overrides:
        config = config.with_overrides({"critical_stock": overrides})
    return CriticalStockPolicy(config)


def _inventory(records: list[InventoryRecord]) -> InventoryState:
    return InventoryState(records)


class TestPolicyClassification:
    def test_hub_threshold_20(self):
        policy = _policy()
        inv = _inventory([InventoryRecord("H1", "SKU1", 19), InventoryRecord("H1", "SKU2", 20)])
        assert policy.is_critical(inv, "H1", "SKU1", "HUB") is True
        assert policy.is_critical(inv, "H1", "SKU2", "HUB") is False  # 20 esik ustu degil

    def test_satellite_threshold_10(self):
        policy = _policy()
        inv = _inventory([InventoryRecord("S1", "SKU1", 9), InventoryRecord("S1", "SKU2", 10)])
        assert policy.is_critical(inv, "S1", "SKU1", "SATELLITE") is True
        assert policy.is_critical(inv, "S1", "SKU2", "SATELLITE") is False

    def test_zero_stock_is_not_critical(self):
        policy = _policy()
        inv = _inventory([InventoryRecord("S1", "SKU1", 0)])
        assert policy.is_critical(inv, "S1", "SKU1", "SATELLITE") is False

    def test_disabled_policy_never_critical(self):
        policy = _policy({"enabled": False})
        inv = _inventory([InventoryRecord("H1", "SKU1", 5)])
        assert policy.is_critical(inv, "H1", "SKU1", "HUB") is False
        assert policy.gated(inv, Warehouse("H1", "Depo", 40.0, 29.0, "HUB"), "SKU1", 500.0) is False


class TestDistanceGate:
    def test_gate_applies_outside_radius(self):
        policy = _policy()
        wh = Warehouse("S1", "Uydu", 40.0, 29.0, "SATELLITE")
        inv = _inventory([InventoryRecord("S1", "SKU1", 5)])
        assert policy.gated(inv, wh, "SKU1", 60.0) is True   # 60 > 50
        assert policy.gated(inv, wh, "SKU1", 40.0) is False  # yaricap icinde

    def test_hub_radius_wider(self):
        policy = _policy()
        hub = Warehouse("H1", "Hub", 40.0, 29.0, "HUB")
        sat = Warehouse("S1", "Uydu", 40.0, 29.0, "SATELLITE")
        inv = _inventory([InventoryRecord("H1", "SKU1", 10), InventoryRecord("S1", "SKU1", 5)])
        assert policy.gated(inv, sat, "SKU1", 60.0) is True   # uydu 50 km kapisi
        assert policy.gated(inv, hub, "SKU1", 60.0) is False  # hub 120 km kapisi

    def test_non_critical_not_gated(self):
        policy = _policy()
        wh = Warehouse("S1", "Uydu", 40.0, 29.0, "SATELLITE")
        inv = _inventory([InventoryRecord("S1", "SKU1", 30)])
        assert policy.gated(inv, wh, "SKU1", 500.0) is False


def _optimizer_ctx(overrides: dict | None = None, distances: dict[str, float] | None = None) -> tuple:
    config = load_config()
    if overrides:
        config = config.with_overrides({"critical_stock": overrides})
    warehouses = [
        Warehouse("W1", "Yakin", 40.000, 29.000, "SATELLITE"),
        Warehouse("W2", "Uzak", 40.500, 29.500, "SATELLITE"),
    ]
    inventory = InventoryState(
        [InventoryRecord("W1", "SKU1", 30), InventoryRecord("W2", "SKU1", 5)]
    )
    products = {"SKU1": Product("SKU1", "KIRTASIYE", "A", 0.9, 0.1, 0.1)}
    customer = Customer("C1", 40.001, 29.001, "TEST")
    info = {wid: None for wid in ["W1", "W2"]}
    from src.distance.base import DistanceInfo

    info = {
        "W1": DistanceInfo(distance_km=(distances or {}).get("W1", 2.0)),
        "W2": DistanceInfo(distance_km=(distances or {}).get("W2", 100.0)),
    }
    ctx = SourcingContext(
        warehouses=warehouses, inventory=inventory,
        distance_provider=HaversineDistanceProvider(), cost_model=CostModel(config),
        config=config, distance_info=info, products=products, customer=customer,
    )
    order = Order("O1", "C1", datetime(2025, 1, 1), [OrderItem("SKU1", 2)], "STANDARD")
    return ctx, order, customer


class TestOptimizerGate:
    def test_critical_far_warehouse_excluded_when_alternative_exists(self):
        # W2 kritik (5 < 10) ve 100 km uzakta -> kapi disinda; W1 acik -> W2 kullanilmaz
        ctx, order, customer = _optimizer_ctx()
        result = OptimizationStrategy().source(order, customer, ctx)
        assert result.fulfilled
        assert {a.warehouse_id for a in result.assignments} == {"W1"}
        assert result.critical_gate_applied is True
        assert result.critical_fallback_used is False

    def test_fallback_when_no_open_alternative(self):
        # Tek depo W2 kritik ve uzak -> kapi gevserse de fulfillment korunur
        config = load_config()
        warehouses = [Warehouse("W2", "TekDepo", 40.500, 29.500, "SATELLITE")]
        inventory = InventoryState([InventoryRecord("W2", "SKU1", 5)])
        products = {"SKU1": Product("SKU1", "KIRTASIYE", "A", 0.9, 0.1, 0.1)}
        customer = Customer("C1", 40.001, 29.001, "TEST")
        from src.distance.base import DistanceInfo

        ctx = SourcingContext(
            warehouses=warehouses, inventory=inventory,
            distance_provider=HaversineDistanceProvider(), cost_model=CostModel(config),
            config=config, distance_info={"W2": DistanceInfo(distance_km=100.0)},
            products=products, customer=customer,
        )
        order = Order("O1", "C1", datetime(2025, 1, 1), [OrderItem("SKU1", 2)], "STANDARD")
        result = OptimizationStrategy().source(order, customer, ctx)
        assert result.fulfilled
        assert {a.warehouse_id for a in result.assignments} == {"W2"}
        assert result.critical_fallback_used is True
        assert result.critical_gate_applied is False

    def test_gate_disabled_uses_nearest_even_if_critical(self):
        # Kapaliyken kritik depo dislanmaz (kisit kurulmadigi icin W2 yine uzak
        # oldugundan secilmez; dogrulama: olay bayraklari hic set olmaz)
        ctx, order, customer = _optimizer_ctx({"enabled": False})
        result = OptimizationStrategy().source(order, customer, ctx)
        assert result.fulfilled
        assert result.critical_gate_applied is False
        assert result.critical_fallback_used is False


class TestCandidateDemotion:
    def test_critical_warehouse_pushed_back_only_when_far(self):
        config = load_config().with_overrides(
            {"critical_stock": {"ranking_demotion_km": 100, "threshold_units": {"SATELLITE": 10}}}
        )
        warehouses = [
            Warehouse("W1", "Kritik60km", 40.500, 29.500, "SATELLITE"),   # ~70 km, kritik
            Warehouse("W2", "Saglikli70km", 40.600, 29.600, "SATELLITE"),  # ~84 km, saglikli
        ]
        inventory = InventoryState(
            [InventoryRecord("W1", "SKU1", 5), InventoryRecord("W2", "SKU1", 30)]
        )
        products = {"SKU1": Product("SKU1", "KIRTASIYE", "A", 0.9, 0.1, 0.1)}
        customer = Customer("C1", 40.000, 29.000, "TEST")
        ctx = SourcingContext(
            warehouses=warehouses, inventory=inventory,
            distance_provider=HaversineDistanceProvider(), cost_model=CostModel(config),
            config=config, products=products, customer=customer,
        )
        order = Order("O1", "C1", datetime(2025, 1, 1), [OrderItem("SKU1", 1)], "STANDARD")
        candidates = select_candidates(order, customer, ctx, candidate_count=2)
        # W1 daha yakin (60 < 70) ama kritik + yaricap disinda -> 100 km demotion
        # ile geriye dusuyor; W2 ilk sirada
        assert candidates[0].warehouse_id == "W2"
        assert candidates[1].warehouse_id == "W1"
        assert candidates[1].is_critical is True
        assert candidates[1].critical_skus == ["SKU1"]

    def test_critical_warehouse_not_demoted_for_local_orders(self):
        # Yerel siparis (yaricap icinde): kritik depo normal hizmet verir, demotion yok
        config = load_config()
        warehouses = [
            Warehouse("W1", "KritikYakin", 40.050, 29.050, "SATELLITE"),   # ~7 km, kritik
            Warehouse("W2", "SaglikliOrta", 40.300, 29.300, "SATELLITE"),  # ~40 km, saglikli
        ]
        inventory = InventoryState(
            [InventoryRecord("W1", "SKU1", 5), InventoryRecord("W2", "SKU1", 30)]
        )
        products = {"SKU1": Product("SKU1", "KIRTASIYE", "A", 0.9, 0.1, 0.1)}
        customer = Customer("C1", 40.000, 29.000, "TEST")
        ctx = SourcingContext(
            warehouses=warehouses, inventory=inventory,
            distance_provider=HaversineDistanceProvider(), cost_model=CostModel(config),
            config=config, products=products, customer=customer,
        )
        order = Order("O1", "C1", datetime(2025, 1, 1), [OrderItem("SKU1", 1)], "STANDARD")
        candidates = select_candidates(order, customer, ctx, candidate_count=2)
        # yerel siparis: kritik depo demotion almaz, en yakin once gelir
        assert candidates[0].warehouse_id == "W1"

    def test_demotion_zero_when_not_critical(self):
        policy = _policy()
        wh = Warehouse("S1", "Uydu", 40.0, 29.0, "SATELLITE")
        inv = _inventory([InventoryRecord("S1", "SKU1", 30)])
        assert policy.demotion(inv, wh, ["SKU1"], 200.0) == 0.0
