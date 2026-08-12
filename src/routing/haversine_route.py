"""Haversine route provider - fast approximation, no API.

Produces straight-line routes with an assumed average driving speed, so the
system works end-to-end without an API key. Provider label distinguishes it
from real road routing (HAVERSINE vs GOOGLE_ROUTES).
"""

from __future__ import annotations

from src.distance.haversine import haversine_km
from src.domain.models import GeoPoint
from src.routing.base import RouteInfo, RouteProvider
from src.routing.polyline_utils import straight_line_polyline

ASSUMED_AVERAGE_SPEED_KMPH = 60.0


class HaversineRouteProvider(RouteProvider):
    name = "HAVERSINE"

    def get_route(self, origin: GeoPoint, destination: GeoPoint) -> RouteInfo:
        km = haversine_km(origin.latitude, origin.longitude, destination.latitude, destination.longitude)
        return RouteInfo(
            origin=origin,
            destination=destination,
            distance_meters=round(km * 1000.0, 1),
            duration_seconds=round(km / ASSUMED_AVERAGE_SPEED_KMPH * 3600.0),
            polyline=straight_line_polyline(origin, destination),
            provider=self.name,
        )
