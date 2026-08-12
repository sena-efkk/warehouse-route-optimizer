"""Sprint 8 - distance engine abstraction.

Business logic never depends on a specific distance implementation.
HaversineDistanceProvider is the fast baseline; RoadDistanceProvider (e.g.
Google Routes via src/routing) can be plugged in without touching sourcing.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

from src.domain.models import GeoPoint


@dataclass(frozen=True)
class DistanceInfo:
    """Rich distance result with routing provenance.

    `provider` distinguishes real road routing (GOOGLE_ROUTES) from the
    Haversine estimate (HAVERSINE / HAVERSINE_FALLBACK) so reports never
    mix up straight-line and road distances.
    """

    distance_km: float
    duration_minutes: float | None = None
    provider: str = "HAVERSINE"
    cache_hit: bool = False
    polyline: str | None = None


class IDistanceProvider(ABC):
    """Returns a distance estimate (km) between two geographic points."""

    name: str = "base"

    @abstractmethod
    def distance(self, origin: GeoPoint, destination: GeoPoint) -> float:
        """Straight-line or road distance in kilometres."""

    def distance_info(self, origin: GeoPoint, destination: GeoPoint) -> DistanceInfo:
        return DistanceInfo(distance_km=self.distance(origin, destination), provider=self.name.upper())
