"""Phase 3 - ORS provider, NO_HIGHWAY_NO_TOLL profile, cache columns, fallback."""

from __future__ import annotations

from src.config.config import load_config
from src.domain.models import Customer
from src.routing.cache import RouteCache
from src.routing.google_routes import GoogleRoutesProvider
from src.routing.haversine_route import HaversineRouteProvider
from src.routing.openrouteservice_route import OpenRouteServiceRouteProvider
from src.routing.route_profiles import RouteProfile, google_modifiers, ors_avoid_features
from src.routing.service import RoutingService


class TestProfiles:
    def test_no_highway_no_toll_modifiers(self):
        assert google_modifiers(RouteProfile.NO_HIGHWAY_NO_TOLL)["avoidTolls"] is True
        assert google_modifiers(RouteProfile.NO_HIGHWAY_NO_TOLL)["avoidHighways"] is True
        assert ors_avoid_features(RouteProfile.NO_HIGHWAY_NO_TOLL) == ["tollways", "highways"]
        assert ors_avoid_features(RouteProfile.FASTEST) == []

    def test_haversine_never_fakes_toll(self):
        provider = HaversineRouteProvider()
        route = provider.get_route(
            Customer("C1", 40.0, 29.0, "X").location,
            Customer("C2", 40.5, 29.5, "Y").location,
            RouteProfile.NO_HIGHWAY_NO_TOLL.value,
        )
        assert route.route_profile == "NO_HIGHWAY_NO_TOLL"
        assert route.toll_cost is None
        assert route.toll_cost_type == "UNKNOWN"


class TestProviders:
    def test_ors_provider_requires_env_key(self, monkeypatch):
        monkeypatch.delenv("OPENROUTESERVICE_API_KEY", raising=False)
        try:
            OpenRouteServiceRouteProvider()
            raise AssertionError("expected ValueError without key")
        except ValueError:
            pass
        assert OpenRouteServiceRouteProvider.configured() is False

    def test_google_provider_requires_env_key(self, monkeypatch):
        monkeypatch.delenv("GOOGLE_MAPS_API_KEY", raising=False)
        try:
            GoogleRoutesProvider()
            raise AssertionError("expected ValueError without key")
        except ValueError:
            pass

    def test_build_falls_back_to_haversine_without_keys(self, monkeypatch, tmp_path):
        monkeypatch.delenv("GOOGLE_MAPS_API_KEY", raising=False)
        monkeypatch.delenv("OPENROUTESERVICE_API_KEY", raising=False)
        config = load_config().with_overrides({"routing": {"cache_db": str(tmp_path / "c.sqlite")}})
        service = RoutingService.build(config)
        assert service.provider.name == "HAVERSINE"
        route = service.get_route(
            Customer("C1", 40.0, 29.0, "X").location,
            Customer("C2", 40.5, 29.5, "Y").location,
            route_profile="NO_HIGHWAY_NO_TOLL",
        )
        assert route.distance_meters > 0
        assert route.provider == "HAVERSINE"  # no failure, no fake road data
        assert route.polyline is not None  # straight-line polyline is HAVERSINE-labeled

    def test_fallback_provenance_no_geometry(self, tmp_path):
        class BrokenProvider:
            name = "GOOGLE_ROUTES"

            def get_route(self, o, d, p="FASTEST"):
                raise RuntimeError("api down")

        cache = RouteCache(tmp_path / "c.sqlite", precision=3)
        service = RoutingService(provider=BrokenProvider(), cache=cache)
        route = service.get_route(
            Customer("C1", 40.0, 29.0, "X").location,
            Customer("C2", 40.5, 29.5, "Y").location,
            route_profile="NO_HIGHWAY_NO_TOLL",
        )
        assert route.provider == "HAVERSINE_FALLBACK"
        assert route.polyline is None  # NEVER draw fake road geometry on fallback
        assert route.toll_cost_type == "UNKNOWN"


class TestCacheV3:
    def test_cache_roundtrips_new_columns(self, tmp_path):
        cache = RouteCache(tmp_path / "c.sqlite", precision=3)
        o = Customer("C1", 40.21482, 29.01291, "X").location
        d = Customer("C2", 41.0, 29.0, "Y").location
        cache.put(
            o, d, "DRIVE",
            {"distance_meters": 12345.0, "duration_seconds": 720.0, "polyline": "abc",
             "provider": "OPENROUTESERVICE", "toll_cost": None, "toll_currency": None,
             "toll_cost_type": "UNKNOWN", "uses_toll": False, "uses_highway": False},
            route_profile="NO_HIGHWAY_NO_TOLL",
        )
        entry = cache.get(o, d, "DRIVE", "NO_HIGHWAY_NO_TOLL")
        assert entry is not None
        assert entry["provider"] == "OPENROUTESERVICE"
        assert entry["uses_toll"] is False
        assert entry["toll_cost_type"] == "UNKNOWN"
        # same points, different profile -> different cache record
        assert cache.get(o, d, "DRIVE", "FASTEST") is None
