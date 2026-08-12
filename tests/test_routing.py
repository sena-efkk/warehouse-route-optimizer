"""Routing layer tests (no API key required - fallback path)."""

from __future__ import annotations

from src.domain.models import GeoPoint
from src.routing.cache import RouteCache
from src.routing.haversine_route import HaversineRouteProvider
from src.routing.polyline_utils import decode_polyline, encode_coords
from src.routing.service import RoutingService


class TestPolyline:
    def test_roundtrip(self):
        coords = [(40.12345, 29.54321), (40.2, 29.3)]
        encoded = encode_coords(coords)
        decoded = decode_polyline(encoded)
        for (lat1, lon1), (lat2, lon2) in zip(coords, decoded):
            assert abs(lat1 - lat2) < 0.001
            assert abs(lon1 - lon2) < 0.001


class TestHaversineRouteProvider:
    def test_route_shape(self):
        provider = HaversineRouteProvider()
        route = provider.get_route(GeoPoint(40.0, 29.0), GeoPoint(40.5, 29.5))
        assert route.provider == "HAVERSINE"
        assert route.distance_meters > 0
        assert route.duration_seconds > 0
        assert route.polyline is not None


class TestRouteCache:
    def test_rounding_buckets_similar_coordinates(self, tmp_path):
        cache = RouteCache(tmp_path / "cache.sqlite", precision=3)
        a1 = GeoPoint(40.21482, 29.01291)
        a2 = GeoPoint(40.21499, 29.01310)
        b = GeoPoint(41.0, 29.0)
        assert cache.get(a1, b, "DRIVE") is None
        cache.put(a1, b, "DRIVE", {"distance_meters": 1000.0, "provider": "GOOGLE_ROUTES"})
        entry = cache.get(a2, b, "DRIVE")  # same rounded bucket -> hit
        assert entry is not None and entry["cache_hit"] is True
        assert cache.stats()["hits"] == 1


class TestFallback:
    def test_provider_failure_falls_back_with_tag(self, tmp_path):
        class BrokenProvider:
            name = "GOOGLE_ROUTES"

            def get_route(self, origin, destination):
                raise RuntimeError("no api key / network error")

        cache = RouteCache(tmp_path / "cache.sqlite", precision=3)
        service = RoutingService(provider=BrokenProvider(), cache=cache)
        route = service.get_route(GeoPoint(40.0, 29.0), GeoPoint(40.5, 29.5))
        assert route.provider == "HAVERSINE_FALLBACK"
        assert route.distance_meters > 0

    def test_fallback_results_not_cached(self, tmp_path):
        class BrokenProvider:
            name = "GOOGLE_ROUTES"

            def get_route(self, origin, destination):
                raise RuntimeError("no api key")

        cache = RouteCache(tmp_path / "cache.sqlite", precision=3)
        service = RoutingService(provider=BrokenProvider(), cache=cache)
        service.get_route(GeoPoint(40.0, 29.0), GeoPoint(40.5, 29.5))
        assert cache.stats()["writes"] == 0
