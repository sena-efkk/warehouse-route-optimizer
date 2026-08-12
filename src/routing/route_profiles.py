"""v2 route profiles (Sprint 4 / 17 / 34).

FASTEST     toll roads + highways allowed
NO_TOLL     avoid toll roads (highways still allowed)
NO_HIGHWAY  avoid highways

Note: "no toll" and "no highway" are NOT the same thing.
"""

from __future__ import annotations

from enum import Enum


class RouteProfile(str, Enum):
    FASTEST = "FASTEST"
    NO_TOLL = "NO_TOLL"
    NO_HIGHWAY = "NO_HIGHWAY"
    NO_HIGHWAY_NO_TOLL = "NO_HIGHWAY_NO_TOLL"  # v3 default: free, avoids highways


def google_modifiers(profile: RouteProfile | str) -> dict:
    """Maps a profile to Google Routes RouteModifiers fields."""
    profile = RouteProfile(profile)
    return {
        "avoidTolls": profile in (RouteProfile.NO_TOLL, RouteProfile.NO_HIGHWAY_NO_TOLL),
        "avoidHighways": profile in (RouteProfile.NO_HIGHWAY, RouteProfile.NO_HIGHWAY_NO_TOLL),
        "avoidFerries": False,
    }


def ors_avoid_features(profile: RouteProfile | str) -> list[str]:
    """Maps a profile to OpenRouteService avoid_features.

    OpenRouteService supports: tollways, highways, ferries, ...
    Parameters the provider does NOT support are simply not sent.
    """
    profile = RouteProfile(profile)
    features: list[str] = []
    if profile in (RouteProfile.NO_TOLL, RouteProfile.NO_HIGHWAY_NO_TOLL):
        features.append("tollways")
    if profile in (RouteProfile.NO_HIGHWAY, RouteProfile.NO_HIGHWAY_NO_TOLL):
        features.append("highways")
    return features
