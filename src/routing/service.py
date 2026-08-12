"""Sprint 26-30 - routing service: provider chain, cache, fallback,
candidate selection and cost matrix.

Flow:
    Optimizer
      -> CostMatrix
        -> RoutingService
          -> RouteProvider (Google Routes | Haversine fallback)
            -> RouteCache (SQLite)

Every RouteInfo records provider + cache_hit (routing data provenance).
"""

from __future__ import annotations

from dataclasses import dataclass

from src.config.config import Config
from src.distance.base import DistanceInfo, IDistanceProvider
from src.distance.haversine import HaversineDistanceProvider, haversine_km
from src.domain.models import Customer, GeoPoint, Order, Warehouse
from src.routing.base import CostMatrixEntry, RouteInfo, RouteProvider
from src.routing.cache import RouteCache
from src.routing.google_routes import GoogleRoutesProvider
from src.routing.haversine_route import HaversineRouteProvider
from src.routing.openrouteservice_route import OpenRouteServiceRouteProvider
from src.routing.route_profiles import RouteProfile
from src.simulation.cost import CostModel


@dataclass
class RoutingService:
    """Composes providers + cache. Never raises on provider failures:
    it always degrades to Haversine with an explicit HAVERSINE_FALLBACK tag.
    """

    provider: RouteProvider
    cache: RouteCache | None = None
    travel_mode: str = "DRIVE"

    @classmethod
    def build(
        cls,
        config: Config,
        google_provider: RouteProvider | None = None,
        haversine_provider: RouteProvider | None = None,
    ) -> "RoutingService":
        haversine = haversine_provider or HaversineRouteProvider()
        cache = RouteCache(
            config.get("routing.cache_db", "data/outputs/route_cache.sqlite"),
            precision=int(config.get("routing.cache_rounding_precision", 3)),
        )
        mode = str(config.get("routing.provider", "AUTO")).upper()
        provider: RouteProvider = haversine
        if mode in ("AUTO", "OPENROUTESERVICE") and OpenRouteServiceRouteProvider.configured():
            provider = OpenRouteServiceRouteProvider(ors_profile=str(config.get("routing.ors_profile", "driving-car")))
        elif mode in ("AUTO", "GOOGLE_ROUTES") and GoogleRoutesProvider.configured():
            provider = google_provider or GoogleRoutesProvider(
                ask_toll_estimate=bool(config.get("routing.ask_toll_estimate", True)),
                vehicle_type=str(config.get("routing.vehicle_type", "TRUCK")),
            )
        elif mode == "GOOGLE_ROUTES" and not GoogleRoutesProvider.configured():
            provider = haversine  # honest fallback: no key, no pretending
        return cls(
            provider=provider,
            cache=cache,
            travel_mode=str(config.get("routing.travel_mode", "DRIVE")),
        )

    def get_route(
        self,
        origin: GeoPoint,
        destination: GeoPoint,
        route_profile: str = "NO_HIGHWAY_NO_TOLL",
        vehicle_type: str = "TRUCK",
    ) -> RouteInfo:
        if self.cache is not None:
            cached = self.cache.get(origin, destination, self.travel_mode, route_profile, vehicle_type)
            if cached is not None:
                return RouteInfo(
                    origin=origin,
                    destination=destination,
                    distance_meters=cached["distance_meters"],
                    duration_seconds=cached["duration_seconds"],
                    polyline=cached["polyline"],
                    provider=cached["provider"],
                    cache_hit=True,
                    route_profile=route_profile,
                    toll_cost=cached.get("toll_cost"),
                    toll_currency=cached.get("toll_currency"),
                    toll_cost_type=cached.get("toll_cost_type"),
                    uses_toll=cached.get("uses_toll"),
                    uses_highway=cached.get("uses_highway"),
                    vehicle_type=vehicle_type,
                )
        try:
            route = self.provider.get_route(origin, destination, route_profile)
        except Exception:  # noqa: BLE001 - provider failures must not crash the simulation
            haversine = HaversineRouteProvider()
            route = haversine.get_route(origin, destination, route_profile)
            route = RouteInfo(
                origin=route.origin,
                destination=route.destination,
                distance_meters=route.distance_meters,
                duration_seconds=route.duration_seconds,
                polyline=None,  # NEVER fake real road geometry
                provider="HAVERSINE_FALLBACK",
                cache_hit=False,
                route_profile=route_profile,
                toll_cost=None,
                toll_currency=None,
                toll_cost_type="UNKNOWN",
                uses_toll=None,
                uses_highway=None,
                vehicle_type=vehicle_type,
            )
        if self.cache is not None and route.provider != "HAVERSINE_FALLBACK":
            self.cache.put(
                origin, destination, self.travel_mode,
                {
                    "distance_meters": route.distance_meters,
                    "duration_seconds": route.duration_seconds,
                    "polyline": route.polyline,
                    "provider": route.provider,
                    "toll_cost": route.toll_cost,
                    "toll_currency": route.toll_currency,
                    "toll_cost_type": route.toll_cost_type,
                    "uses_toll": route.uses_toll,
                    "uses_highway": route.uses_highway,
                    "expires_at": route.expires_at,
                },
                route_profile=route_profile,
                vehicle_type=vehicle_type,
            )
        return route

    def get_route_matrix(
        self, origins: list[GeoPoint], destinations: list[GeoPoint], route_profile: str = "FASTEST"
    ) -> list[list[RouteInfo]]:
        try:
            matrix = self.provider.get_route_matrix(origins, destinations, route_profile)
        except Exception:  # noqa: BLE001
            haversine = HaversineRouteProvider()
            matrix = haversine.get_route_matrix(origins, destinations, route_profile)
        # fill cache for non-fallback rows
        if self.cache is not None:
            for o, row in zip(origins, matrix):
                for d, route in zip(destinations, row):
                    if route.provider != "HAVERSINE_FALLBACK":
                        self.cache.put(o, d, self.travel_mode, {
                            "distance_meters": route.distance_meters,
                            "duration_seconds": route.duration_seconds,
                            "polyline": route.polyline,
                            "provider": route.provider,
                            "toll_cost": route.toll_cost,
                            "toll_currency": route.toll_currency,
                            "expires_at": route.expires_at,
                        }, route_profile=route_profile)
        return matrix

    def stats(self) -> dict[str, int]:
        return self.cache.stats() if self.cache else {}


class HybridDistanceAdapter(IDistanceProvider):
    """Sprint 27 - two-stage candidate routing:

    Step 1: Haversine picks the candidate_warehouse_count nearest warehouses.
    Step 2: RoutingService returns precise road distance/duration for them;
            the rest keep Haversine estimates (never call the API).
    """

    name = "HYBRID_ROUTE"

    def __init__(self, service: RoutingService, candidate_count: int = 5, default_profile: str = "NO_HIGHWAY_NO_TOLL"):
        self.service = service
        self.candidate_count = candidate_count
        self.default_profile = default_profile
        self.haversine = HaversineDistanceProvider()

    def candidates(
        self, customer: Customer, warehouses: list[Warehouse]
    ) -> list[Warehouse]:
        ranked = sorted(
            warehouses,
            key=lambda w: haversine_km(customer.latitude, customer.longitude, w.latitude, w.longitude),
        )
        return ranked[: self.candidate_count]

    def distance(self, origin: GeoPoint, destination: GeoPoint) -> float:
        return self.haversine.distance(origin, destination)

    def build_order_info(self, order: Order, customer: Customer, warehouses: list[Warehouse]) -> dict[str, DistanceInfo]:
        candidates = self.candidates(customer, warehouses)
        candidate_ids = {w.warehouse_id for w in candidates}
        info: dict[str, DistanceInfo] = {}
        for wh in warehouses:
            if wh.warehouse_id in candidate_ids:
                route = self.service.get_route(customer.location, wh.location, self.default_profile)
                info[wh.warehouse_id] = DistanceInfo(
                    distance_km=round(route.distance_km, 3),
                    duration_minutes=round(route.duration_seconds / 60.0, 1) if route.duration_seconds else None,
                    provider=route.provider,
                    cache_hit=route.cache_hit,
                    polyline=route.polyline,
                    route_profile=route.route_profile,
                    toll_cost=route.toll_cost,
                    toll_currency=route.toll_currency,
                    toll_cost_type=route.toll_cost_type,
                    uses_toll=route.uses_toll,
                    uses_highway=route.uses_highway,
                )
            else:
                km = haversine_km(customer.latitude, customer.longitude, wh.latitude, wh.longitude)
                info[wh.warehouse_id] = DistanceInfo(distance_km=round(km, 3), provider="HAVERSINE")
        return info

    def dual_route_info(self, customer: Customer, wh: Warehouse) -> list[DistanceInfo]:
        """FASTEST + NO_TOLL routes for route economics display."""
        out = []
        for profile in ("FASTEST", "NO_TOLL"):
            route = self.service.get_route(customer.location, wh.location, route_profile=profile)
            out.append(
                DistanceInfo(
                    distance_km=round(route.distance_km, 3),
                    duration_minutes=round(route.duration_seconds / 60.0, 1) if route.duration_seconds else None,
                    provider=route.provider,
                    cache_hit=route.cache_hit,
                    polyline=route.polyline,
                    route_profile=profile,
                    toll_cost=route.toll_cost,
                    toll_currency=route.toll_currency,
                )
            )
        return out

    def build_cost_matrix(
        self,
        order: Order,
        customer: Customer,
        warehouses: list[Warehouse],
        cost_model: CostModel,
    ) -> list[CostMatrixEntry]:
        """Sprint 30 - normalized view for the optimizer."""
        info = self.build_order_info(order, customer, warehouses)
        entries = []
        for wh in warehouses:
            di = info[wh.warehouse_id]
            entries.append(
                CostMatrixEntry(
                    warehouse_id=wh.warehouse_id,
                    customer_id=customer.customer_id,
                    distance_km=di.distance_km,
                    duration_minutes=di.duration_minutes,
                    estimated_transport_cost=cost_model.shipment_cost(
                        di.distance_km, 1, di.duration_minutes
                    ),
                    provider=di.provider,
                    cache_hit=di.cache_hit,
                )
            )
        return entries
