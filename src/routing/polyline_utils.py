"""Google polyline encode/decode (without external deps)."""

from __future__ import annotations


def encode_coords(coords: list[tuple[float, float]]) -> str:
    """Encode [(lat, lon), ...] with the Google polyline algorithm."""
    if not coords:
        return ""
    out: list[str] = []
    prev_lat = prev_lon = 0

    def _encode_value(value: int) -> None:
        # standard: value = (value << 1) ^ (~value >> 31); negative values
        # become ~(value << 1) in Python's infinite two's complement
        value = value << 1 if value >= 0 else ~(value << 1)
        while value >= 0x20:
            out.append(chr((0x20 | (value & 0x1F)) + 63))
            value >>= 5
        out.append(chr(value + 63))

    for lat, lon in coords:
        lat5 = round(lat * 1e5)
        lon5 = round(lon * 1e5)
        _encode_value(lat5 - prev_lat)
        _encode_value(lon5 - prev_lon)
        prev_lat, prev_lon = lat5, lon5
    return "".join(out)


def decode_polyline(encoded: str) -> list[tuple[float, float]]:
    coords: list[tuple[float, float]] = []
    index = 0
    lat = lon = 0
    while index < len(encoded):
        result = 0
        shift = 0
        while True:
            b = ord(encoded[index]) - 63
            index += 1
            result |= (b & 0x1F) << shift
            shift += 5
            if b < 0x20:
                break
        delta = ~(result >> 1) if result & 1 else result >> 1
        lat += delta
        result = 0
        shift = 0
        while True:
            b = ord(encoded[index]) - 63
            index += 1
            result |= (b & 0x1F) << shift
            shift += 5
            if b < 0x20:
                break
        delta = ~(result >> 1) if result & 1 else result >> 1
        lon += delta
        coords.append((lat / 1e5, lon / 1e5))
    return coords


def straight_line_polyline(origin, destination) -> str:
    return encode_coords([(origin.latitude, origin.longitude), (destination.latitude, destination.longitude)])
