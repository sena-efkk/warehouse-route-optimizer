"""Distance engine tests with known coordinates."""

from __future__ import annotations

from src.distance.haversine import HaversineDistanceProvider, haversine_km
from src.domain.models import GeoPoint


class TestHaversine:
    def test_zero_distance(self):
        p = GeoPoint(40.2, 29.1)
        assert haversine_km(40.2, 29.1, 40.2, 29.1) == pytest_approx(0.0)

    def test_known_istanbul_ankara(self):
        # Istanbul (41.0082, 28.9784) -> Ankara (39.9334, 32.8597) ~ 351 km
        d = haversine_km(41.0082, 28.9784, 39.9334, 32.8597)
        assert 340 < d < 365, d

    def test_known_istanbul_london(self):
        # Istanbul -> London great-circle distance ~ 2501 km
        d = haversine_km(41.0082, 28.9784, 51.5074, -0.1278)
        assert 2450 < d < 2550, d

    def test_symmetry(self):
        a = GeoPoint(40.1, 29.0)
        b = GeoPoint(41.0, 28.9)
        provider = HaversineDistanceProvider()
        assert abs(provider.distance(a, b) - provider.distance(b, a)) < 1e-9

    def test_provider_name(self):
        assert HaversineDistanceProvider().name == "HAVERSINE"


def pytest_approx(value):
    return value
