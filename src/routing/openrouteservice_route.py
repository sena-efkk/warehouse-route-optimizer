"""Phase 3 - OpenRouteService provider (infrastructure).

Free/demo road routing over the OpenStreetMap road network.
API key ONLY from the environment (OPENROUTESERVICE_API_KEY), never in code.

- Real road distance, duration and geometry (polyline).
- avoid_features: tollways / highways (provider-supported parameters only).
- Toll amounts are NOT reported by ORS -> toll_cost=None,
  toll_cost_type="UNKNOWN" (never faked as real).
- get_alternative_routes() asks the provider for alternatives; only routes
  the provider actually returns are returned (never fabricated).
"""

from __future__ import annotations

import json
import os
import urllib.request

from src.domain.models import GeoPoint
from src.routing.base import RouteInfo, RouteProvider
from src.routing.polyline_utils import encode_coords
from src.routing.route_profiles import RouteProfile, ors_avoid_features

ORS_BASE = "https://api.openrouteservice.org/v2/directions"


class OpenRouteServiceRouteProvider(RouteProvider):
    name = "OPENROUTESERVICE"

    def __init__(self, api_key: str | None = None, ors_profile: str = "driving-car", timeout: int = 25):
        self.api_key = api_key or os.environ.get("OPENROUTESERVICE_API_KEY", "")
        if not self.api_key:
            raise ValueError("OPENROUTESERVICE_API_KEY not set; provider cannot be constructed")
        self.ors_profile = ors_profile
        self.timeout = timeout

    @staticmethod
    def configured() -> bool:
        return bool(os.environ.get("OPENROUTESERVICE_API_KEY", ""))

    def _directions(self, origin: GeoPoint, destination: GeoPoint, route_profile: str, alternatives: int = 0) -> dict:
        body = {
            "coordinates": [
                [origin.longitude, origin.latitude],
                [destination.longitude, destination.latitude],
            ],
            "preference": "recommended",
        }
        avoid = ors_avoid_features(route_profile)
        if avoid:
            body["options"] = {"avoid_features": avoid}
        if alternatives > 0:
            body["alternatives"] = alternatives
        req = urllib.request.Request(
            f"{ORS_BASE}/{self.ors_profile}/geojson",
            data=json.dumps(body).encode("utf-8"),
            method="POST",
            headers={"Content-Type": "application/json", "Authorization": self.api_key},
        )
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def get_route(self, origin: GeoPoint, destination: GeoPoint, route_profile: str = RouteProfile.FASTEST.value) -> RouteInfo:
        data = self._directions(origin, destination, route_profile)
        features = data.get("features") or []
        if not features:
            raise RuntimeError("OpenRouteService returned no routes")
        return self._route_from_feature(features[0], origin, destination, route_profile)

    def get_alternative_routes(
        self, origin: GeoPoint, destination: GeoPoint, route_profile: str = RouteProfile.FASTEST.value, max_alternatives: int = 3
    ) -> list[RouteInfo]:
        data = self._directions(origin, destination, route_profile, alternatives=max(0, max_alternatives - 1))
        features = (data.get("features") or [])[:max_alternatives]
        return [
            self._route_from_feature(f, origin, destination, route_profile)
            for f in features
        ]

    def _route_from_feature(self, feature: dict, origin: GeoPoint, destination: GeoPoint, route_profile: str) -> RouteInfo:
        props = feature.get("properties", {})
        summary = props.get("summary", {})
        coords = feature.get("geometry", {}).get("coordinates", [])  # [[lon, lat], ...]
        polyline = encode_coords([(lat, lon) for lon, lat in coords]) if coords else None
        avoid = ors_avoid_features(route_profile)
        return RouteInfo(
            origin=origin,
            destination=destination,
            distance_meters=float(summary.get("distance", 0.0)),
            duration_seconds=float(summary.get("duration", 0.0)),
            polyline=polyline,
            provider=self.name,
            route_profile=RouteProfile(route_profile).value,
            toll_cost=None,
            toll_currency=None,
            toll_cost_type="UNKNOWN",  # ORS does not report toll amounts
            uses_toll=False if "tollways" in avoid else None,
            uses_highway=False if "highways" in avoid else None,
            vehicle_type="TRUCK",
        )
