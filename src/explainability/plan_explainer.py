"""Phase 5 - plan-level explanation and counterfactual comparison (spec 21, 27).

- explain_plan(): reason codes + Turkish bullets derived from REAL computed
  numbers of a FulfillmentPlan.
- compare_plans(): the "why B and not C?" table + narrative line built from
  actual metric values (never hard-coded).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from src.domain.models import Customer, Order
from src.explainability.reason_codes import ReasonCode
from src.inventory.availability import classify_warehouse
from src.sourcing.base import SourcingContext
from src.sourcing.plan_generator import FulfillmentPlan


@dataclass
class PlanExplanation:
    plan: FulfillmentPlan
    reasons: list[ReasonCode] = field(default_factory=list)
    bullets: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def reason_tr(self) -> list[str]:
        return [r.explanation_tr for r in self.reasons]


def plan_distance_km(plan: FulfillmentPlan, ctx: SourcingContext, customer: Customer) -> float:
    total = 0.0
    for wid in plan.warehouses_used:
        total += ctx.distance_km(wid, customer)
    return round(total, 1)


def plan_duration_max(plan: FulfillmentPlan, ctx: SourcingContext) -> float | None:
    durations = [ctx.duration_minutes(wid) for wid in plan.warehouses_used]
    durations = [d for d in durations if d is not None]
    return round(max(durations), 1) if durations else None


def explain_plan(
    plan: FulfillmentPlan,
    order: Order,
    customer: Customer,
    ctx: SourcingContext,
    alternatives: list[FulfillmentPlan] | None = None,
) -> PlanExplanation:
    explanation = PlanExplanation(plan=plan)
    alternatives = alternatives or []

    if plan.shipments == 1:
        explanation.reasons.append(ReasonCode.FULL_BASKET_SINGLE_WAREHOUSE)
        explanation.bullets.append("Sepetin tamamı tek depodan, tek gönderiyle karşılanıyor")

    alt = alternatives[0] if alternatives else None
    if alt is not None and plan.shipments < alt.shipments:
        explanation.reasons.append(ReasonCode.AVOIDED_ORDER_SPLIT)
        explanation.bullets.append(f"Parçalama önlendi: {alt.shipments} gönderi → {plan.shipments} gönderi")
    if alt is not None and plan.total_cost < alt.total_cost:
        explanation.reasons.append(ReasonCode.LOWER_TOTAL_COST)
        explanation.bullets.append(
            f"Toplam maliyet {alt.total_cost:.1f} → {plan.total_cost:.1f} "
            f"({alt.total_cost - plan.total_cost:.1f} birim düşük)"
        )
    if alt is not None and plan.route_cost < alt.route_cost:
        explanation.reasons.append(ReasonCode.LOWER_ROUTE_COST)
        explanation.bullets.append(f"Rota maliyeti {alt.route_cost:.1f} → {plan.route_cost:.1f}")
    if plan.inventory_risk < (alt.inventory_risk if alt else float("inf")) - 0.01:
        explanation.reasons.append(ReasonCode.LOWER_STOCK_RISK)
        explanation.bullets.append(
            f"Sipariş sonrası stok riski {alt.inventory_risk:.1f} → {plan.inventory_risk:.1f} "
            "(safety stock korunuyor)"
        )
    my_km = plan_distance_km(plan, ctx, customer)
    if alt is not None:
        alt_km = plan_distance_km(alt, ctx, customer)
        if my_km < alt_km - 0.01:
            explanation.reasons.append(ReasonCode.CLOSER_WAREHOUSE)
            explanation.bullets.append(f"Müşteriye daha yakın ({my_km:.1f} km vs {alt_km:.1f} km)")
        elif my_km > alt_km + 0.01:
            explanation.warnings.append(
                f"Rakip çözümden {my_km - alt_km:.1f} km daha uzak "
                f"({my_km:.1f} km vs {alt_km:.1f} km) — buna rağmen toplam maliyet avantajlı"
            )

    for wid in plan.warehouses_used:
        avail = classify_warehouse(ctx.inventory, wid, order)
        shortages = {i.sku: i.shortage for i in avail.items if i.shortage > 0}
        if shortages:
            explanation.warnings.append(
                f"{wid}: sipariş sonrası safety stock altına düşenler → "
                + ", ".join(f"{sku} ({n} eksik)" for sku, n in shortages.items())
            )
    return explanation


def compare_plans(
    chosen: FulfillmentPlan,
    alternative: FulfillmentPlan,
    order: Order,
    customer: Customer,
    ctx: SourcingContext,
) -> dict:
    """'Why B and not C?' - metric table + narrative from real values."""

    def stock_after(wid: str) -> dict[str, int]:
        avail = classify_warehouse(ctx.inventory, wid, order)
        return avail.remaining_stock_map()

    def risk(wid: str) -> float:
        return sum(
            ctx.cost_model.scarcity_penalty(
                ctx.inventory, wid, item.sku, item.quantity, ctx.abc_segment(item.sku)
            )
            for item in order.items
        )

    rows = []
    for label, getter in [
        ("Karşılama", lambda p: "%100" if p.coverage >= 1.0 else f"%{p.coverage * 100:.0f}"),
        ("Gönderi sayısı", lambda p: str(p.shipments)),
        ("Toplam mesafe (km)", lambda p: plan_distance_km(p, ctx, customer)),
        ("Süre (max dk)", lambda p: plan_duration_max(p, ctx) or "-"),
        ("Rota maliyeti (kargo hariç)", lambda p: round(p.route_cost, 1)),
        ("Kargo maliyeti", lambda p: round(p.kargo_cost, 1)),
        ("Stok riski", lambda p: round(p.inventory_risk, 1)),
        ("SLA", lambda p: round(p.sla_cost, 1)),
        ("Split", lambda p: round(p.split_cost, 1)),
        ("Toplam maliyet", lambda p: round(p.total_cost, 1)),
    ]:
        rows.append({"Metrik": label, "Seçilen": getter(chosen), "Alternatif": getter(alternative)})

    chosen_wid = chosen.warehouses_used[0] if len(chosen.warehouses_used) == 1 else None
    alt_wid = alternative.warehouses_used[0] if len(alternative.warehouses_used) == 1 else None
    if chosen_wid and alt_wid:
        for sku in order.items:
            label = f"Sonrası stok: {sku.sku}"
            rows.append({
                "Metrik": label,
                "Seçilen": stock_after(chosen_wid).get(sku.sku, "-"),
                "Alternatif": stock_after(alt_wid).get(sku.sku, "-"),
            })
        rows.append({
            "Metrik": "Stok riski değeri",
            "Seçilen": round(risk(chosen_wid), 1),
            "Alternatif": round(risk(alt_wid), 1),
        })

    diff = alternative.total_cost - chosen.total_cost
    if diff > 0:
        narrative = (
            f"{alt_wid or 'Alternatif'} daha yakın/kısa olsa bile {chosen_wid or 'seçilen'} "
            f"toplamda {diff:.1f} birim daha avantajlıdır."
        )
    else:
        narrative = f"{chosen_wid or 'Seçilen'} toplamda {abs(diff):.1f} birim avantajlıdır."
    return {"rows": rows, "narrative": narrative, "difference": round(diff, 1)}
