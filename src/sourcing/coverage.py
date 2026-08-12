"""v2 - warehouse coverage ranking and least-cost splitting.

For every order this answers, warehouse by warehouse:
  - how many units of the basket can this warehouse REALLY deliver
    (item-level quantity check: stock >= demanded quantity, not just
    "SKU exists")?
  - what is the coverage rate, the distance, the estimated cost?
  - why is warehouse X ranked before warehouse Y?

Ranking priority: full coverage first (cheapest full first), then
partial coverage, then insufficient. When no single warehouse covers the
whole basket, the least-cost split is produced (GreedyStrategy) with a
reason per warehouse.

Works on domain objects only, so real (web-scraped) order/inventory CSV
data plugs in unchanged via src/data_generation/loaders.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from src.domain.models import Customer, Order
from src.sourcing.base import SourcingContext, build_assignment


@dataclass
class CoverageRow:
    warehouse_id: str
    name: str
    wtype: str
    stock_map: dict[str, int]          # basket sku -> available stock
    full_line_units: int               # units of items with stock >= qty
    total_units: int
    coverage_rate: float               # 0..1 (full_line_units / total_units)
    missing_skus: list[str] = field(default_factory=list)
    distance_km: float = 0.0
    estimated_cost: float = 0.0
    rank_label: str = ""
    rank_order: int = 0

    def stock_cell(self, sku: str, qty: int) -> tuple[int, str]:
        """(stock, status) with status in {tam, kismi, yok}."""
        stock = self.stock_map.get(sku, 0)
        if stock >= qty:
            return stock, "tam"
        if stock > 0:
            return stock, "kismi"
        return stock, "yok"


def coverage_rows_for_order(order: Order, customer: Customer, ctx: SourcingContext) -> list[CoverageRow]:
    rows: list[CoverageRow] = []
    for w in ctx.warehouses:
        stock_map = {i.sku: ctx.inventory.get(w.warehouse_id, i.sku) for i in order.items}
        full_units = sum(i.quantity for i in order.items if stock_map[i.sku] >= i.quantity)
        total = order.total_units
        rate = (full_units / total) if total else 0.0
        missing = [i.sku for i in order.items if stock_map[i.sku] < i.quantity]
        distance = ctx.distance_km(w.warehouse_id, customer)
        duration = ctx.duration_minutes(w.warehouse_id)
        used_lines = sum(1 for i in order.items if stock_map[i.sku] > 0)
        cost = ctx.cost_model.shipment_cost(distance, used_lines, duration, ctx.toll_cost(w.warehouse_id))
        rows.append(
            CoverageRow(
                warehouse_id=w.warehouse_id,
                name=w.name,
                wtype=w.type,
                stock_map=stock_map,
                full_line_units=full_units,
                total_units=total,
                coverage_rate=round(rate, 4),
                missing_skus=missing,
                distance_km=round(distance, 2),
                estimated_cost=round(cost, 2),
            )
        )
    # priority: full coverage first (cheapest first), then partial, then insufficient
    rows.sort(key=lambda r: (-r.coverage_rate, r.estimated_cost, r.distance_km))
    full_rank = 0
    for idx, row in enumerate(rows, start=1):
        row.rank_order = idx
        if row.coverage_rate == 1.0:
            full_rank += 1
            row.rank_label = "ÖNCELİKLİ (tam karşılama, en ucuz)" if full_rank == 1 else "TAM KARŞILAMA"
        elif row.coverage_rate >= 0.5:
            row.rank_label = "KISMİ (yarısından fazlasını karşılar)"
        elif row.coverage_rate > 0:
            row.rank_label = "KISMİ"
        else:
            row.rank_label = "YETERSİZ (bu sepeti karşılayamaz)"
    return rows


def least_cost_split(order: Order, customer: Customer, ctx: SourcingContext) -> dict:
    """Least-cost split when no single warehouse covers the basket.

    Returns the greedy solution plus a per-warehouse reason line.
    """
    from src.sourcing.greedy_sourcing import GreedyStrategy

    result = GreedyStrategy().source(order, customer, ctx)
    reasons = []
    for a in result.assignments:
        items_txt = ", ".join(f"{i.sku} x{i.quantity}" for i in a.items)
        reasons.append(
            {
                "warehouse_id": a.warehouse_id,
                "items": items_txt,
                "distance_km": round(a.distance_km, 1),
                "estimated_cost": a.estimated_cost,
                "reason": (
                    f"{a.warehouse_id} bu ürünleri stok adeti yeterli olduğu için karşıladı; "
                    f"kalan sepeti en düşük ek maliyetle tamamlayan depo olarak seçildi."
                ),
            }
        )
    return {
        "result": result,
        "reasons": reasons,
        "unfulfilled": result.unfulfilled_items,
    }


def warehouse_rank_explanation(rows: list[CoverageRow]) -> str:
    """One-paragraph Turkish explanation of the ranking."""
    if not rows:
        return "Aday depo bulunamadı."
    top = rows[0]
    text = f"Öncelikli depo <b>{top.warehouse_id}</b>: sepetin %{top.coverage_rate * 100:.0f}'ünü karşılıyor"
    if top.coverage_rate < 1.0:
        missing = ", ".join(f"{sku} x" for sku in top.missing_skus)
        text += f"; eksikler: {missing}"
    text += "."
    full = [r for r in rows if r.coverage_rate == 1.0]
    if len(full) > 1:
        text += f" Sepeti tamamen karşılayabilen {len(full)} depo var; en ucuzu önceliklendirildi."
    if top.coverage_rate < 1.0:
        text += " Hiçbir depo sepeti tek başına karşılayamadığı için en az maliyetli bölme önerilir."
    return text
