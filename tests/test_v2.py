"""v2 tests: ATP/safety stock, scarcity-aware optimizer, explainer, route profiles."""

from __future__ import annotations

from datetime import datetime

from src.config.config import load_config
from src.distance.base import DistanceInfo
from src.domain.models import (
    Customer,
    InventoryRecord,
    Order,
    OrderItem,
    Product,
    Warehouse,
)
from src.explainability.decision_explainer import explain
from src.explainability.reason_codes import ReasonCode
from src.inventory.models import WarehouseInventory
from src.routing.cache import RouteCache
from src.routing.haversine_route import HaversineRouteProvider
from src.routing.route_profiles import RouteProfile, google_modifiers
from src.routing.service import RoutingService
from src.simulation.cost import CostModel
from src.simulation.inventory import InventoryState
from src.sourcing.base import SourcingContext
from src.sourcing.nearest_warehouse import NearestAvailableStrategy
from src.sourcing.optimization_sourcing import OptimizationStrategy


class TestAtp:
    def test_atp_is_on_hand_minus_reserved(self):
        inv = InventoryState(
            [InventoryRecord("W1", "S1", 10)],
            placement=[WarehouseInventory("W1", "S1", on_hand=10, reserved=4)],
        )
        assert inv.on_hand("W1", "S1") == 10
        assert inv.reserved_for("W1", "S1") == 4
        assert inv.atp("W1", "S1") == 6
        assert inv.get("W1", "S1") == 6

    def test_consume_respects_atp(self):
        inv = InventoryState(
            [InventoryRecord("W1", "S1", 10)],
            placement=[WarehouseInventory("W1", "S1", on_hand=10, reserved=4)],
        )
        inv.consume("W1", "S1", 6)
        assert inv.atp("W1", "S1") == 0

    def test_consume_beyond_atp_raises(self):
        inv = InventoryState(
            [InventoryRecord("W1", "S1", 10)],
            placement=[WarehouseInventory("W1", "S1", on_hand=10, reserved=4)],
        )
        try:
            inv.consume("W1", "S1", 7)
            raise AssertionError("expected ValueError")
        except ValueError:
            pass

    def test_breach_units(self):
        inv = InventoryState(
            [InventoryRecord("W1", "S1", 10)],
            placement=[WarehouseInventory("W1", "S1", on_hand=10, reserved=0, safety_stock=8)],
        )
        assert inv.breach_units("W1", "S1", 3) == 1  # 10-8=2 headroom; 3-2=1 breach


class TestScarcityAwareOptimizer:
    """Hand-built: near warehouse with critical stock vs far warehouse with ample stock."""

    def _build(self):
        warehouses = [
            Warehouse("NEAR", "Near", 0, 0, "SATELLITE"),
            Warehouse("FAR", "Far", 0, 0, "HUB"),
        ]
        inventory = InventoryState(
            [InventoryRecord("NEAR", "SKU1", 3), InventoryRecord("FAR", "SKU1", 500)],
            placement=[
                WarehouseInventory("NEAR", "SKU1", on_hand=3, reserved=0, safety_stock=3),
                WarehouseInventory("FAR", "SKU1", on_hand=500, reserved=0, safety_stock=75),
            ],
        )
        config = load_config().with_overrides(
            {
                "inventory": {"scarcity_penalty_weight": 200.0,
                              "scarcity_abc_multipliers": {"A": 4.0, "B": 2.0, "C": 1.0}},
                "cost": {"dispatch_cost": 15.0, "packaging_cost_per_shipment": 5.0,
                         "cost_per_km": 1.2, "handling_cost_per_line": 2.0, "split_penalty": 15.0},
            }
        )
        products = {"SKU1": Product("SKU1", "CAT", "A", 0.9, 1.0, 1.0)}
        customer = Customer("C1", 40.0, 29.0, "TEST")
        info = {"NEAR": DistanceInfo(distance_km=5.0, duration_minutes=8.0),
                "FAR": DistanceInfo(distance_km=30.0, duration_minutes=40.0)}
        ctx = SourcingContext(
            warehouses=warehouses, inventory=inventory,
            distance_provider=None, cost_model=CostModel(config), config=config,
            distance_info=info, products=products,
        )
        order = Order("O1", "C1", datetime(2025, 1, 1), [OrderItem("SKU1", 1)], "STANDARD")
        return ctx, order, customer

    def test_optimizer_avoids_breaching_critical_stock(self):
        ctx, order, customer = self._build()
        result = OptimizationStrategy().source(order, customer, ctx)
        ids = [a.warehouse_id for a in result.assignments]
        assert ids == ["FAR"], f"expected FAR (critical stock preserved), got {ids}"


class TestExplainer:
    def test_reason_code_split_avoided(self):
        # A only SKU1 (very near), B only SKU2, C (near) has both -> optimizer consolidates at C
        warehouses = [
            Warehouse("A", "A", 40.000, 29.000, "SATELLITE"),
            Warehouse("B", "B", 40.100, 29.100, "SATELLITE"),
            Warehouse("C", "C", 40.060, 29.060, "HUB"),
        ]
        inventory = InventoryState(
            [InventoryRecord("A", "SKU1", 5),
             InventoryRecord("B", "SKU2", 5),
             InventoryRecord("C", "SKU1", 5), InventoryRecord("C", "SKU2", 5)]
        )
        config = load_config()
        customer = Customer("C1", 40.005, 29.005, "TEST")
        products = {"SKU1": Product("SKU1", "C", "A", 0.9, 1, 1), "SKU2": Product("SKU2", "C", "B", 0.5, 1, 1)}
        from src.distance.haversine import HaversineDistanceProvider
        ctx = SourcingContext(warehouses=warehouses, inventory=inventory,
                              distance_provider=HaversineDistanceProvider(), cost_model=CostModel(config),
                              config=config, products=products)
        order = Order("O1", "C1", datetime(2025, 1, 1), [OrderItem("SKU1", 1), OrderItem("SKU2", 1)], "STANDARD")
        results = {
            "NearestAvailable": NearestAvailableStrategy().source(order, customer, ctx),
            "Optimizer": OptimizationStrategy().source(order, customer, ctx),
        }
        assert results["NearestAvailable"].warehouse_count == 2
        assert results["Optimizer"].warehouse_count == 1
        explanation = explain(ctx, order, customer, results)
        assert ReasonCode.AVOIDED_ORDER_SPLIT in explanation.reasons
        assert explanation.savings > 0
        assert explanation.breakdown.total() > 0
        assert explanation.counterfactual["nearest_shipments"] == 2


class TestRouteProfiles:
    def test_profiles_map_to_google_modifiers(self):
        assert google_modifiers(RouteProfile.FASTEST)["avoidTolls"] is False
        assert google_modifiers(RouteProfile.NO_TOLL)["avoidTolls"] is True
        assert google_modifiers(RouteProfile.NO_TOLL)["avoidHighways"] is False
        assert google_modifiers(RouteProfile.NO_HIGHWAY)["avoidHighways"] is True

    def test_haversine_profiles_differ_in_duration(self):
        provider = HaversineRouteProvider()
        o = Customer("C1", 40.0, 29.0, "X")
        w = Warehouse("W1", "W", 40.5, 29.5, "HUB")
        fast = provider.get_route(o.location, w.location, "FASTEST")
        slow = provider.get_route(o.location, w.location, "NO_HIGHWAY")
        assert fast.duration_seconds < slow.duration_seconds
        assert fast.route_profile == "FASTEST"
        assert slow.route_profile == "NO_HIGHWAY"
        # straight-line estimate: toll is UNKNOWN, never faked as 0/real
        assert fast.toll_cost is None
        assert fast.toll_cost_type == "UNKNOWN"

    def test_cache_keys_profiles_separately(self, tmp_path):
        cache = RouteCache(tmp_path / "c.sqlite", precision=3)
        o, d = Customer("C1", 40.2, 29.1, "X"), Customer("C2", 40.3, 29.2, "Y")
        cache.put(o.location, d.location, "DRIVE", {"distance_meters": 100.0, "provider": "G"},
                  route_profile="FASTEST")
        assert cache.get(o.location, d.location, "DRIVE", "FASTEST") is not None
        assert cache.get(o.location, d.location, "DRIVE", "NO_TOLL") is None

    def test_service_fallback_profiles(self, tmp_path):
        class Broken:
            name = "GOOGLE_ROUTES"
            def get_route(self, o, d, p="FASTEST"):
                raise RuntimeError("no api key")

        cache = RouteCache(tmp_path / "c.sqlite", precision=3)
        svc = RoutingService(provider=Broken(), cache=cache)
        route = svc.get_route(Customer("C1", 40.0, 29.0, "X").location,
                              Customer("C2", 40.5, 29.5, "Y").location, route_profile="NO_TOLL")
        assert route.provider == "HAVERSINE_FALLBACK"
        assert route.route_profile == "NO_TOLL"
