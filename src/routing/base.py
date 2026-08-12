"""Sprint 26 - routing provider abstraction (RouteProvider).

The domain never sees Google. Application code talks to RouteService;
only infrastructure implements concrete providers. This enables swapping
Google Routes / OpenRouteService / HERE / OSRM later.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone

from src.domain.models import GeoPoint
from src.routing.route_profiles import RouteProfile


@dataclass(frozen=True)
class RouteInfo:
    origin: GeoPoint
    destination: GeoPoint
    distance_meters: float
    duration_seconds: float | None = None
    polyline: str | None = None
    provider: str = "HAVERSINE"
    cache_hit: bool = False
    calculated_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    route_profile: str = RouteProfile.FASTEST.value
    toll_cost: float | None = None      # None => UNKNOWN_TOLL_COST
    toll_currency: str | None = None
    toll_cost_type: str | None = None   # REAL | SYNTHETIC | UNKNOWN
    uses_toll: bool | None = None       # None => provider did not report
    uses_highway: bool | None = None
    vehicle_type: str = "TRUCK"
    expires_at: str | None = None

    @property
    def distance_km(self) -> float:
        return self.distance_meters / 1000.0


@dataclass(frozen=True)
class CostMatrixEntry:
    """Normalized routing information an optimizer is allowed to see.

    The optimizer never sees raw API responses - only this normalized view.
    """

    warehouse_id: str
    customer_id: str
    distance_km: float
    duration_minutes: float | None
    estimated_transport_cost: float
    provider: str
    cache_hit: bool


class RouteProvider(ABC):
    """Road-routing provider interface (infrastructure layer)."""

    name: str = "base"

    @abstractmethod
    def get_route(
        self,
        origin: GeoPoint,
        destination: GeoPoint,
        route_profile: str = "FASTEST",
    ) -> RouteInfo:
        """Single route with distance, duration, toll and optional polyline."""

    def get_route_matrix(
        self, origins: list[GeoPoint], destinations: list[GeoPoint], route_profile: str = "FASTEST"
    ) -> list[list[RouteInfo]]:
        """Fallback implementation: N x M individual calls."""
        return [
            [self.get_route(o, d, route_profile) for d in destinations]
            for o in origins
        ]
