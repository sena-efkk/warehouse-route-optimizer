"""v2 Haversine route provider - fast approximation, no API.

Straight-line routes with an assumed average driving speed. Toll is always
0/unknown for straight lines (no real road data). Profile parameter kept
for interface compatibility with RouteProvider.get_route(..., profile).
"""

from __future__ import annotations

from src.distance.haversine import haversine_km
from src.domain.models import GeoPoint
from src.routing.base import RouteInfo, RouteProvider
from src.routing.polyline_utils import straight_line_polyline
from src.routing.route_profiles import RouteProfile

ASSUMED_AVERAGE_SPEED_KMPH = 60.0
# Slightly slower when avoiding highways (profile realism)
_PROFILE_SPEED_FACTOR = {RouteProfile.FASTEST: 1.0, RouteProfile.NO_TOLL: 0.95, RouteProfile.NO_HIGHWAY: 0.85}


class HaversineRouteProvider(RouteProvider):
    name = "HAVERSINE"

    def get_route(self, origin: GeoPoint, destination: GeoPoint, route_profile: str = RouteProfile.FASTEST.value) -> RouteInfo:
        km = haversine_km(origin.latitude, origin.longitude, destination.latitude, destination.longitude)
        speed = ASSUMED_AVERAGE_SPEED_KMPH * _PROFILE_SPEED_FACTOR.get(RouteProfile(route_profile), 1.0)
        return RouteInfo(
            origin=origin,
            destination=destination,
            distance_meters=round(km * 1000.0, 1),
            duration_seconds=round(km / speed * 3600.0),
            polyline=straight_line_polyline(origin, destination),
            provider=self.name,
            route_profile=RouteProfile(route_profile).value,
            toll_cost=None,           # straight-line estimate: toll unknown, never faked
            toll_currency=None,
            toll_cost_type="UNKNOWN",
            uses_toll=None,
            uses_highway=None,
            vehicle_type="TRUCK",
        )
