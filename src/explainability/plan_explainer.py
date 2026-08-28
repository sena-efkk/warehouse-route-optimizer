"""Phase 5 - plan-level explanation and counterfactual comparison (spec 21, 27).

- explain_plan(): reason codes + Turkish bullets derived from REAL computed
  numbers of a FulfillmentPlan.
- compare_plans(): the "why #1 and not #2?" table + driver analysis + narrative,
  all built from actual metric values (never hard-coded).

Sunum notu: bu modulun urettigi metinler dogrudan yoneticiye gosterilir.
Bu yuzden her cumle (a) hangi iki plani karsilastirdigini, (b) farkin hangi
maliyet kaleminden dogdugunu ve (c) net sonucu ACIKCA yazmak zorundadir.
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


def _fmt(value: float) -> str:
    """Turkce sayi bicimi: binlik ayraci '.', ondalik ayraci ','.

    (Duz f"{v:,.1f}" ingilizce bicim uretir; sadece ',' -> '.' cevirmek
    1722.6 -> '1.722.6' gibi iki noktali, okunmayan bir cikti verir.)
    """
    return f"{value:,.1f}".replace(",", "\x00").replace(".", ",").replace("\x00", ".")


def explain_plan(
    plan: FulfillmentPlan,
    order: Order,
    customer: Customer,
    ctx: SourcingContext,
    alternatives: list[FulfillmentPlan] | None = None,
    reference_label: str = "rakip plan",
) -> PlanExplanation:
    """Tek bir planin gerekcesi.

    `reference_label`: madde metinlerinde hangi plana kiyasla konusuldugu
    acikca yazilsin diye disaridan verilir ("#2", "#1" gibi). Onceki surumde
    karsilastirma referansi metinde gorunmedigi icin "1 -> 2 gonderi" gibi
    maddeler neye gore soylendigi anlasilmiyordu.
    """
    explanation = PlanExplanation(plan=plan)
    alternatives = alternatives or []

    if plan.shipments == 1:
        explanation.reasons.append(ReasonCode.FULL_BASKET_SINGLE_WAREHOUSE)
        explanation.bullets.append(
            f"Sepetin tamamı tek depodan ({plan.warehouses_used[0]}), tek gönderiyle karşılanıyor "
            "— ek gönderi çıkış maliyeti ve parçalama cezası doğmuyor"
        )

    alt = alternatives[0] if alternatives else None
    if alt is not None and plan.shipments < alt.shipments:
        explanation.reasons.append(ReasonCode.AVOIDED_ORDER_SPLIT)
        explanation.bullets.append(
            f"Parçalama önlendi: {reference_label} {alt.shipments} gönderi gerektiriyordu, "
            f"bu plan {plan.shipments} gönderi ile çözüyor"
        )
    if alt is not None and plan.total_cost < alt.total_cost:
        explanation.reasons.append(ReasonCode.LOWER_TOTAL_COST)
        explanation.bullets.append(
            f"Toplam maliyet {reference_label} ile kıyasla {_fmt(alt.total_cost)} → "
            f"{_fmt(plan.total_cost)} birim ({_fmt(alt.total_cost - plan.total_cost)} birim düşük)"
        )
    if alt is not None and plan.route_cost < alt.route_cost:
        explanation.reasons.append(ReasonCode.LOWER_ROUTE_COST)
        explanation.bullets.append(
            f"Rota maliyeti (çıkış + paketleme + mesafe + sürücü + toplama) "
            f"{_fmt(alt.route_cost)} → {_fmt(plan.route_cost)} birim"
        )
    if plan.inventory_risk < (alt.inventory_risk if alt else float("inf")) - 0.01:
        explanation.reasons.append(ReasonCode.LOWER_STOCK_RISK)
        explanation.bullets.append(
            f"Sipariş sonrası stok riski {_fmt(alt.inventory_risk)} → {_fmt(plan.inventory_risk)} "
            "birim: safety stock (emniyet stoğu) korunuyor"
        )
    my_km = plan_distance_km(plan, ctx, customer)
    if alt is not None:
        alt_km = plan_distance_km(alt, ctx, customer)
        if my_km < alt_km - 0.01:
            explanation.reasons.append(ReasonCode.CLOSER_WAREHOUSE)
            explanation.bullets.append(
                f"Müşteriye daha yakın: {_fmt(my_km)} km, {reference_label} {_fmt(alt_km)} km"
            )
        elif my_km > alt_km + 0.01:
            # NOT: "buna ragmen toplam maliyet avantajli" cumlesi YALNIZCA bu plan
            # gercekten daha ucuzsa dogrudur. Onceki surum bu kontrolu yapmadigi
            # icin #2/#3 kartlarinda (daha pahali planlar) yanlis iddia yaziyordu.
            if plan.total_cost < alt.total_cost - 0.01:
                explanation.warnings.append(
                    f"{reference_label} çözümünden {_fmt(my_km - alt_km)} km daha uzak "
                    f"({_fmt(my_km)} km vs {_fmt(alt_km)} km) — mesafe dezavantajına rağmen "
                    "toplam maliyet avantajlı (gönderi sayısı / kargo / stok riski farkı nedeniyle)"
                )
            else:
                explanation.warnings.append(
                    f"{reference_label} çözümünden hem daha uzak ({_fmt(my_km)} km vs "
                    f"{_fmt(alt_km)} km) hem de toplamda daha pahalı "
                    f"({_fmt(plan.total_cost)} vs {_fmt(alt.total_cost)} birim)"
                )

    for wid in plan.warehouses_used:
        avail = classify_warehouse(ctx.inventory, wid, order)
        shortages = {i.sku: i.shortage for i in avail.items if i.shortage > 0}
        if shortages:
            explanation.warnings.append(
                f"{wid}: sipariş sonrası safety stock altına düşenler → "
                + ", ".join(f"{sku} ({n} adet eksik)" for sku, n in shortages.items())
            )
    return explanation


def compare_plans(
    chosen: FulfillmentPlan,
    alternative: FulfillmentPlan,
    order: Order,
    customer: Customer,
    ctx: SourcingContext,
) -> dict:
    """'Neden #1, #2 değil?' — fark tablosu + sürücü analizi + anlatı.

    Tablo ham metrik listesi degil, YONETICIYE OKUNUR bir fark analizi uretir:
    her satirda Fark sutunu vardir ve farkin #1'in lehine mi aleyhine mi
    oldugu isaretlenir. Anlati, farkin hangi maliyet kaleminden dogdugunu
    gercek hesaplanmis degerlerden isimlendirir.
    """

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

    chosen_km = plan_distance_km(chosen, ctx, customer)
    alt_km = plan_distance_km(alternative, ctx, customer)
    chosen_label = "+".join(chosen.warehouses_used)
    alt_label = "+".join(alternative.warehouses_used)
    chosen_dur = plan_duration_max(chosen, ctx)
    alt_dur = plan_duration_max(alternative, ctx)

    # (etiket, #1 degeri, #2 degeri, kalemin ne oldugu)
    components = [
        ("Rota maliyeti (kargo hariç)", chosen.route_cost, alternative.route_cost,
         "gönderi çıkış + paketleme + mesafe + sürücü/süre + toplama + yol geçiş"),
        ("Kargo maliyeti", chosen.kargo_cost, alternative.kargo_cost,
         "desi bazlı kargo tarifesi (sentetik fiyat matrisi)"),
        ("Parçalama cezası", chosen.split_cost, alternative.split_cost,
         "her EK gönderi için bir kez alınan sabit ceza"),
        ("Stok riski", chosen.inventory_risk, alternative.inventory_risk,
         "sipariş sonrası emniyet stoğunun altına düşmenin cezası"),
        ("SLA cezası", chosen.sla_cost, alternative.sla_cost,
         "teslim süresi taahhüdünün aşılması"),
        ("Stok taşıma", chosen.holding_cost, alternative.holding_cost,
         "stoğun depoda bağladığı sermaye maliyeti"),
    ]

    def mark(diff: float) -> str:
        """Farki #1'in lehine/aleyhine olarak isaretle (dusuk = iyi)."""
        if abs(diff) < 0.05:
            return "eşit"
        return f"{diff:+.1f} " + ("(#1 lehine)" if diff < 0 else "(#1 aleyhine)")

    rows: list[dict] = [
        {"Metrik": "Depo(lar)", "#1 (seçilen)": chosen_label, "#2 (alternatif)": alt_label, "Fark": "—"},
        {"Metrik": "Sepet karşılama oranı",
         "#1 (seçilen)": f"%{chosen.coverage * 100:.0f}",
         "#2 (alternatif)": f"%{alternative.coverage * 100:.0f}",
         "Fark": "eşit" if abs(chosen.coverage - alternative.coverage) < 1e-9
                 else f"%{(chosen.coverage - alternative.coverage) * 100:+.0f} "
                      + ("(#1 lehine)" if chosen.coverage > alternative.coverage else "(#1 aleyhine)")},
        {"Metrik": "Gönderi (paket) sayısı", "#1 (seçilen)": chosen.shipments,
         "#2 (alternatif)": alternative.shipments,
         "Fark": mark(float(chosen.shipments - alternative.shipments))},
        {"Metrik": "Toplam mesafe (km)", "#1 (seçilen)": chosen_km, "#2 (alternatif)": alt_km,
         "Fark": mark(chosen_km - alt_km)},
        {"Metrik": "Süre (en geç gönderi, dk)",
         "#1 (seçilen)": chosen_dur if chosen_dur is not None else "—",
         "#2 (alternatif)": alt_dur if alt_dur is not None else "—",
         "Fark": mark((chosen_dur or 0.0) - (alt_dur or 0.0)) if (chosen_dur or alt_dur) else "—"},
    ]
    for label, cv, av, _meaning in components:
        rows.append({
            "Metrik": label,
            "#1 (seçilen)": round(cv, 1),
            "#2 (alternatif)": round(av, 1),
            "Fark": mark(cv - av),
        })
    rows.append({
        "Metrik": "TOPLAM MALİYET (sıralama ölçütü)",
        "#1 (seçilen)": round(chosen.total_cost, 1),
        "#2 (alternatif)": round(alternative.total_cost, 1),
        "Fark": mark(chosen.total_cost - alternative.total_cost),
    })

    chosen_wid = chosen.warehouses_used[0] if len(chosen.warehouses_used) == 1 else None
    alt_wid = alternative.warehouses_used[0] if len(alternative.warehouses_used) == 1 else None
    if chosen_wid and alt_wid:
        for sku in order.items:
            rows.append({
                "Metrik": f"Sipariş sonrası stok: {sku.sku}",
                "#1 (seçilen)": stock_after(chosen_wid).get(sku.sku, "—"),
                "#2 (alternatif)": stock_after(alt_wid).get(sku.sku, "—"),
                "Fark": "—",
            })
        rows.append({
            "Metrik": "Stok riski değeri (depo bazlı)",
            "#1 (seçilen)": round(risk(chosen_wid), 1),
            "#2 (alternatif)": round(risk(alt_wid), 1),
            "Fark": mark(risk(chosen_wid) - risk(alt_wid)),
        })

    diff = alternative.total_cost - chosen.total_cost   # >0 ise #1 daha ucuz

    # --- farki suren kalemler: buyukten kucuge ------------------------------
    drivers: list[dict] = []
    for label, cv, av, meaning in components:
        delta = av - cv                      # >0 => bu kalem #1'in lehine
        if abs(delta) < 0.05:
            continue
        drivers.append({
            "kalem": label,
            "aciklama": meaning,
            "fark": round(delta, 1),
            "lehine": delta > 0,
            "secilen": round(cv, 1),
            "alternatif": round(av, 1),
        })
    drivers.sort(key=lambda d: -abs(d["fark"]))

    # --- anlati -------------------------------------------------------------
    # NOT: onceki surum "alternatif daha yakin olsa bile" cumlesini mesafeyi
    # KONTROL ETMEDEN yaziyordu; alternatif daha uzak oldugunda metin yanlisti.
    sentences: list[str] = []
    if alt_km < chosen_km - 0.05:
        sentences.append(
            f"<b>#2 ({alt_label}) müşteriye daha yakın:</b> {_fmt(alt_km)} km — "
            f"#1 ({chosen_label}) {_fmt(chosen_km)} km, yani {_fmt(chosen_km - alt_km)} km daha uzak. "
            "Buna rağmen #1 seçildi, çünkü mesafe toplam maliyetin sadece bir bileşeni."
        )
    elif chosen_km < alt_km - 0.05:
        sentences.append(
            f"<b>#1 ({chosen_label}) hem daha yakın hem daha ucuz:</b> "
            f"{_fmt(chosen_km)} km vs {_fmt(alt_km)} km."
        )
    else:
        sentences.append(
            f"İki çözüm de müşteriye pratikte aynı uzaklıkta (~{_fmt(chosen_km)} km); "
            "kararı mesafe değil, diğer maliyet kalemleri belirledi."
        )

    if chosen.shipments != alternative.shipments:
        more = alternative if alternative.shipments > chosen.shipments else chosen
        less = chosen if more is alternative else alternative
        which = "#2" if more is alternative else "#1"
        other = "#1" if more is alternative else "#2"
        sentences.append(
            f"{which} sepeti tek depodan karşılayamadığı için siparişi <b>{more.shipments} ayrı "
            f"gönderiye</b> bölüyor; {other} ise {less.shipments} gönderi ile çözüyor. "
            "Her ek gönderi kendi çıkış + paketleme maliyetini getirir ve üstüne bir kez "
            "parçalama cezası eklenir."
        )

    lehine = [d for d in drivers if d["lehine"]]
    aleyhine = [d for d in drivers if not d["lehine"]]
    if lehine:
        parts = "; ".join(
            f"<b>{d['kalem']}</b> {_fmt(d['secilen'])} vs {_fmt(d['alternatif'])} birim "
            f"→ {_fmt(abs(d['fark']))} birim kazanç"
            for d in lehine[:3]
        )
        sentences.append(f"#1'i öne geçiren kalemler: {parts}.")
    if aleyhine:
        parts = "; ".join(
            f"<b>{d['kalem']}</b> {_fmt(d['secilen'])} vs {_fmt(d['alternatif'])} birim "
            f"→ {_fmt(abs(d['fark']))} birim dezavantaj"
            for d in aleyhine[:3]
        )
        sentences.append(f"#1'in geride kaldığı kalemler: {parts}.")

    if diff > 0.05:
        pct = diff / alternative.total_cost * 100 if alternative.total_cost else 0.0
        sentences.append(
            f"<b>Net sonuç:</b> #1 toplam {_fmt(chosen.total_cost)} birim, #2 toplam "
            f"{_fmt(alternative.total_cost)} birim. #1, <b>{_fmt(diff)} birim (%{pct:.1f}) "
            "daha ucuz</b> olduğu için 1. sıraya yerleşti."
        )
    elif diff < -0.05:
        sentences.append(
            f"<b>Dikkat:</b> #1'in toplam maliyeti ({_fmt(chosen.total_cost)}) alternatiften "
            f"({_fmt(alternative.total_cost)}) yüksek görünüyor. Sıralama toplam maliyete göre "
            "yapıldığı için bu durum beklenmez — konfigürasyon kontrol edilmelidir."
        )
    else:
        sentences.append(
            f"<b>Net sonuç:</b> İki plan pratikte eşit maliyetli ({_fmt(chosen.total_cost)} vs "
            f"{_fmt(alternative.total_cost)} birim). Eşitlikte daha az gönderi üreten ve stok "
            "riskini düşük tutan plan tercih edilir."
        )

    return {
        "rows": rows,
        "narrative": " ".join(sentences),
        "difference": round(diff, 1),
        "drivers": drivers,
        "chosen_label": chosen_label,
        "alt_label": alt_label,
        "chosen_km": chosen_km,
        "alt_km": alt_km,
    }
