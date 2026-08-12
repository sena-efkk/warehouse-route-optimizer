"""Haversine great-circle distance provider (vectorized)."""

from __future__ import annotations

import math

import numpy as np

from src.distance.base import IDistanceProvider
from src.domain.models import GeoPoint

EARTH_RADIUS_KM = 6371.0088


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(a))


def haversine_km_vectorized(
    lat: np.ndarray, lon: np.ndarray, lat2: float, lon2: float
) -> np.ndarray:
    phi1, phi2 = np.radians(lat), np.radians(lat2)
    dphi = np.radians(lat - lat2)
    dlambda = np.radians(lon - lon2)
    a = np.sin(dphi / 2) ** 2 + np.cos(phi1) * np.cos(phi2) * np.sin(dlambda / 2) ** 2
    return 2 * EARTH_RADIUS_KM * np.arcsin(np.sqrt(a))


class HaversineDistanceProvider(IDistanceProvider):
    name = "HAVERSINE"

    def distance(self, origin: GeoPoint, destination: GeoPoint) -> float:
        return haversine_km(origin.latitude, origin.longitude, destination.latitude, destination.longitude)
