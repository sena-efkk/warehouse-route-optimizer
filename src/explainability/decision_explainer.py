"""v2 - DecisionExplainer: why this warehouse, why not the nearest one.

Produces reason codes, Turkish bullets, a cost breakdown and a
counterfactual ("what would happen if the nearest solution were applied").
"""

from __future__ import annotations

from dataclasses import dataclass, field

from src.domain.models import Customer, Order, SourcingResult
from src.explainability.reason_codes import ReasonCode
from src.sourcing.base import SourcingContext


@dataclass
class CostBreakdown:
    dispatch: float = 0.0
    packaging: float = 0.0
    distance: float = 0.0
    time: float = 0.0
    picking: float = 0.0
    toll: float = 0.0
    split: float = 0.0
    scarcity: float = 0.0
    sla: float = 0.0
    holding: float = 0.0
    unfulfilled: float = 0.0
    # v4 duzeltmesi: kargo (desi tarifesi) kalemi ShipmentAssignment.estimated_cost
    # icinde yer aliyordu ama bu dokumde YOKTU - dolayisiyla total() siparisin
    # gercek maliyetinden dusuk cikiyordu. Dokum ekranda "TOPLAM" olarak
    # gosterildigi icin bu sessiz bir tutarsizlikti.
    kargo: float = 0.0

    def total(self) -> float:
        return round(
            self.dispatch + self.packaging + self.distance + self.time + self.picking
            + self.toll + self.split + self.scarcity + self.sla + self.holding
            + self.kargo + self.unfulfilled,
            2,
        )

    def as_dict(self) -> dict:
        return {
            "Gönderim çıkış (dispatch)": round(self.dispatch, 2),
            "Paketleme": round(self.packaging, 2),
            "Mesafe": round(self.distance, 2),
            "Sürücü/süre": round(self.time, 2),
            "Toplama (picking)": round(self.picking, 2),
            "Yol geçiş (toll)": round(self.toll, 2),
            "Parçalama cezası": round(self.split, 2),
            "Stok kıtlığı riski": round(self.scarcity, 2),
            "SLA": round(self.sla, 2),
            "Stok taşıma": round(self.holding, 2),
            "Kargo (desi tarifesi)": round(self.kargo, 2),
            "Karşılanamayan": round(self.unfulfilled, 2),
        }


@dataclass
class ExplanationResult:
    order_id: str
    reasons: list[ReasonCode] = field(default_factory=list)
    bullets: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    breakdown: CostBreakdown = field(default_factory=CostBreakdown)
    nearest_breakdown: CostBreakdown = field(default_factory=CostBreakdown)
    savings: float = 0.0
    counterfactual: dict = field(default_factory=dict)
    summary: str = ""

    def reason_tr(self) -> list[str]:
        return [r.explanation_tr for r in self.reasons]


def _breakdown(ctx: SourcingContext, result: SourcingResult) -> CostBreakdown:
    cost = ctx.cost_model
    b = CostBreakdown()
    for a in result.assignments:
        b.dispatch += cost.dispatch_cost
        b.packaging += cost.packaging_cost
        b.distance += a.distance_km * cost.cost_per_km
        b.time += (a.duration_minutes or 0.0) * (cost.cost_per_minute + cost.driver_cost_per_minute)
        b.picking += len(a.items) * (cost.handling_cost_per_line + cost.picking_cost_per_line)
        b.toll += a.toll_cost if a.toll_cost is not None else cost.toll_default
        b.scarcity += a.scarcity_cost
        b.sla += a.sla_cost
        b.holding += a.holding_cost
        b.kargo += a.kargo_maliyeti
    b.split = cost.split_cost(result.warehouse_count)
    b.unfulfilled = cost.unfulfilled_penalty(result.unfulfilled_items)
    return b


def explain(
    ctx: SourcingContext,
    order: Order,
    customer: Customer,
    results: dict[str, SourcingResult],
) -> ExplanationResult:
    nearest = results.get("NearestAvailable")
    opt = results.get("Optimizer")
    if nearest is None or opt is None:
        raise ValueError("explain() needs NearestAvailable and Optimizer results")

    reasons: list[ReasonCode] = []
    bullets: list[str] = []
    warnings: list[str] = []

    opt_ids = {a.warehouse_id for a in opt.assignments}
    near_ids = {a.warehouse_id for a in nearest.assignments}

    if opt.warehouse_count < nearest.warehouse_count:
        reasons.append(ReasonCode.AVOIDED_ORDER_SPLIT)
        bullets.append(f"Sipariş parçalanması önlendi: {nearest.warehouse_count} gönderi → {opt.warehouse_count} gönderi")
    if opt.warehouse_count == 1:
        reasons.append(ReasonCode.FULL_BASKET_FROM_SINGLE_WAREHOUSE)
        bullets.append("Sepetin tamamı tek depodan karşılanıyor")
    if opt.estimated_cost < nearest.estimated_cost:
        reasons.append(ReasonCode.LOWER_TOTAL_COST)
        bullets.append(f"Toplam lojistik maliyeti {nearest.estimated_cost:.1f} → {opt.estimated_cost:.1f} ({nearest.estimated_cost - opt.estimated_cost:.1f} birim düşük)")
    if opt.total_distance < nearest.total_distance - 0.01:
        reasons.append(ReasonCode.LOWER_DISTANCE_COST)
        bullets.append(f"Gönderim mesafesi {nearest.total_distance:.1f} → {opt.total_distance:.1f} km")
    opt_scarcity = sum(a.scarcity_cost for a in opt.assignments)
    near_scarcity = sum(a.scarcity_cost for a in nearest.assignments)
    if opt_scarcity < near_scarcity - 0.01:
        reasons.append(ReasonCode.PRESERVED_CRITICAL_STOCK)
        bullets.append(f"Stok kıtlığı cezası {near_scarcity:.1f} → {opt_scarcity:.1f}: kritik (safety stock) stok korunuyor")
    opt_toll = sum((a.toll_cost if a.toll_cost is not None else 0.0) for a in opt.assignments)
    near_toll = sum((a.toll_cost if a.toll_cost is not None else 0.0) for a in nearest.assignments)
    if opt_toll < near_toll - 0.01:
        reasons.append(ReasonCode.LOWER_TOLL_COST)
        bullets.append(f"Yol geçiş ücreti {near_toll:.1f} → {opt_toll:.1f}")
    opt_dur = max([a.duration_minutes or 0.0 for a in opt.assignments] or [0.0])
    near_dur = max([a.duration_minutes or 0.0 for a in nearest.assignments] or [0.0])
    if near_dur > 0 and opt_dur < near_dur - 0.01:
        reasons.append(ReasonCode.BETTER_SLA)
        bullets.append(f"En uzun gönderim süresi {near_dur:.0f} → {opt_dur:.0f} dk (SLA uyumu)")
    if opt_ids == near_ids:
        reasons.append(ReasonCode.SAME_AS_NEAREST)
        bullets.append("Optimizer en yakın depo çözümüyle aynı kararı verdi")

    breakdown = _breakdown(ctx, opt)
    nearest_breakdown = _breakdown(ctx, nearest)
    savings = round(nearest.estimated_cost - opt.estimated_cost, 2)

    if opt.total_distance > nearest.total_distance + 0.01:
        warnings.append(f"En yakın depodan {opt.total_distance - nearest.total_distance:.1f} km daha uzak gönderim yapılıyor (buna rağmen toplam maliyet düşük)")

    counterfactual = {
        "nearest_warehouses": sorted(near_ids),
        "nearest_shipments": nearest.warehouse_count,
        "nearest_cost": nearest.estimated_cost,
        "nearest_distance": round(nearest.total_distance, 1),
        "nearest_split": nearest.split,
        "chosen_warehouses": sorted(opt_ids),
        "chosen_shipments": opt.warehouse_count,
        "chosen_cost": opt.estimated_cost,
        "chosen_distance": round(opt.total_distance, 1),
        "difference": savings,
    }

    chosen_label = ", ".join(opt_ids) if opt_ids else "(yok)"
    summary = (
        f"{chosen_label} öneriliyor. "
        + ("En yakın depo müşteriye daha yakın olmasına rağmen " if warnings and opt_ids else "")
        + f"toplam lojistik maliyet {nearest.estimated_cost:.1f} → {opt.estimated_cost:.1f} "
        + f"({abs(savings):.1f} birim {'tasarruf' if savings >= 0 else 'fark'})."
    )

    return ExplanationResult(
        order_id=order.order_id,
        reasons=reasons,
        bullets=bullets,
        warnings=warnings,
        breakdown=breakdown,
        nearest_breakdown=nearest_breakdown,
        savings=savings,
        counterfactual=counterfactual,
        summary=summary,
    )
