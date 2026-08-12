"""Sprint 20 / 33 / 35 / 36 - folium maps.

Maps are interactive HTML files; they are built for single-order inspection
and inventory analysis, never for plotting 5000 orders at once.
"""

from __future__ import annotations

from pathlib import Path

import folium
from folium.plugins import HeatMap

from src.domain.models import Customer, Order, ShipmentAssignment, Warehouse


def _warehouse_popup(w: Warehouse, extra: str = "") -> str:
    return f"<b>{w.warehouse_id}</b> {w.name}<br>type: {w.type}<br>{extra}"


def add_legend(m: folium.Map, items: list[tuple[str, str]]) -> folium.Map:
    """Add a compact explanation box (south-west corner) to a folium map.

    items = [(label_turkish, color_or_css), ...]
    """
    rows = []
    for label, color in items:
        rows.append(
            f'<div style="display:flex;align-items:center;gap:6px;margin:2px 0;">'
            f'<span style="width:12px;height:12px;background:{color};border-radius:3px;'
            f'border:1px solid #888;flex:0 0 12px;"></span>'
            f'<span>{label}</span></div>'
        )
    html = (
        '<div style="position:fixed;bottom:16px;left:16px;z-index:9999;'
        'background:rgba(255,255,255,0.96);padding:10px 14px;border-radius:10px;'
        'border:1px solid #d0d5dd;box-shadow:0 2px 8px rgba(0,0,0,0.15);'
        'font-size:12px;font-family:Segoe UI, Arial, sans-serif;max-width:260px;">'
        f'{"".join(rows)}'
        "</div>"
    )
    m.get_root().html.add_child(folium.Element(html))
    return m


def warehouse_network_map(
    warehouses: list[Warehouse],
    out_path: str | Path | None = None,
    title: str = "Warehouse Network",
) -> folium.Map:
    center_lat = sum(w.latitude for w in warehouses) / len(warehouses)
    center_lon = sum(w.longitude for w in warehouses) / len(warehouses)
    m = folium.Map(location=[center_lat, center_lon], zoom_start=7)
    folium.TileLayer("OpenStreetMap").add_to(m)
    for w in warehouses:
        color = "darkred" if w.type == "HUB" else "blue"
        icon = "industry" if w.type == "HUB" else "building"
        folium.Marker(
            [w.latitude, w.longitude],
            popup=folium.Popup(_warehouse_popup(w), max_width=320),
            tooltip=f"{w.warehouse_id} ({w.type})",
            icon=folium.Icon(color=color, icon=icon, prefix="fa"),
        ).add_to(m)
    folium.PolyLine(
        [[w.latitude, w.longitude] for w in warehouses],
        color="gray", weight=0.8, opacity=0.35,
    ).add_to(m)
    if out_path:
        m.save(str(out_path))
    return m


def order_shipment_map(
    order: Order,
    customer: Customer,
    assignments: list[ShipmentAssignment],
    warehouses: list[Warehouse],
    warehouse_by_id: dict[str, Warehouse],
    out_path: str | Path | None = None,
    polylines: dict[str, list[tuple[float, float]]] | None = None,
    ranks: dict[str, int] | None = None,
) -> folium.Map:
    """Fulfillment plan map.

    - Customer pin (green).
    - Selected warehouses: numbered badges (#1/#2/#3) when `ranks` given,
      otherwise truck icons.
    - Real road geometry ONLY from `polylines`. Warehouses without a
      polyline get NO connecting line at all - straight Haversine lines are
      never drawn as if they were routes (v3 rule).
    """
    m = folium.Map(location=[customer.latitude, customer.longitude], zoom_start=8)
    folium.TileLayer("OpenStreetMap").add_to(m)

    folium.Marker(
        [customer.latitude, customer.longitude],
        popup=f"<b>★ Müşteri</b> {customer.customer_id}<br>region: {customer.region}",
        tooltip="★ Customer",
        icon=folium.Icon(color="green", icon="star", prefix="fa"),
    ).add_to(m)

    colors = ["#C0392B", "#E67E22", "#1E8449", "#8E44AD", "#2C3E50"]
    for i, a in enumerate(assignments):
        w = warehouse_by_id[a.warehouse_id]
        color = colors[i % len(colors)]
        items = "<br>".join(f"{it.sku} x{it.quantity}" for it in a.items)
        rank = (ranks or {}).get(a.warehouse_id)
        rank_html = f"<b>#{rank}</b><br>" if rank else ""
        if rank:
            icon = folium.DivIcon(
                html=(
                    f'<div style="background:{color};color:white;border-radius:50%;width:26px;'
                    f'height:26px;display:flex;align-items:center;justify-content:center;'
                    f'font-weight:700;font-size:13px;border:2px solid white;">{rank}</div>'
                )
            )
        else:
            icon = folium.Icon(color=color, icon="truck", prefix="fa")
        folium.Marker(
            [w.latitude, w.longitude],
            popup=folium.Popup(
                f"<b>{rank_html}{w.warehouse_id}</b> {w.name}<br>shipped:<br>{items}<br>"
                f"distance: {a.distance_km:.1f} km",
                max_width=320,
            ),
            tooltip=f"{w.warehouse_id} -> {a.distance_km:.1f} km",
            icon=icon,
        ).add_to(m)

        polyline = (polylines or {}).get(a.warehouse_id)
        if polyline:
            folium.PolyLine(polyline, color=color, weight=3, opacity=0.85).add_to(m)
        # no polyline -> NO line at all (never fake road geometry)

    if out_path:
        m.save(str(out_path))
    return m


def inventory_sku_map(
    warehouses: list[Warehouse],
    inventory_lookup,
    sku: str,
    out_path: str | Path | None = None,
) -> folium.Map:
    """Warehouse markers sized/intensity by stock of a single SKU."""
    center_lat = sum(w.latitude for w in warehouses) / len(warehouses)
    center_lon = sum(w.longitude for w in warehouses) / len(warehouses)
    m = folium.Map(location=[center_lat, center_lon], zoom_start=7)
    folium.TileLayer("OpenStreetMap").add_to(m)
    max_stock = max(inventory_lookup(w.warehouse_id, sku) for w in warehouses) or 1
    for w in warehouses:
        stock = inventory_lookup(w.warehouse_id, sku)
        radius = 5 + 18 * (stock / max_stock) if stock > 0 else 4
        color = "blue" if stock > 0 else "gray"
        fill = "blue" if stock > 0 else "white"
        folium.CircleMarker(
            [w.latitude, w.longitude],
            radius=radius,
            color=color,
            fill=True,
            fill_color=fill,
            fill_opacity=0.6,
            popup=folium.Popup(f"<b>{w.warehouse_id}</b> {w.name}<br>SKU {sku} stock: <b>{stock}</b>", max_width=300),
            tooltip=f"{w.warehouse_id}: {stock}",
        ).add_to(m)
    if out_path:
        m.save(str(out_path))
    return m


def split_hotspot_map(
    region_stats: list[dict],
    out_path: str | Path | None = None,
    center: tuple[float, float] = (40.5, 29.5),
) -> folium.Map:
    """Heatmap of split intensity per customer region."""
    m = folium.Map(location=list(center), zoom_start=7)
    folium.TileLayer("OpenStreetMap").add_to(m)
    heat_data = []
    for row in region_stats:
        heat_data.append([row["center_lat"], row["center_lon"], row["split_rate"] * row["orders"]])
        folium.Marker(
            [row["center_lat"], row["center_lon"]],
            popup=f"<b>{row['region']}</b><br>orders: {row['orders']}<br>split rate: {row['split_rate']:.1%}",
            icon=folium.Icon(color="red" if row["split_rate"] > 0.3 else "orange" if row["split_rate"] > 0.15 else "blue", icon="info-sign"),
        ).add_to(m)
    HeatMap(heat_data, radius=30, blur=20, min_opacity=0.3).add_to(m)
    if out_path:
        m.save(str(out_path))
    return m
