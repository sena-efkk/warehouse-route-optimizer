"""Sprint 28 + v2 - Google Routes API provider (infrastructure).

- API key read ONLY from the environment (GOOGLE_MAPS_API_KEY).
- Supports route profiles (FASTEST / NO_TOLL / NO_HIGHWAY) via
  RouteModifiers (avoidTolls / avoidHighways).
- Requests toll estimates (extraComputations=TOLLS) when enabled.
  Toll is optional data: absent -> UNKNOWN_TOLL_COST (toll_cost=None).
- On failure the RoutingService falls back to Haversine with a
  HAVERSINE_FALLBACK tag.
"""

from __future__ import annotations

import json
import os
import urllib.request

from src.domain.models import GeoPoint
from src.routing.base import RouteInfo, RouteProvider
from src.routing.polyline_utils import decode_polyline
from src.routing.route_profiles import RouteProfile, google_modifiers

COMPUTE_ROUTES_URL = "https://routes.googleapis.com/directions/v2:computeRoutes"
COMPUTE_ROUTE_MATRIX_URL = "https://routes.googleapis.com/distanceMatrix/v2:computeRouteMatrix"

FIELD_MASK_ROUTE = "routes.duration,routes.distanceMeters,routes.polyline.encodedPolyline,routes.travelAdvisory.tollInfo"
FIELD_MASK_MATRIX = "originIndex,destinationIndex,duration,distanceMeters"


class GoogleRoutesProvider(RouteProvider):
    name = "GOOGLE_ROUTES"

    def __init__(self, api_key: str | None = None, travel_mode: str = "DRIVE",
                 ask_toll_estimate: bool = True, vehicle_type: str = "TRUCK", timeout: int = 20):
        self.api_key = api_key or os.environ.get("GOOGLE_MAPS_API_KEY", "")
        if not self.api_key:
            raise ValueError("GOOGLE_MAPS_API_KEY not set; GoogleRoutesProvider cannot be constructed")
        self.travel_mode = travel_mode
        self.ask_toll_estimate = ask_toll_estimate
        self.vehicle_type = vehicle_type
        self.timeout = timeout

    @staticmethod
    def configured() -> bool:
        return bool(os.environ.get("GOOGLE_MAPS_API_KEY", ""))

    def _post(self, url: str, payload: dict, field_mask: str) -> dict:
        body = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=body,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "X-Goog-Api-Key": self.api_key,
                "X-Goog-FieldMask": field_mask,
            },
        )
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def get_route(self, origin: GeoPoint, destination: GeoPoint, route_profile: str = RouteProfile.FASTEST.value) -> RouteInfo:
        payload = {
            "origin": {"location": {"latLng": {"latitude": origin.latitude, "longitude": origin.longitude}}},
            "destination": {"location": {"latLng": {"latitude": destination.latitude, "longitude": destination.longitude}}},
            "travelMode": self.travel_mode,
            "routingPreference": "TRAFFIC_AWARE",
            "routeModifiers": google_modifiers(route_profile),
        }
        if self.ask_toll_estimate:
            payload["extraComputations"] = ["TOLLS"]
        data = self._post(COMPUTE_ROUTES_URL, payload, FIELD_MASK_ROUTE)
        routes = data.get("routes") or []
        if not routes:
            raise RuntimeError("Google Routes API returned no routes")
        route = routes[0]
        toll_cost, toll_currency = _parse_toll(route)
        return RouteInfo(
            origin=origin,
            destination=destination,
            distance_meters=float(route["distanceMeters"]),
            duration_seconds=_parse_duration(route.get("duration")),
            polyline=route.get("polyline", {}).get("encodedPolyline"),
            provider=self.name,
            route_profile=RouteProfile(route_profile).value,
            toll_cost=toll_cost,
            toll_currency=toll_currency,
            vehicle_type=self.vehicle_type,
        )

    def get_route_matrix(self, origins: list[GeoPoint], destinations: list[GeoPoint], route_profile: str = RouteProfile.FASTEST.value) -> list[list[RouteInfo]]:
        payload = {
            "origins": [
                {"waypoint": {"location": {"latLng": {"latitude": o.latitude, "longitude": o.longitude}}}}
                for o in origins
            ],
            "destinations": [
                {"waypoint": {"location": {"latLng": {"latitude": d.latitude, "longitude": d.longitude}}}}
                for d in destinations
            ],
            "travelMode": self.travel_mode,
            "routingPreference": "TRAFFIC_AWARE",
            "routeModifiers": google_modifiers(route_profile),
        }
        if self.ask_toll_estimate:
            payload["extraComputations"] = ["TOLLS"]
        data = self._post(COMPUTE_ROUTE_MATRIX_URL, payload, FIELD_MASK_MATRIX)
        results: dict[tuple[int, int], dict] = {}
        for element in data:
            results[(element["originIndex"], element["destinationIndex"])] = element

        matrix: list[list[RouteInfo]] = []
        for i, o in enumerate(origins):
            row: list[RouteInfo] = []
            for j, d in enumerate(destinations):
                element = results.get((i, j))
                if element is None:
                    row.append(self.get_route(o, d, route_profile))
                    continue
                toll_cost, toll_currency = _parse_toll(element)
                row.append(
                    RouteInfo(
                        origin=o,
                        destination=d,
                        distance_meters=float(element.get("distanceMeters", 0.0)),
                        duration_seconds=_parse_duration(element.get("duration")),
                        polyline=None,
                        provider=self.name,
                        route_profile=RouteProfile(route_profile).value,
                        toll_cost=toll_cost,
                        toll_currency=toll_currency,
                        vehicle_type=self.vehicle_type,
                    )
                )
            matrix.append(row)
        return matrix


def _parse_toll(element: dict) -> tuple[float | None, str | None]:
    """Returns (toll_cost, currency); (None, None) means UNKNOWN_TOLL_COST."""
    try:
        advisory = element.get("travelAdvisory") or element.get("route", {}).get("travelAdvisory") or {}
        prices = (advisory.get("tollInfo") or {}).get("estimatedPrice") or []
        if not prices:
            return None, None
        price = prices[0]
        units = price.get("units", 0)
        nanos = price.get("nanos", 0)
        cost = units + nanos / 1e9
        return round(cost, 2), price.get("currencyCode")
    except (KeyError, TypeError, ValueError):
        return None, None


def _parse_duration(value) -> float | None:
    if not value:
        return None
    if isinstance(value, str) and value.endswith("s"):
        try:
            return float(value[:-1])
        except ValueError:
            return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def decode_google_polyline(route_info: RouteInfo) -> list[tuple[float, float]]:
    """Convenience: polyline -> coordinates for map display."""
    if not route_info.polyline:
        return []
    return decode_polyline(route_info.polyline)
