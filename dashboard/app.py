"""Özdilek Lojistik Simülasyonu v2 - Karar Destek Arayüzü.

6 sekme: Yönetici Özeti / Sipariş Kaynaklandırma / Stok Haritası / Analizler /
Ne Olurdu Testi / SSS-Metodoloji.

Tüm veriler SENTETİK varsayımlardır; gerçek Özdilek verisi değildir.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import streamlit as st

# NOT: matplotlib bagimliligi kaldirildi - tek kullanicisi olan "Karar Su
# Selalesi (waterfall)" grafigi, okunmadigi icin kalem bazinda fark tablosuna
# donusturuldu (4. Analizler sekmesi).

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from streamlit_folium import st_folium

from src.analytics.executive import compute_executive_summary
from src.config.config import load_config
from src.data_generation.pipeline import generate_dataset
from src.distance.haversine import HaversineDistanceProvider, haversine_km
from src.explainability.decision_explainer import explain
from src.explainability.plan_explainer import compare_plans, explain_plan
from src.routing.google_routes import GoogleRoutesProvider
from src.routing.openrouteservice_route import OpenRouteServiceRouteProvider
from src.routing.polyline_utils import decode_polyline
from src.routing.route_profiles import RouteProfile
from src.routing.service import HybridDistanceAdapter, RoutingService
from src.simulation.comparison import run_comparison
from src.simulation.cost import CostModel
from src.sourcing.base import SourcingContext
from src.sourcing.candidate_selector import select_candidates
from src.sourcing.critical_stock import CriticalStockPolicy
from src.sourcing.greedy_sourcing import GreedyStrategy
from src.sourcing.nearest_warehouse import NearestAvailableStrategy
from src.sourcing.optimization_sourcing import OptimizationStrategy
from src.sourcing.plan_generator import generate_partial_report, generate_plans
from src.visualization.maps import add_legend, inventory_sku_map, order_shipment_map

OZDILEK_RED = "#C8102E"
NAVY = "#1B2A41"
BG = "#F6F7F9"
COLORS = {"NearestAvailable": "#C0392B", "Greedy": "#E67E22", "Optimizer": "#1E8449"}
STRATEGY_TR = {"NearestAvailable": "En Yakın Depo", "Greedy": "Açgözlü", "Optimizer": "Optimizasyon"}

st.set_page_config(page_title="Özdilek Lojistik Simülasyonu v2", layout="wide")

st.markdown(
    f"""
    <style>
    .stApp {{ background: {BG}; }}
    .app-header {{
        background: linear-gradient(90deg, {NAVY} 0%, {OZDILEK_RED} 100%);
        color: white; padding: 20px 28px; border-radius: 14px; margin-bottom: 12px;
    }}
    .app-header h1 {{ color: white; font-size: 25px; margin: 0; font-family: 'Segoe UI', Arial; }}
    .app-header p {{ color: rgba(255,255,255,0.9); margin: 4px 0 0 0; font-size: 13px; }}
    .chip {{ display:inline-block; background: rgba(255,255,255,0.16); color:white;
        border-radius:999px; padding:3px 12px; margin:6px 6px 0 0; font-size:12px; }}
    .card {{ background:white; border:1px solid #e3e6ea; border-radius:12px;
        padding:14px 18px; margin:6px 0 12px 0; box-shadow:0 1px 3px rgba(0,0,0,0.06);
        font-family:'Segoe UI', Arial; }}
    .card h4 {{ margin:0 0 6px 0; color:{NAVY}; font-size:15px; }}
    .card p {{ margin:2px 0; color:#333; font-size:13px; }}
    .strategy-card {{ border-left:6px solid; border-radius:10px; }}
    .kpi-num {{ font-size:30px; font-weight:700; color:{NAVY}; }}
    .kpi-label {{ font-size:12px; color:#5b6472; }}
    .explain {{ background:#FFF8E1; border-left:4px solid #F1C40F; border-radius:8px;
        padding:10px 14px; margin:8px 0; font-size:13px; color:#4a3f10; }}
    .notice {{ background:#FDECEC; border:1px solid #F5B7B1; border-radius:8px;
        padding:8px 14px; font-size:12px; color:#7B241C; margin-bottom:10px; }}
    .legend-row {{ display:flex; align-items:center; gap:8px; margin:3px 0; font-size:12px; }}
    .swatch {{ width:14px; height:14px; border-radius:3px; display:inline-block; border:1px solid #999; }}
    .good {{ color:#1E8449; font-weight:600; }}
    .bad {{ color:#C0392B; font-weight:600; }}
    </style>
    """,
    unsafe_allow_html=True,
)

st.markdown(
    f"""<div class="app-header">
    <h1>Özdilek Lojistik Simülasyonu v2</h1>
    <p>Depo seçimi + stok zekâsı + maliyet analizi + karar açıklanabilirliği</p>
    <span class="chip">SENTETİK VERİ</span><span class="chip">GERÇEK VERİ DEĞİLDİR</span>
    </div>""",
    unsafe_allow_html=True,
)
st.markdown(
    '<div class="notice">Uyarı: Tüm rakamlar simülasyon varsayımıdır; Özdilek\'in gerçek '
    "satış/stok/maliyet verisi değildir. Maliyetler \"simülasyon birimi\" cinsindendir.</div>",
    unsafe_allow_html=True,
)


# ---------------------------------------------------------------------------
# Veri katmanı
# ---------------------------------------------------------------------------
@st.cache_resource
def get_config():
    return load_config()


@st.cache_resource
def get_dataset():
    return generate_dataset(get_config())


@st.cache_resource
def get_distance_chain():
    config = get_config()
    if config.get("sourcing.mode", "SIMULATION_FAST") == "REAL_ROUTE" and GoogleRoutesProvider.configured():
        service = RoutingService.build(config, google_provider=GoogleRoutesProvider())
        adapter = HybridDistanceAdapter(service, candidate_count=int(config.get("routing.candidate_warehouse_count", 5)))
        dataset = get_dataset()
        return adapter, lambda o, c: adapter.build_order_info(o, c, dataset.warehouses)
    return HaversineDistanceProvider(), None


@st.cache_data
def get_strategies():
    config = get_config()
    return [
        NearestAvailableStrategy(),
        GreedyStrategy(),
        OptimizationStrategy(mode=config.get("optimization.mode", "weighted")),
    ]


@st.cache_data(show_spinner="Simülasyon hazırlanıyor (ilk açılışta 2-3 dk sürebilir)...")
def baseline_results():
    config = get_config()
    dataset = get_dataset()
    dp, builder = get_distance_chain()
    comparison = run_comparison(
        config, dataset.warehouses, dataset.customers, dataset.orders,
        dataset.inventory_state(), get_strategies(), dp, routing_builder=builder,
        products=dataset.products,
    )
    return comparison


def make_ctx():
    config = get_config()
    dataset = get_dataset()
    dp, _ = get_distance_chain()
    return SourcingContext(
        warehouses=dataset.warehouses,
        inventory=dataset.inventory_state(),
        distance_provider=dp,
        cost_model=CostModel(config),
        config=config,
        products=dataset.product_by_sku(),
    )


@st.cache_data(show_spinner=False)
def order_explanation(order_id: str) -> dict:
    dataset = get_dataset()
    order = next(o for o in dataset.orders if o.order_id == order_id)
    customer = dataset.customer_by_id()[order.customer_id]
    ctx = make_ctx()
    ctx.customer = customer
    results = {s.name: s.source(order, customer, ctx) for s in get_strategies()}
    explanation = explain(ctx, order, customer, results)
    return {
        "results": results,
        "explanation": explanation,
        "order": order,
        "customer": customer,
    }


def plan_carriers(plan, ctx) -> list[dict]:
    """Kargo firmasi bilgisi per plan - depoya atanan TUM satirlarin toplam desisi baz alinir (sepet bazli)."""
    from src.shipping.carrier_service import CarrierService

    svc = CarrierService(ctx.config)
    rows = []
    for wid, items in plan.allocations.items():
        kalemler = [(ctx.products[i.sku], i.quantity) for i in items if ctx.products.get(i.sku) is not None]
        if not kalemler:
            continue
        carrier = svc.assign_for_shipment(kalemler)
        rows.append(
            {
                "warehouse_id": wid,
                "atana_kargo": carrier.atana_kargo if carrier else "Kargo tanımlı değil (kategori eşlenmedi)",
                "kargo_maliyeti": carrier.toplam_maliyet if carrier else 0.0,
                "desi": carrier.hesaplanan_desi if carrier else 0,
                "teslimat": carrier.teslimat_taahhudu if carrier else "-",
                "kaynak": carrier.kaynak if carrier else "",
            }
        )
    return rows


def carrier_distribution(results) -> dict:
    """Kargo firmasi dagilimi - firma basina gonderi adedi, maliyet ve desi.

    Sayim birimi GONDERI (kutu), siparis degildir: bolunmus bir siparis birden
    fazla gonderi urettigi icin farkli firmalara dagilabilir. Paylarin paydasi
    bu yuzden "kargo atanmis toplam gonderi sayisi"dir.
    """
    from collections import defaultdict

    per: dict[str, dict] = defaultdict(lambda: {"gonderi": 0, "maliyet": 0.0, "desi": 0})
    assigned = 0
    total_cost = 0.0
    unassigned = 0
    for r in results:
        for a in r.assignments:
            if a.atana_kargo:
                per[a.atana_kargo]["gonderi"] += 1
                per[a.atana_kargo]["maliyet"] += a.kargo_maliyeti
                per[a.atana_kargo]["desi"] += a.hesaplanan_desi
                assigned += 1
                total_cost += a.kargo_maliyeti
            else:
                unassigned += 1
    return {
        "counts": {k: v["gonderi"] for k, v in per.items()},
        "per_carrier": dict(per),
        "assigned": assigned,
        "unassigned": unassigned,
        "total_cost": total_cost,
    }


def tr(value: float, decimals: int = 1) -> str:
    """Turkce sayi bicimi: binlik '.', ondalik ','.

    Ayni kart icinde bir yerde '570.7' bir yerde '570,7' gorunmesi
    (aciklama katmani Turkce, kart basligi ingilizce bicimdeydi)
    yoneticide 'hangisi dogru' sorusu yaratiyordu - tek kaynak burasi.
    """
    return f"{value:,.{decimals}f}".replace(",", "\x00").replace(".", ",").replace("\x00", ".")


def cost_decomposition(results, cost_model: CostModel) -> dict[str, float]:
    """Bir stratejinin TOPLAM maliyetini kalem kalem ayristirir.

    Bilesenler CostModel formullerinin AYNISI ile yeniden hesaplanir
    (src/simulation/cost.py). Boylece "Neden tasarruf edildi?" metni
    dogrulanabilir olur: kalemlerin toplami stratejinin toplam maliyetine
    esittir - sunumda "bu rakam nereden geliyor" sorusu cevapsiz kalmaz.
    """
    out = {
        "Gönderi çıkış (dispatch)": 0.0,
        "Paketleme": 0.0,
        "Mesafe": 0.0,
        "Sürücü / süre": 0.0,
        "Toplama (picking)": 0.0,
        "Yol geçiş (toll)": 0.0,
        "Bölme yükü (parçalama cezası)": 0.0,
        "Stok kıtlığı riski": 0.0,
        "SLA cezası": 0.0,
        "Stok taşıma": 0.0,
        "Kargo (desi tarifesi)": 0.0,
        "Karşılanamayan ceza": 0.0,
    }
    for r in results:
        for a in r.assignments:
            out["Gönderi çıkış (dispatch)"] += cost_model.dispatch_cost
            out["Paketleme"] += cost_model.packaging_cost
            out["Mesafe"] += a.distance_km * cost_model.cost_per_km
            out["Sürücü / süre"] += (a.duration_minutes or 0.0) * (
                cost_model.cost_per_minute + cost_model.driver_cost_per_minute
            )
            out["Toplama (picking)"] += len(a.items) * (
                cost_model.handling_cost_per_line + cost_model.picking_cost_per_line
            )
            out["Yol geçiş (toll)"] += (
                a.toll_cost if a.toll_cost is not None else cost_model.toll_default
            )
            out["Stok kıtlığı riski"] += a.scarcity_cost
            out["SLA cezası"] += a.sla_cost
            out["Stok taşıma"] += a.holding_cost
            out["Kargo (desi tarifesi)"] += a.kargo_maliyeti
        out["Bölme yükü (parçalama cezası)"] += cost_model.split_cost(r.warehouse_count)
        out["Karşılanamayan ceza"] += cost_model.unfulfilled_penalty(r.unfulfilled_items)
    return out


def savings_decomposition(comparison, cost_model: CostModel) -> pd.DataFrame:
    """En Yakin Depo -> Optimizasyon tasarrufunun kalem bazinda kaynagi.

    TUM degerler SIMULASYON BIRIMI cinsindendir (adet/siparis sayisi DEGIL) ve
    tum siparislerin TOPLAMIDIR. Sutun basliklarinda birim acikca yazilir -
    aksi halde tablodaki 109.724 gibi bir sayi "siparis sayisi mi, para mi?"
    diye okunamaz kaliyordu.
    """
    near = cost_decomposition(comparison.order_results["NearestAvailable"], cost_model)
    opt = cost_decomposition(comparison.order_results["Optimizer"], cost_model)
    n_orders = max(1, len(comparison.order_results["Optimizer"]))
    toplam_fark = sum(near.values()) - sum(opt.values())

    col_near = "En Yakın Depo — toplam (simülasyon birimi)"
    col_opt = "Optimizasyon — toplam (simülasyon birimi)"
    col_diff = "Fark = tasarruf (simülasyon birimi)"
    col_per = "Sipariş başına fark (simülasyon birimi)"
    col_share = "Toplam tasarrufun yüzde kaçı"

    rows = []
    for key in near:
        n, o = near[key], opt[key]
        d = n - o
        rows.append({
            "Maliyet kalemi": key,
            col_near: round(n, 0),
            col_opt: round(o, 0),
            col_diff: round(d, 0),
            col_per: round(d / n_orders, 2),
            col_share: round(d / toplam_fark * 100, 1) if toplam_fark else 0.0,
            "Yön": "tasarruf" if d > 0.5 else ("ek maliyet" if d < -0.5 else "değişmedi"),
        })
    rows.sort(key=lambda r: -r[col_diff])
    rows.append({
        "Maliyet kalemi": "TOPLAM",
        col_near: round(sum(near.values()), 0),
        col_opt: round(sum(opt.values()), 0),
        col_diff: round(toplam_fark, 0),
        col_per: round(toplam_fark / n_orders, 2),
        col_share: 100.0,
        "Yön": "net tasarruf",
    })
    return pd.DataFrame(rows)


@st.cache_data(show_spinner=False)
def order_plan_analysis(order_id: str) -> dict:
    """v3 plan pipeline: availability -> candidates -> plans -> explanation."""
    dataset = get_dataset()
    order = next(o for o in dataset.orders if o.order_id == order_id)
    customer = dataset.customer_by_id()[order.customer_id]
    ctx = make_ctx()
    ctx.customer = customer
    candidates = select_candidates(order, customer, ctx)
    plans = generate_plans(order, customer, ctx, candidates=candidates)
    partial = generate_partial_report(order, customer, ctx, candidates=candidates)
    top_explanations = []
    for idx, plan in enumerate(plans[:3]):
        # Karsilastirma referansi: #1 icin #2, digerleri icin #1. Bu etiket
        # aciklama maddelerinde ACIKCA yazilir - onceki surumde "1 -> 2 gonderi"
        # gibi maddeler neye gore soylendigi anlasilmiyordu.
        others = plans[:idx] + plans[idx + 1 :]
        ref_label = "#2" if idx == 0 else "#1"
        top_explanations.append(
            {
                "plan": plan,
                "explanation": explain_plan(
                    plan, order, customer, ctx, alternatives=others, reference_label=ref_label
                ),
                "comparison": (
                    compare_plans(plan, plans[1], order, customer, ctx)
                    if idx == 0 and len(plans) > 1
                    else None
                ),
                "distance_km": sum(ctx.distance_km(w, customer) for w in plan.warehouses_used),
                "duration_max": max([ctx.duration_minutes(w) or 0 for w in plan.warehouses_used] or [0]),
                # #1'e gore fark: kart uzerinde "neden bu sirada" acikca yazilsin
                "gap_to_first": round(plan.total_cost - plans[0].total_cost, 1),
                "gap_components": [
                    (label, round(getattr(plan, attr) - getattr(plans[0], attr), 1))
                    for label, attr in [
                        ("Rota", "route_cost"), ("Kargo", "kargo_cost"),
                        ("Bölme yükü", "split_cost"), ("Stok riski", "inventory_risk"),
                        ("SLA", "sla_cost"), ("Stok taşıma", "holding_cost"),
                    ]
                    if abs(getattr(plan, attr) - getattr(plans[0], attr)) >= 0.05
                ],
            }
        )
    return {
        "plans": plans,
        "partial": partial,
        "top": top_explanations,
        "order": order,
        "customer": customer,
        "candidates": candidates,
        "ctx": ctx,
    }


def route_polylines_for_order(order_id: str, warehouse_ids: list[str]) -> dict[str, list[tuple[float, float]]]:
    """Real road polylines for the selected warehouses (empty dict when no
    road provider is configured - the UI must then show the warning banner
    instead of any fake straight line)."""
    config = get_config()
    dataset = get_dataset()
    order = next(o for o in dataset.orders if o.order_id == order_id)
    customer = dataset.customer_by_id()[order.customer_id]
    if not (OpenRouteServiceRouteProvider.configured() or GoogleRoutesProvider.configured()):
        return {}
    service = RoutingService.build(config)
    out: dict[str, list[tuple[float, float]]] = {}
    for wid in warehouse_ids:
        wh = next(w for w in dataset.warehouses if w.warehouse_id == wid)
        route = service.get_route(customer.location, wh.location, str(config.get("routing.default_profile", "NO_HIGHWAY_NO_TOLL")))
        if route.polyline and route.provider != "HAVERSINE_FALLBACK":
            out[wid] = decode_polyline(route.polyline)
    return out


def fast_alternatives(order_id: str, warehouse_id: str) -> list[dict]:
    """FASTEST profile alternatives for one warehouse (spec 13).

    Only what the provider actually returns; empty list when no key.
    """
    config = get_config()
    dataset = get_dataset()
    order = next(o for o in dataset.orders if o.order_id == order_id)
    customer = dataset.customer_by_id()[order.customer_id]
    wh = next(w for w in dataset.warehouses if w.warehouse_id == warehouse_id)
    service = RoutingService.build(config)
    try:
        if isinstance(service.provider, OpenRouteServiceRouteProvider):
            routes = service.provider.get_alternative_routes(customer.location, wh.location, RouteProfile.FASTEST.value, max_alternatives=3)
        else:
            routes = [service.provider.get_route(customer.location, wh.location, RouteProfile.FASTEST.value)]
    except Exception:  # noqa: BLE001
        return []
    rows = []
    cost_model = CostModel(config)
    for i, route in enumerate(routes):
        rows.append(
            {
                "route_name": "Hızlı" if i == 0 else f"Alternatif {i + 1}",
                "distance_km": round(route.distance_km, 1),
                "duration_minutes": round((route.duration_seconds or 0) / 60),
                "uses_toll": "Evet" if route.uses_toll else ("Bilinmiyor" if route.uses_toll is None else "Hayır"),
                "uses_highway": "Evet" if route.uses_highway else ("Bilinmiyor" if route.uses_highway is None else "Hayır"),
                "estimated_route_cost": round(
                    cost_model.shipment_cost(route.distance_km, 1, (route.duration_seconds or 0) / 60, route.toll_cost), 1
                ),
                "provider": route.provider,
            }
        )
    return rows


def strategy_legend() -> str:
    return (
        '<div class="legend-row"><span class="swatch" style="background:#C0392B"></span>En Yakın Depo (naive, çok parça)</div>'
        '<div class="legend-row"><span class="swatch" style="background:#E67E22"></span>Açgözlü Birleştirme</div>'
        '<div class="legend-row"><span class="swatch" style="background:#1E8449"></span>Matematiksel Optimizasyon</div>'
    )


def run_quick_scenario(overrides: dict, order_count: int) -> pd.DataFrame:
    base = get_config()
    cfg = base.with_overrides({**overrides, "orders": {"order_count": order_count}})
    dataset = generate_dataset(cfg)
    dp, _ = get_distance_chain()
    comparison = run_comparison(
        cfg, dataset.warehouses, dataset.customers, dataset.orders,
        dataset.inventory_state(), get_strategies(), dp, products=dataset.products,
    )
    return pd.DataFrame([m.as_dict() for m in comparison.metrics.values()])


# ---------------------------------------------------------------------------
def main() -> None:
    config = get_config()
    dataset = get_dataset()
    warehouse_by_id = {w.warehouse_id: w for w in dataset.warehouses}
    comparison = baseline_results()

    t1, t2, t3, t4, t5, t6 = st.tabs(
        ["1. Yönetici Özeti", "2. Sipariş Kaynaklandırma", "3. Stok Haritası",
         "4. Analizler", "5. Ne Olurdu Testi", "6. SSS / Metodoloji"]
    )

    # ===================================================================
    with t1:
        st.subheader("Yönetici Özeti — Lojistik Optimizasyon Sonuçları")
        exec_summary = compute_executive_summary(
            comparison.order_results, dataset.orders, dataset.products,
            packaging_cost=float(config.get("cost.packaging_cost_per_shipment", 5.0)),
        )
        c1, c2, c3, c4 = st.columns(4)
        cards = [
            (tr(exec_summary.total_orders, 0), "Analiz edilen sipariş"),
            (tr(exec_summary.savings_total, 0), "Toplam lojistik tasarruf (simülasyon birimi)"),
            (tr(exec_summary.savings_per_order, 2), "Sipariş başına tasarruf"),
            (f"%{tr(exec_summary.split_reduction_pct, 0)}", "Parçalanma azalması"),
        ]
        for col, (num, label) in zip([c1, c2, c3, c4], cards):
            col.markdown(
                f'<div class="card"><div class="kpi-num">{num}</div>'
                f'<div class="kpi-label">{label}</div></div>',
                unsafe_allow_html=True,
            )
        c5, c6, c7, c8 = st.columns(4)
        for col, (num, label) in zip(
            [c5, c6, c7, c8],
            [
                (f"%{tr(exec_summary.distance_reduction_pct, 0)}", "Toplam mesafe azalması"),
                (tr(exec_summary.avoided_splits, 0), "Parçalanması önlenen sipariş"),
                (tr(exec_summary.extra_packages_avoided, 0), "Açılması önlenen ek paket"),
                (tr(exec_summary.orders_changed, 0), "Optimizasyonun kararını değiştirdiği sipariş"),
            ],
        ):
            col.markdown(
                f'<div class="card"><div class="kpi-num">{num}</div>'
                f'<div class="kpi-label">{label}</div></div>',
                unsafe_allow_html=True,
            )

        # ---- "Neden tasarruf edildi?" : yontem + mekanizma + kalem bazinda kanit ----
        st.markdown("### Neden tasarruf edildi?")
        exec_near_m = comparison.metrics["NearestAvailable"]
        exec_opt_m = comparison.metrics["Optimizer"]
        exec_cost_model = CostModel(config)

        st.markdown(
            '<div class="card"><h4>1) Bu rakamlar neyle neyin karşılaştırmasından çıkıyor?</h4>'
            f"<p>Aynı <b>{tr(exec_summary.total_orders, 0)} sipariş</b>, aynı sepetler, aynı başlangıç stoğu ve "
            f"aynı {len(dataset.warehouses)} depo üzerinde <b>iki farklı karar kuralı</b> çalıştırıldı. "
            "Değişen tek şey siparişin hangi depo(lar)dan karşılanacağına <u>nasıl</u> karar verildiği:</p>"
            '<p>• <b>Taban (En Yakın Depo):</b> Her ürün için, o ürünü stokta bulunduran depolardan '
            "müşteriye <b>en yakın</b> olanı seçilir. Ürünler farklı depolarda ise sipariş kendiliğinden "
            "birden çok gönderiye bölünür. Bu, sahada yaygın olan sezgisel kuraldır.</p>"
            '<p>• <b>Optimizasyon:</b> Sipariş bir bütün olarak ele alınır. Depo kombinasyonları için '
            "toplam maliyet (rota + kargo + bölme yükü + stok riski + teslim süresi + stok taşıma) "
            "hesaplanır ve <b>en düşük toplam maliyetli kombinasyon</b> seçilir. Bu yüzden optimizasyon "
            "bazen daha uzaktaki bir depoyu seçer — çünkü o depo sepetin tamamını tek gönderide "
            "kapatabiliyordur.</p>"
            "<p><b>Formüldeki kalemler ne demek:</b><br>"
            "• <b>Rota</b> — deponun kendi masrafı: gönderi çıkış (irsaliye/elleçleme), paketleme, "
            "raftan toplama, araç kilometresi, sürücü süresi, yol geçiş.<br>"
            "• <b>Kargo</b> — <u>kargo firmasına ödenen taşıma ücreti</u>. Ürünün en/boy/yükseklik "
            "ve ağırlığından <b>desi</b> hesaplanır; kategoriye uygun firmalar (Yurtiçi, MNG, "
            "Horoz vb.) arasından en ucuzu seçilir ve o firmanın desi tarifesi uygulanır. "
            "Tarife tablosu <code>kargo_tarifeleri.json</code> dosyasındadır ve <b>sentetik bir "
            "varsayımdır</b> — gerçek firma fiyatı değildir. Bu kalem toplam maliyetin en büyük "
            "parçasıdır; firma dağılımı bu sayfanın altında ayrıca verilmiştir.<br>"
            "• <b>Bölme yükü</b> — siparişin birden fazla kutuya bölünmesinin, faturada "
            "görünmeyen yükü.<br>"
            "• <b>Stok riski</b> — emniyet stoğunun altına düşmenin cezası. "
            "• <b>Teslim süresi</b> — söz verilen sürenin aşılmasının cezası. "
            "• <b>Stok taşıma</b> — çekilen stoğun bağladığı sermaye.</p>"
            "<p><b>Tasarruf = Taban toplam maliyeti − Optimizasyon toplam maliyeti.</b> "
            f"({tr(exec_near_m.total_estimated_cost, 0)} − {tr(exec_opt_m.total_estimated_cost, 0)} = "
            f"<b>{tr(exec_summary.savings_total, 0)} simülasyon birimi</b>)</p></div>",
            unsafe_allow_html=True,
        )

        st.markdown(
            '<div class="card"><h4>2) Tasarruf hangi davranış değişikliğinden doğuyor?</h4>'
            f"<p><b>a) Gönderi birleştirme.</b> Taban kuralında {tr(exec_near_m.split_orders, 0)} sipariş "
            f"(%{tr(exec_near_m.split_rate * 100)}) birden çok depoya bölünüyordu; optimizasyonda bu sayı "
            f"{tr(exec_opt_m.split_orders, 0)} (%{tr(exec_opt_m.split_rate * 100)}). Yani "
            f"<b>{tr(exec_summary.avoided_splits, 0)} sipariş</b> artık daha az parçaya bölünüyor ve "
            f"toplamda <b>{tr(exec_summary.extra_packages_avoided, 0)} ek paket/gönderi</b> hiç açılmıyor. "
            "Açılmayan her kutu şu masraflardan kurtulmak demektir: o kutunun çıkış ve paketleme "
            "masrafı, depoda ayrıca toplanması, ayrı kargoya verilmesi ve müşterinin ikinci bir "
            "paketi ayrıca beklemesi.</p>"
            f"<p><b>b) Daha kısa toplam yol.</b> Sipariş başına ortalama mesafe "
            f"{tr(exec_near_m.average_distance_km)} km → {tr(exec_opt_m.average_distance_km)} km "
            f"(%{tr(exec_summary.distance_reduction_pct)} azalma). Dikkat: bu, her siparişte daha yakın "
            "depo seçildiği anlamına gelmez — birleştirilen siparişte <b>ikinci deponun yolu tamamen "
            "ortadan kalktığı</b> için toplam yol kısalır.</p>"
            f"<p><b>c) Karar değişen sipariş sayısı.</b> Optimizasyon "
            f"{tr(exec_summary.orders_changed, 0)} siparişte tabandan farklı bir depo/kombinasyon seçti. "
            f"Geri kalan siparişlerde iki kural aynı sonucu verdi — tasarrufun tamamı bu "
            f"{tr(exec_summary.orders_changed, 0)} siparişten geliyor.</p></div>",
            unsafe_allow_html=True,
        )

        st.markdown("**3) Tasarruf hangi maliyet kaleminden geldi? (denetlenebilir döküm)**")
        st.markdown(
            '<div class="card"><p><b>Önce birim: Bu tablodaki sayılar NEDİR?</b></p>'
            "<p>Tablodaki hiçbir sayı <u>sipariş adedi değildir</u>. Hepsi <b>paraya karşılık "
            "gelen değerlerdir</b> ve <b>simülasyon birimi</b> cinsindendir — projede gerçek "
            "Özdilek tarifesi kullanılmadığı için TL yerine, kendi içinde tutarlı yapay bir "
            "para birimi kullanılır. Ölçek referansı: bu koşuda ortalama bir sipariş "
            f"<b>{tr(exec_opt_m.average_cost_per_order, 0)} birime</b> mal oluyor.</p>"
            f"<p>Sayılar <b>{tr(exec_summary.total_orders, 0)} siparişin tamamının toplamıdır</b>, "
            "sipariş başına değildir. Örneğin Mesafe satırındaki değer, tüm siparişlerin tüm "
            "gönderilerinin kat ettiği kilometrelerin parasal karşılığının toplamıdır. Sipariş "
            "başına karşılığını görmek için <b>Sipariş başına fark</b> sütununa bakın.</p>"
            "<p><b>Sütunlar:</b><br>"
            f"• <b>En Yakın Depo — toplam</b>: taban kural uygulandığında o kalem "
            f"{tr(exec_summary.total_orders, 0)} sipariş boyunca toplam kaç birim tuttu.<br>"
            "• <b>Optimizasyon — toplam</b>: aynı kalem, optimizasyon uygulandığında.<br>"
            "• <b>Fark = tasarruf</b>: ilk sütun eksi ikinci sütun. <b>Artı</b> = o kalemde para "
            "kazanıldı; <b>eksi</b> = o kalemde bilerek daha fazla harcandı.<br>"
            "• <b>Sipariş başına fark</b>: aynı farkın tek bir siparişe düşen payı "
            f"(fark ÷ {tr(exec_summary.total_orders, 0)}).<br>"
            "• <b>Toplam tasarrufun yüzde kaçı</b>: o kalemin net tasarruf içindeki ağırlığı — "
            "hangi kalemin işi yaptığını gösterir.</p></div>",
            unsafe_allow_html=True,
        )
        dec_df = savings_decomposition(comparison, exec_cost_model)
        st.dataframe(dec_df, use_container_width=True, hide_index=True)

        # Kargo firmasi dagilimi (Optimizer kararlari uzerinden)
        opt_results = comparison.order_results.get("Optimizer", [])
        cdist = carrier_distribution(opt_results)
        if cdist["assigned"] > 0:
            st.markdown("### Kargo firması dağılımı")
            n_ship = cdist["assigned"]
            n_cost = cdist["total_cost"]
            st.markdown(
                '<div class="card"><p><b>Bu tablo neyi gösteriyor?</b></p>'
                "<p>Sistem her gönderi için kargo firmasını <u>kendisi seçer</u>: ürünlerin "
                "ölçü ve ağırlığından <b>desi</b> hesaplanır, ürün kategorisine uygun firmalar "
                "arasından <b>en ucuz olanı</b> atanır. Bu tablo, optimizasyonun "
                f"{tr(exec_summary.total_orders, 0)} siparişi karşılarken bu seçimi hangi "
                "firmalara nasıl dağıttığını gösterir.</p>"
                "<p><b>Sayım birimi gönderi (kutu), sipariş değildir.</b> Bölünmüş bir sipariş "
                "birden fazla kutu ürettiği ve her kutunun desisi farklı olduğu için, tek bir "
                "sipariş iki ayrı firmaya dağılabilir. Bu koşuda "
                f"{tr(exec_summary.total_orders, 0)} siparişten toplam "
                f"<b>{tr(n_ship, 0)} gönderi</b> çıktı.</p>"
                "<p><b>Yüzdelerin paydası:</b><br>"
                f"• <b>Gönderi payı (%)</b> = firmanın taşıdığı kutu ÷ <b>{tr(n_ship, 0)}</b> "
                "(kargo atanmış tüm kutular). Sütun toplamı %100'dür.<br>"
                f"• <b>Maliyet payı (%)</b> = firmaya ödenen tutar ÷ <b>{tr(n_cost, 0)} birim</b> "
                "(toplam kargo gideri). Sütun toplamı %100'dür.</p>"
                "<p><b>Neden ikisi birden var?</b> Bir firma çok sayıda <u>küçük</u> kutu "
                "taşıyorsa gönderi payı yüksek, maliyet payı düşük olur; az sayıda <u>büyük "
                "desili</u> kutu taşıyan firmada tam tersi olur. İki payın birbirinden çok "
                "ayrıştığı satır, o firmanın hangi tip yükte kullanıldığını söyler.</p></div>",
                unsafe_allow_html=True,
            )
            rows_c = []
            for firma, d in sorted(cdist["per_carrier"].items(), key=lambda kv: -kv[1]["gonderi"]):
                rows_c.append({
                    "Kargo firması": firma,
                    "Taşıdığı gönderi (kutu)": d["gonderi"],
                    "Gönderi payı (%)": round(d["gonderi"] / n_ship * 100, 1),
                    "Toplam kargo bedeli (simülasyon birimi)": round(d["maliyet"], 0),
                    "Maliyet payı (%)": round(d["maliyet"] / n_cost * 100, 1) if n_cost else 0.0,
                    "Kutu başına ort. bedel": round(d["maliyet"] / d["gonderi"], 1),
                    "Kutu başına ort. desi": round(d["desi"] / d["gonderi"], 1),
                })
            rows_c.append({
                "Kargo firması": "TOPLAM",
                "Taşıdığı gönderi (kutu)": n_ship,
                "Gönderi payı (%)": 100.0,
                "Toplam kargo bedeli (simülasyon birimi)": round(n_cost, 0),
                "Maliyet payı (%)": 100.0,
                "Kutu başına ort. bedel": round(n_cost / n_ship, 1),
                "Kutu başına ort. desi": round(
                    sum(d["desi"] for d in cdist["per_carrier"].values()) / n_ship, 1),
            })
            st.dataframe(pd.DataFrame(rows_c), use_container_width=True, hide_index=True)
            caption = (
                f"Desi = (en × boy × yükseklik) ÷ 3000, ağırlıkla karşılaştırılıp büyüğü alınır — "
                f"kargo sektörünün standart hacim ölçüsü. Fiyat matrisi kargo_tarifeleri.json "
                f"dosyasından gelir ve SENTETİK bir varsayımdır; gerçek firma tarifesi değildir."
            )
            if cdist["unassigned"] > 0:
                caption += (
                    f" Ayrıca {tr(cdist['unassigned'], 0)} gönderiye kargo firması atanamadı "
                    "(ürün kategorisi hiçbir firmanın kuralına uymadı); bunlar standart bir "
                    "yedek tarifeyle ücretlendirildi ve yukarıdaki paylara dahil değildir."
                )
            st.caption(caption)

    # ===================================================================
    with t2:
        st.subheader("Sipariş Kaynaklandırma — Depo Sıralaması, Rota ve Gerekçe")
        st.markdown(
            '<div class="card"><p>Akış: stok uygunluğu (FULL/PARTIAL/NONE) → aday depo seçimi → '
            "fulfillment planları → toplam maliyet sıralaması → gerekçe + karşılaştırma. "
            "En iyi depo hard-code değildir; stok + rota + maliyet sonucu dinamik belirlenir.</p></div>",
            unsafe_allow_html=True,
        )
        order_ids = [o.order_id for o in dataset.orders]
        selected = st.selectbox("Sipariş seçin", order_ids, index=100)
        analysis = order_plan_analysis(selected)
        order, customer = analysis["order"], analysis["customer"]
        plans, partial, top = analysis["plans"], analysis["partial"], analysis["top"]

        basket = " | ".join(f"{i.sku} x{i.quantity}" for i in order.items)
        st.markdown(
            f'<div class="card"><h4>{selected} — {customer.region}</h4>'
            f"<p><b>Sepet:</b> {basket}</p>"
            f"<p><b>Teslimat tipi:</b> {'Ekspres (aynı gün)' if order.service_level == 'EXPRESS' else 'Standart'}</p></div>",
            unsafe_allow_html=True,
        )

        # ---- Uygunluk sınıflandırması (FULL/PARTIAL/NONE + sonrası stok) ----
        st.markdown("### Depo Uygunluk Sınıflandırması (FULL / PARTIAL / NONE)")
        p_rows = []
        for r in partial:
            stock_after = " | ".join(f"{sku}: {n}" for sku, n in r["stock_after"].items())
            missing = ", ".join(r["missing_skus"]) or "-"
            shortage = "; ".join(f"{sku} -{n}" for sku, n in r["shortages"].items()) or "-"
            p_rows.append({
                "Depo": r["warehouse_id"],
                "Sınıf": r["classification"],
                "Karşılama": f"%{r['coverage_rate'] * 100:.0f}",
                "Eksik SKU'lar": missing,
                "Sipariş sonrası stok": stock_after,
                "Safety stock açığı": shortage,
            })
        p_df = pd.DataFrame(p_rows)
        if not p_df.empty:
            st.dataframe(p_df, use_container_width=True, hide_index=True)
            st.markdown(
                '<div class="card"><p><b>Okuma:</b> <b>FULL</b> = sepetin tamamı adet bazında karşılanıyor; '
                "<b>PARTIAL</b> = en az bir ürün karşılanıyor ama tamamı değil (tek başına geçerli plan değil); "
                "<b>NONE</b> = bu sepet için anlamlı stok yok. Safety stock açığı = sipariş sonrası "
                "korunması gereken minimumun altına düşen adet.</p></div>",
                unsafe_allow_html=True,
            )
        else:
            st.warning("Hiçbir depo bu sepet için stok içermiyor (NONE).")

        # ---- Fulfillment planları sıralaması --------------------------------
        st.markdown("### Fulfillment Planları — Toplam Maliyete Göre Sıralama")
        _c = config.section("cost")
        st.markdown(
            '<div class="card"><h4>Sıralama tam olarak neye göre yapılıyor?</h4>'
            "<p>Sistem önce bu sepet için <b>geçerli tüm çözümleri</b> üretir (tek depodan karşılayabilen "
            "her depo + sınırlı sayıda 2'li/3'lü depo kombinasyonu), sonra hepsini <b>tek bir sayıya</b> "
            "indirger ve <b>küçükten büyüğe</b> sıralar. O sayı şudur:</p>"
            '<p style="background:#f4f6f8;padding:8px 10px;border-radius:6px;font-family:Consolas,monospace;">'
            "TOPLAM MALİYET = Rota + Kargo + Bölme yükü + Stok riski + Teslim süresi + Stok taşıma</p>"
            "<p><b>Sıra numarası (#1, #2, #3) başka hiçbir şeye bakmaz.</b> Depo büyüklüğü, HUB/SATELLITE "
            "rolü, mesafe veya sabit bir öncelik listesi sıralamaya girmez — bunlar yalnızca yukarıdaki "
            "kalemleri etkiledikleri ölçüde sonuca yansır. En düşük toplam maliyetli plan #1 olur.</p>"
            "<p><b>Kalemler ne demek:</b><br>"
            f"• <b>Rota</b> = gönderi çıkış ({tr(float(_c.get('dispatch_cost', 0)))}) + paketleme "
            f"({tr(float(_c.get('packaging_cost_per_shipment', 0)))}) + mesafe × "
            f"{tr(float(_c.get('cost_per_km', 0)), 2)} + "
            f"sürücü/süre + satır başına toplama + yol geçiş &nbsp;<i>(her gönderi için ayrı ayrı)</i><br>"
            "• <b>Kargo</b> = ürün ölçülerinden hesaplanan desi üzerinden kargo tarifesi<br>"
            f"• <b>Bölme yükü</b> = siparişin ikiye/üçe bölünmesinin bedeli: her <u>fazladan</u> "
            f"kutu için {tr(float(_c.get('split_penalty', 0)))} birim &nbsp;<i>(tek kutu: 0 · "
            f"iki kutu: {tr(float(_c.get('split_penalty', 0)))} · üç kutu: "
            f"{tr(2 * float(_c.get('split_penalty', 0)))})</i> — aşağıda ayrıca açıklandı<br>"
            "• <b>Stok riski</b> = sipariş sonrası emniyet stoğunun altına düşülüyorsa, düşülen adet × "
            "ceza katsayısı × ürünün ABC ağırlığı<br>"
            "• <b>Teslim süresi (SLA)</b> = söz verilen teslim süresinin aşıldığı her dakika için ceza<br>"
            "• <b>Stok taşıma</b> = çekilen stoğun bağladığı sermaye maliyeti</p>"
            "<p style=\"color:#7B241C\"><b>Kritik nokta:</b> Bu yüzden <u>en yakın depo çoğu zaman #1 "
            "değildir</u>. Yakın bir depo sepetin sadece bir kısmını karşılıyorsa sipariş 2 gönderiye "
            "bölünür; ikinci kutunun çıkış + paketleme + bölme yükü toplamı, daha uzaktaki bir "
            "deponun fazladan kilometresinden pahalıya gelebilir.</p>"
            '<div class="explain"><b>Bölme yükü tam olarak nedir?</b><br>'
            "Bu, kargo firmasına ödenen bir fatura <u>değildir</u>; sipariş bölündüğünde "
            "ortaya çıkan ama hiçbir faturada görünmeyen yükün paraya çevrilmiş halidir: "
            "müşteri iki paketi iki ayrı gün bekler, iki ayrı takip numarası izlenir, "
            "&quot;diğer ürünüm nerede?&quot; çağrıları gelir, paketlerden birinin iade "
            "edilme ihtimali artar.<br>"
            "Bu yük modele konmazsa sistem siparişi bölmeyi <b>bedava</b> sanır ve gereksiz "
            f"yere böler. Bu yüzden fazladan her kutu için sabit "
            f"<b>{tr(float(_c.get('split_penalty', 0)))} birim</b> eklenir. Bu bir "
            "varsayımdır; Ne Olurdu Testi sekmesinden değiştirip sonuca etkisini "
            "ölçebilirsiniz.</div></div>",
            unsafe_allow_html=True,
        )
        if not plans:
            st.warning("Geçerli fulfillment planı üretilemedi (stok yetersiz).")
        else:
            st.caption(
                f"Bu sepet için {len(plans)} geçerli plan üretildi ve toplam maliyete göre sıralandı. "
                f"Aşağıda en iyi {min(3, len(plans))} tanesi gösteriliyor."
            )
        medals = ["🥇", "🥈", "🥉"]
        for idx, item in enumerate(top[:3]):
            plan, expl = item["plan"], item["explanation"]
            medal = medals[idx] if idx < 3 else f"#{idx + 1}"
            source_label = "Tek depo" if plan.source == "SINGLE" else "Kombinasyon (split)"
            bullets = "<br>".join(f"✓ {b}" for b in expl.bullets)
            warnings = "<br>".join(f"⚠ {w}" for w in expl.warnings)
            carriers = plan_carriers(plan, analysis["ctx"])
            carrier_html = "<br>".join(
                f"{c['warehouse_id']}: <b>{c['atana_kargo']}</b> — desi {c['desi']} — "
                f"kargo {tr(c['kargo_maliyeti'])} birim ({c['teslimat']})"
                + (f" [{c['kaynak']}]" if c["kaynak"] else "")
                for c in carriers
            )
            # Sira gerekcesi: bu plan NEDEN bu sirada - #1'e olan fark ve
            # farkin hangi kalemden geldigi acikca yazilir.
            if idx == 0:
                if len(top) > 1:
                    runner = top[1]["plan"]
                    gap = runner.total_cost - plan.total_cost
                    pct = gap / runner.total_cost * 100 if runner.total_cost else 0.0
                    rank_reason = (
                        f"Bu plan <b>#1</b>, çünkü üretilen {len(plans)} planın <b>en düşük toplam "
                        f"maliyetlisi</b>: {tr(plan.total_cost)} birim. Sıradaki en iyi alternatif "
                        f"(#2 — {'+'.join(runner.warehouses_used)}) {tr(runner.total_cost)} birim, "
                        f"yani <b>{tr(gap)} birim (%{tr(pct)}) daha pahalı</b>."
                    )
                else:
                    rank_reason = (
                        f"Bu sepet için tek geçerli plan üretilebildi ({tr(plan.total_cost)} birim); "
                        "karşılaştırılacak alternatif yok."
                    )
            else:
                gap = item["gap_to_first"]
                first_cost = top[0]["plan"].total_cost
                pct = gap / first_cost * 100 if first_cost else 0.0
                if item["gap_components"]:
                    detail = ", ".join(
                        f"{lbl} {'+' if d > 0 else '−'}{tr(abs(d))}" for lbl, d in item["gap_components"]
                    )
                    detail_txt = (
                        f" Bu fark şu kalemlerden geliyor (#1'e göre): <b>{detail}</b> "
                        "(artı = bu planın fazladan harcaması)."
                    )
                else:
                    detail_txt = ""
                rank_reason = (
                    f"Bu plan <b>#{idx + 1}</b>, çünkü toplam maliyeti {tr(plan.total_cost)} birim — "
                    f"#1'den <b>{tr(gap)} birim (%{tr(pct)}) daha pahalı</b>.{detail_txt}"
                )

            st.markdown(
                f'<div class="card strategy-card" style="border-left-color:{COLORS["Optimizer"] if idx == 0 else "#7F8C8D"};">'
                f"<h4>{medal} #{idx + 1} — {plan.warehouses_used[0] if len(plan.warehouses_used) == 1 else '+'.join(plan.warehouses_used)} "
                f"({source_label})</h4>"
                f"<p>Gönderi: {plan.shipments} | Mesafe: {tr(item['distance_km'])} km | "
                f"Süre: {item['duration_max']:.0f} dk | Karşılama: %{plan.coverage * 100:.0f}</p>"
                f"<p><b>Toplam maliyet hesabı:</b> Rota {tr(plan.route_cost)} + Kargo {tr(plan.kargo_cost)} "
                f"+ Bölme yükü {tr(plan.split_cost)} + Stok riski {tr(plan.inventory_risk)} "
                f"+ Teslim süresi {tr(plan.sla_cost)} + Stok taşıma {tr(plan.holding_cost)} "
                f"= <b>{tr(plan.total_cost)} birim</b></p>"
                f"<p>Kargo ataması: {carrier_html}</p>"
                f'<div class="explain"><b>NEDEN #{idx + 1}?</b><br>{rank_reason}'
                + (f"<br><br><b>Gerekçe maddeleri:</b><br>{bullets}" if bullets else "")
                + (f"<br><br><b>Uyarılar:</b><br>{warnings}" if warnings else "")
                + "</div></div>",
                unsafe_allow_html=True,
            )

        # ---- B vs C counterfactual -----------------------------------------
        if len(plans) > 1:
            bc_compare = top[0]["comparison"]
            if bc_compare:
                st.markdown("### Neden #1 seçildi de #2 seçilmedi?")
                st.markdown(
                    '<div class="card"><p>Bu bölüm tek bir soruyu cevaplar: '
                    f"<b>#1 ({bc_compare['chosen_label']})</b> ile "
                    f"<b>#2 ({bc_compare['alt_label']})</b> arasındaki fark nereden geliyor? "
                    "Önce farkı yaratan kalemler, sonra tüm metriklerin satır satır kıyası, "
                    "en sonda da düz Türkçe sonuç cümlesi geliyor.</p></div>",
                    unsafe_allow_html=True,
                )

                # 1) Once SADECE farki yaratan kalemler - yonetici bu tabloya bakar
                drivers = bc_compare.get("drivers", [])
                if drivers:
                    st.markdown("**Adım 1 — Farkı yaratan maliyet kalemleri (büyükten küçüğe)**")
                    drv_rows = [
                        {
                            "Maliyet kalemi": d["kalem"],
                            "Bu kalem ne demek": d["aciklama"],
                            "#1 (seçilen)": d["secilen"],
                            "#2 (alternatif)": d["alternatif"],
                            "Fark": f"{abs(d['fark']):.1f} birim "
                                    + ("#1 lehine ✓" if d["lehine"] else "#1 aleyhine ✗"),
                        }
                        for d in drivers
                    ]
                    st.dataframe(pd.DataFrame(drv_rows), use_container_width=True, hide_index=True)
                    st.caption(
                        "Bu tabloda görünmeyen kalemler iki planda da aynıdır, dolayısıyla kararı "
                        "etkilememiştir. '#1 aleyhine' satırlar, optimizasyonun bilinçli olarak "
                        "kabul ettiği dezavantajlardır — toplamda kazandırdığı için kabul edilir."
                    )
                else:
                    st.info(
                        "İki plan tüm maliyet kalemlerinde eşit; sıralama farkı yalnızca "
                        "eşitlik bozma kuralından (daha az gönderi / daha düşük stok riski) geliyor."
                    )

                # 2) Tam metrik tablosu
                st.markdown("**Adım 2 — Tüm metriklerin satır satır kıyası**")
                comp_df = pd.DataFrame(bc_compare["rows"])
                st.dataframe(comp_df, use_container_width=True, hide_index=True)
                st.caption(
                    "Fark sütunu = #1 değeri − #2 değeri. Bu modelde her kalemde DÜŞÜK olan iyidir, "
                    "bu yüzden negatif fark '#1 lehine', pozitif fark '#1 aleyhine' olarak "
                    "işaretlenir. Sıralamayı belirleyen tek satır en alttaki TOPLAM MALİYET'tir; "
                    "üstündeki satırlar o toplamın nereden geldiğini gösterir."
                )

                # 3) Duz Turkce sonuc
                st.markdown("**Adım 3 — Düz Türkçe sonuç**")
                st.markdown(
                    f'<div class="explain">{bc_compare["narrative"]}</div>',
                    unsafe_allow_html=True,
                )

        # ---- Harita: numaralı top-3 marker + GERÇEK polyline ----------------
        st.markdown("### Harita (gerçek karayolu rotası)")
        best = top[0]["plan"] if top else None
        if best:
            ranks = {wid: i + 1 for i, wid in enumerate(best.warehouses_used)}
            assignments = [
                type("A", (), {
                    "warehouse_id": wid,
                    "items": items,
                    "distance_km": analysis["ctx"].distance_km(wid, customer),
                    "estimated_cost": 0.0,
                })()
                for wid, items in best.allocations.items()
            ]
            polylines = route_polylines_for_order(selected, list(best.warehouses_used))
            m = order_shipment_map(order, customer, assignments, dataset.warehouses, warehouse_by_id,
                                   polylines=polylines, ranks=ranks)
            add_legend(m, [("★ Müşteri", "#27AE60"), ("#1/#2/#3 sıralı depo", "#C0392B"), ("Gerçek rota (polyline)", "#1E8449")])
            st_folium(m, width="100%", height=480)
            if not polylines:
                st.warning(
                    "GERÇEK ROTA VERİSİ MEVCUT DEĞİL — Gösterilen mesafeler yaklaşık Haversine "
                    "tahminidir. Haritada düz çizgi çizilmemektedir. Gerçek karayolu rotası için "
                    "OPENROUTESERVICE_API_KEY veya GOOGLE_MAPS_API_KEY tanımlayın."
                )
        else:
            st.info("Plan olmadığı için harita gösterilemiyor.")

        # ---- Hızlı/ücretli rotalar ------------------------------------------
        st.markdown("### Rota Alternatifleri")
        show_fast = st.checkbox(
            "🚗 Hızlı / Ücretli Rotaları Göster",
            key="show_fast_routes",
            help="FASTEST profili: otoyol ve ücretli yollar serbest. Sağlayıcının döndürdüğü kadar alternatif gösterilir.",
        )
        if show_fast and best:
            fast_wid = best.warehouses_used[0]
            alternatives = fast_alternatives(selected, fast_wid)
            if alternatives:
                st.dataframe(pd.DataFrame(alternatives), use_container_width=True, hide_index=True)
                st.markdown(
                    f'<div class="card"><p>Veri kaynağı: {alternatives[0]["provider"]}. '
                    "Ücretli yol bilgisi sağlayıcı tarafından verilmediyse 'Bilinmiyor' gösterilir; "
                    "sentetik toll üretilmez.</p></div>",
                    unsafe_allow_html=True,
                )
            else:
                st.info(
                    "Hızlı/ücretli alternatifler alınamadı. Gerçek alternatifler için bir routing API "
                    "anahtarı gerekir (OPENROUTESERVICE_API_KEY / GOOGLE_MAPS_API_KEY); anahtar yoksa "
                    "sistem uydurma rota üretmez."
                )
        elif not best:
            st.info("Önce geçerli bir plan seçilmelidir.")

        # ---- Optimizer özeti (mevcut strateji karşılaştırması korunur) -------
        data_o = order_explanation(selected)
        results = data_o["results"]
        opt, near = results["Optimizer"], results["NearestAvailable"]
        savings = near.estimated_cost - opt.estimated_cost
        st.markdown(
            f'<div class="card"><h4>Optimizer özeti</h4>'
            f"<p><b>Kaynak:</b> {', '.join(a.warehouse_id for a in opt.assignments) or '(yok)'} | "
            f"<b>Gönderi:</b> {opt.warehouse_count} | <b>Maliyet:</b> {opt.estimated_cost:.1f}</p>"
            f"<p>En yakın depo yaklaşımı: {near.estimated_cost:.1f} → "
            f"<span class='{'good' if savings > 0 else 'bad'}'>TASARRUF: {savings:.1f} ({savings / max(near.estimated_cost, 0.01) * 100:.1f}%)</span></p></div>",
            unsafe_allow_html=True,
        )


    # ===================================================================
    with t3:
        st.subheader("Stok Haritası — Ürün Arama ve En Yakın ≠ En Ucuz")
        st.markdown(
            '<div class="card"><p>Bir ürün + miktar + bölge seçin. Sistem stok bulunan depoları '
            "mesafe ve tahmini maliyetle listeler. Bu ekran projenin ana fikrini kanıtlar: "
            "<b>en yakın depo her zaman en ucuz depo değildir</b> (gönderi sabit ücreti ve "
            "stok riski nedeniyle).</p></div>",
            unsafe_allow_html=True,
        )
        skus = [p.sku for p in dataset.products]
        col1, col2, col3 = st.columns(3)
        sku = col1.selectbox("Ürün (SKU)", skus, index=0)
        qty = col2.number_input("Miktar", min_value=1, max_value=50, value=1, step=1)
        regions = sorted({c.region for c in dataset.customers})
        region = col3.selectbox("Teslimat bölgesi", regions)
        region_cfg = next(r for r in config.get("customers.regions", []) if r["name"] == region)
        cust_lat, cust_lon = float(region_cfg["center_lat"]), float(region_cfg["center_lon"])

        inv = dataset.inventory_state()
        cost_model = CostModel(config)
        sku_product = next((p for p in dataset.products if p.sku == sku), None)
        if sku_product is not None:
            st.markdown(
                f'<div class="card"><p><b>{sku}:</b> boyut {sku_product.unit_length_cm:.0f}x{sku_product.unit_width_cm:.0f}'
                f"x{sku_product.unit_height_cm:.0f} cm | ağırlık {sku_product.unit_weight:.2f} kg | "
                f"<b>desi {sku_product.desi}</b> | kategori {sku_product.category}</p>"
                + (
                    "<p><b>Kargo:</b> uygun firma tanımlı değil (bu kategori için) — standart maliyetle devam edilir</p>"
                    if config.get("shipping.enabled", False)
                    and config.get("shipping.category_map", {}).get(sku_product.category) is None
                    else ""
                )
                + "</div>",
                unsafe_allow_html=True,
            )
        candidates = []
        policy = CriticalStockPolicy(config)
        for w in dataset.warehouses:
            stock = inv.get(w.warehouse_id, sku)
            if stock < qty:
                continue
            km = haversine_km(cust_lat, cust_lon, w.latitude, w.longitude)
            duration = km / 60.0 * 60  # haversine estimate at 60 km/h
            cost = cost_model.shipment_cost(km, 1, duration)
            critical = policy.is_critical(inv, w.warehouse_id, sku, w.type)
            gated = policy.gated(inv, w, sku, km)
            esik = policy.threshold(w.type)
            yaricap = policy.radius_km(w.type)
            rol_tr = "Ana depo (HUB)" if w.type == "HUB" else "Bölge deposu (SATELLITE)"

            # Durum + sebep ACIKCA yazilir: onceki surumde "KAPALI" yaziyordu
            # ama neden kapali oldugu (esik / yaricap degerleri) gorunmuyordu.
            if gated:
                durum = "🔒 Bu siparişe gönderemez"
                sebep = (f"Stok {stock} adet, {esik} adetlik kritik eşiğin altında; "
                         f"müşteri de {round(km)} km ile bu deponun {round(yaricap)} km'lik "
                         "koruma yarıçapı dışında")
            elif critical:
                durum = "⚠ Gönderebilir (yakın müşteri)"
                sebep = (f"Stok {stock} adet, {esik} adetlik kritik eşiğin altında; ancak müşteri "
                         f"{round(km)} km ile {round(yaricap)} km'lik yarıçap içinde kaldığı için "
                         "gönderim serbest")
            else:
                durum = "✓ Gönderebilir"
                sebep = f"Stok {stock} adet, {esik} adetlik kritik eşiğin üzerinde"

            candidates.append({"Depo": w.warehouse_id, "Ad": w.name, "Depo rolü": rol_tr,
                               "Stok (adet)": stock, "Mesafe (km)": round(km, 1),
                               "Tahmini maliyet": round(cost, 1),
                               "Bu siparişte kullanılabilir mi?": durum,
                               "Neden?": sebep})
        st.markdown(f"### SKU-{sku} için {qty} adet: stok bulunan {len(candidates)} depo")
        if not candidates:
            st.warning("Bu miktarı karşılayan depo bulunamadı.")
        else:
            # Siralama olcutu ACIKCA: tahmini maliyet, kucukten buyuge.
            # Ayrica mesafe sirasi ayri bir sutun olarak verilir ki "en yakin"
            # ile "en ucuz" arasindaki fark tabloda gozle gorulebilsin.
            cand_df = pd.DataFrame(candidates).sort_values("Tahmini maliyet").reset_index(drop=True)
            cand_df.insert(0, "Sıra (maliyet)", range(1, len(cand_df) + 1))
            dist_rank = cand_df["Mesafe (km)"].rank(method="min").astype(int)
            cand_df.insert(1, "Sıra (mesafe)", dist_rank)
            st.markdown(
                '<div class="card"><h4>Bu liste neye göre sıralı?</h4>'
                "<p>Tablo <b>tahmini maliyete göre küçükten büyüğe</b> sıralanmıştır — "
                "rastgele değildir, depo kodu (W001, W002...) sırası da değildir.</p>"
                "<p><b>Tahmini maliyet</b> = gönderi çıkış + paketleme + (mesafe × km birim maliyeti) "
                "+ sürücü/süre + toplama + yol geçiş. Yani mesafeyi <u>içerir</u> ama sadece "
                "mesafeden ibaret değildir; her gönderinin mesafeden bağımsız sabit bir maliyeti "
                "vardır.</p>"
                "<p>İki sıra numarası yan yana verildi: <b>Sıra (maliyet)</b> tablonun kendi "
                "sıralaması, <b>Sıra (mesafe)</b> ise aynı depoların yalnızca kilometreye göre "
                "sırası. Bu iki sütunun farklı olduğu her satır, 'en yakın ≠ en ucuz' tezinin "
                "somut kanıtıdır.</p>"
                "<p><b>Diğer sütunlar:</b><br>"
                "• <b>Depo rolü</b> — <b>Ana depo (HUB)</b>: geniş ürün çeşidi ve yüksek stok "
                "tutan büyük merkez; daha uzaktaki siparişlere de gönderim yapar. "
                "<b>Bölge deposu (SATELLITE)</b>: dar çeşitle çalışan, esas olarak kendi "
                "çevresine hizmet eden küçük depo. İkisinin kritik stok eşiği ve koruma yarıçapı "
                "farklıdır — ana depoda daha yüksektir.<br>"
                "• <b>Bu siparişte kullanılabilir mi?</b> — deponun stoğu olsa bile sistem oradan "
                "gönderim yapabilir mi? <b>Neden?</b> sütununda gerekçesi rakamlarıyla yazılıdır.</p>"
                "<p><b>Not:</b> Bu ekran tek bir ürünü tek bir depodan göndermenin maliyetini "
                "karşılaştırır. Gerçek sipariş kararı (2. sekme) sepetin tamamına bakar ve buna "
                "bölme yükü, stok riski ve teslim süresi kalemlerini de ekler — bu yüzden oradaki "
                "sıralama bu tablodan farklı çıkabilir.</p></div>",
                unsafe_allow_html=True,
            )
            nearest = min(cand_df["Mesafe (km)"])
            cheapest_depo = cand_df.iloc[0]
            nearest_depo = cand_df[cand_df["Mesafe (km)"] == nearest].iloc[0]
            st.dataframe(cand_df, use_container_width=True, hide_index=True)
            if cheapest_depo["Depo"] == nearest_depo["Depo"]:
                insight = (
                    f"Bu üründe en yakın depo <b>{nearest_depo['Depo']}</b> "
                    f"({nearest_depo['Mesafe (km)']} km) aynı zamanda en ucuz depo "
                    f"({nearest_depo['Tahmini maliyet']} birim) — iki ölçüt burada çakışıyor. "
                    "Ürünü/bölgeyi değiştirerek ayrıştığı durumları görebilirsiniz."
                )
            else:
                fark = nearest_depo["Tahmini maliyet"] - cheapest_depo["Tahmini maliyet"]
                insight = (
                    f"En yakın depo <b>{nearest_depo['Depo']}</b> "
                    f"({nearest_depo['Mesafe (km)']} km, maliyet {nearest_depo['Tahmini maliyet']}), "
                    f"ama en ucuz depo <b>{cheapest_depo['Depo']}</b> "
                    f"({cheapest_depo['Mesafe (km)']} km, maliyet {cheapest_depo['Tahmini maliyet']}). "
                    f"En yakını seçmek bu üründe <b>{fark:.1f} birim daha pahalıya</b> gelirdi."
                )
            st.markdown(
                '<div class="explain"><b>İçgörü:</b> ' + insight + "</div>",
                unsafe_allow_html=True,
            )
            m = inventory_sku_map(dataset.warehouses, lambda wid, s: inv.get(wid, s), sku)
            add_legend(m, [("Büyük mavi = bol stok", "#1F618D"), ("Küçük mavi = az stok", "#AED6F1"), ("Gri = stok yok", "#95A5A6")])
            st_folium(m, width="100%", height=460)
            gated_rows = [c for c in candidates
                          if c["Bu siparişte kullanılabilir mi?"].startswith("🔒")]
            if gated_rows:
                st.markdown(
                    '<div class="explain"><b>Kilitli depolar neden kilitli?</b><br>'
                    f"Bu üründe <b>{len(gated_rows)} deponun</b> stoğu kritik eşiğin altına "
                    "düşmüş durumda. Bir deponun son birkaç adedi, o deponun <u>kendi yakın "
                    "çevresindeki</u> müşteriler için ayrılır — uzaktaki bir siparişe gönderilip "
                    "tükenirse, yarın yakındaki müşteriye verecek malı kalmaz. Seçtiğiniz teslimat "
                    "bölgesi bu depoların koruma yarıçapı dışında kaldığı için sistem bu siparişte "
                    "o depoları kullanmıyor.<br>"
                    "Kilitli depolar: <b>" + ", ".join(c["Depo"] for c in gated_rows) + "</b>.<br>"
                    "<i>İstisna:</i> başka hiçbir depo siparişi karşılayamıyorsa kilit açılır — "
                    "müşteriyi karşılıksız bırakmamak önceliklidir.</div>",
                    unsafe_allow_html=True,
                )

    # ===================================================================
    with t4:
        st.subheader("Analizler — Üç Karar Kuralının Karşılaştırması")
        metrics_df = pd.DataFrame([m.as_dict() for m in comparison.metrics.values()])

        st.markdown(
            '<div class="card"><h4>Bu ekranda ne var?</h4>'
            "<p>Aynı siparişler <b>üç farklı karar kuralıyla</b> baştan çalıştırıldı. Aşağıdaki "
            "tablolar bu üç kuralın aynı işi ne kadar iyi yaptığını gösterir:</p>"
            "<p>• <b>En Yakın Depo</b> — her ürünü, o ürünü stokta bulunduran en yakın depodan "
            "gönderir. Sahadaki sezgisel kural, bizim <u>karşılaştırma tabanımız</u>.<br>"
            "• <b>Açgözlü</b> — siparişi mümkün olduğunca az depoya sığdırmaya çalışır. Tek "
            "derdi kutu sayısını küçültmektir, maliyet değil.<br>"
            "• <b>Optimizasyon</b> — sepetin tamamı için <u>toplam maliyeti</u> en düşük depo "
            "kombinasyonunu matematiksel olarak seçer.</p>"
            "<p><b>Hangisi gerçekte uygulanıyor?</b> Sistemin çalıştırdığı ve önerdiği kural "
            "<b>Optimizasyon</b>'dur. Diğer ikisi hiçbir siparişe uygulanmaz; yalnızca "
            "<u>&quot;o kural kullanılsaydı ne olurdu?&quot;</u> sorusunun hesabıdır — yani "
            "kıyas noktasıdır. Tabloları, <b>Optimizasyon satırını En Yakın Depo satırıyla</b> "
            "kıyaslayarak okuyun.</p>"
            "<p><b>Bu sekmede sırasıyla:</b> ① üç kuralın genel karşılaştırması → "
            "② parçalanmanın (siparişin birden fazla kutuya bölünmesinin) ayrıntılı analizi → "
            "③ tek bir siparişte ne olduğu → ④ sonucun farklı koşullarda da geçerli olup "
            "olmadığı.</p></div>",
            unsafe_allow_html=True,
        )

        # Kutu dagilimini metriklerden degil, ham sonuclardan hesapla: metrikteki
        # single_warehouse_orders alani hic sevk edilemeyen (0 depolu) siparisleri
        # de "tek depo" sayiyor; burada dogru ayrimi gosteriyoruz.
        def _box_counts(name: str) -> dict:
            res = comparison.order_results[name]
            return {
                "tek": sum(1 for r in res if r.warehouse_count == 1),
                "bolunen": sum(1 for r in res if r.warehouse_count > 1),
                "sifir": sum(1 for r in res if r.warehouse_count == 0),
            }

        st.markdown("#### Tablo 1 — Siparişlere ne oldu?")
        rows_a = []
        for name in ["NearestAvailable", "Greedy", "Optimizer"]:
            m = comparison.metrics[name]
            bc = _box_counts(name)
            rows_a.append({
                "Karar kuralı": STRATEGY_TR[name],
                "Toplam sipariş": m.total_orders,
                "Tam karşılanan sipariş": m.fulfilled_orders,
                "Karşılama oranı (%)": round(m.fulfillment_rate * 100, 2),
                "Tek kutuda çıkan sipariş": bc["tek"],
                "Bölünen sipariş (2+ kutu)": bc["bolunen"],
                "Bölünme oranı (%)": round(m.split_rate * 100, 2),
                "Ortalama kutu / sipariş": round(m.average_warehouses_per_order, 2),
                "En çok kaç kutu": m.max_warehouses_per_order,
                "Hiç gönderilemeyen sipariş": bc["sifir"],
            })
        st.dataframe(pd.DataFrame(rows_a), use_container_width=True, hide_index=True)
        st.markdown(
            '<div class="card"><p><b>Sütunlar ne demek?</b></p>'
            "<p>• <b>Tam karşılanan sipariş / Karşılama oranı</b> — sepetteki <u>her ürünün her "
            "adedi</u> gönderilebildi mi? Bir ürünün 3 adedinden 2'si gittiyse o sipariş tam "
            "karşılanmış sayılmaz. <b>Yüksek olması iyidir.</b><br>"
            "• <b>Tek kutuda çıkan sipariş</b> — müşteriye tek paket gitti. <b>Yüksek iyidir.</b><br>"
            "• <b>Bölünen sipariş / Bölünme oranı</b> — müşteri tek sipariş verdi ama eve 2 veya "
            "daha fazla ayrı kargo gitti. Her ek kutu ayrı maliyet ve ayrı bekleme demek. "
            "<b>Düşük olması iyidir.</b><br>"
            "• <b>Ortalama kutu / sipariş</b> — bölünmenin ortalama şiddeti. 1,00 = hiç bölünme "
            "yok; 1,72 = her 100 siparişte 172 kutu çıkıyor. <b>Düşük iyidir.</b><br>"
            "• <b>En çok kaç kutu</b> — en kötü vaka: tek bir siparişin bölündüğü azami parça "
            "sayısı.<br>"
            "• <b>Hiç gönderilemeyen sipariş</b> — hiçbir depoda ürün bulunamadığı için tek bir "
            "kutu bile çıkmayan sipariş. <b>Düşük iyidir.</b> (Bu siparişler bölünme oranının "
            "paydasına girer ama 'tek kutuda çıkan' sayısına <u>girmez</u>.)</p></div>",
            unsafe_allow_html=True,
        )

        st.markdown("#### Tablo 2 — Bu kararlar kaça mal oldu?")
        rows_b = []
        for name in ["NearestAvailable", "Greedy", "Optimizer"]:
            m = comparison.metrics[name]
            rows_b.append({
                "Karar kuralı": STRATEGY_TR[name],
                "Ortalama mesafe (km/sipariş)": round(m.average_distance_km, 1),
                "Ortalama maliyet (birim/sipariş)": round(m.average_cost_per_order, 2),
                "Toplam maliyet (birim)": round(m.total_estimated_cost, 0),
                "— bunun kargo payı": round(m.average_kargo_cost, 2),
                "— stok riski payı": round(m.average_scarcity_cost, 2),
                "— teslim süresi cezası payı": round(m.average_sla_cost, 2),
                "— stok taşıma payı": round(m.average_holding_cost, 2),
                "Bölünen siparişlerin ort. maliyeti": round(m.average_split_order_cost, 2),
                "Tek kutuluk siparişlerin ort. maliyeti": round(m.average_nonsplit_order_cost, 2),
            })
        st.dataframe(pd.DataFrame(rows_b), use_container_width=True, hide_index=True)
        st.markdown(
            '<div class="card"><p><b>Sütunlar ne demek?</b></p>'
            "<p>• <b>Ortalama mesafe</b> — bir siparişin <u>tüm kutularının</u> kat ettiği yolun "
            "toplamı. Sipariş 2 kutuya bölündüyse iki deponun mesafesi de sayılır; bu yüzden "
            "bölünmeyi azaltmak mesafeyi de kısaltır. <b>Düşük iyidir.</b><br>"
            "• <b>Ortalama maliyet / sipariş</b> — <u>karar için bakılacak asıl rakam budur.</u> "
            "İçinde yol, sürücü, kutu, toplama, kargo, bölme yükü, stok riski ve teslim süresi "
            "cezasının hepsi vardır. <b>Düşük iyidir.</b><br>"
            "• <b>Toplam maliyet</b> — aynı rakamın tüm siparişler için toplamı.<br>"
            "• <b>“— ile başlayan satırlar”</b> — ortalama maliyetin <u>içindeki</u> alt kalemler, "
            "ayrı bir maliyet değil. Kargo genelde en büyük paydır; stok riski ve teslim süresi payı "
            "sıfıra yakınsa o kısıtlar bu koşuda devreye girmiyor demektir.<br>"
            "• <b>Bölünen siparişlerin ort. maliyeti</b> ile <b>tek kutuluk siparişlerin ort. "
            "maliyeti</b> — bölünmenin bedelini gösterir: bölünen bir sipariş, tek kutuluk bir "
            "siparişin yaklaşık "
            f"{tr(comparison.metrics['NearestAvailable'].average_split_order_cost / max(1e-9, comparison.metrics['NearestAvailable'].average_nonsplit_order_cost), 1)}"
            " katına mal oluyor. <b>Dikkat:</b> bu son iki sütunu satırdan satıra "
            "(kuraldan kurala) kıyaslamayın — her kural farklı siparişleri farklı kovalara "
            "koyduğu için sayılar aynı şeyi ölçmez. Kuralları kıyaslarken "
            "<b>Ortalama maliyet / sipariş</b> sütununa bakın.</p>"
            "</div>",
            unsafe_allow_html=True,
        )

        opt_m = metrics_df[metrics_df["strategy"] == "Optimizer"].iloc[0]
        near_m = metrics_df[metrics_df["strategy"] == "NearestAvailable"].iloc[0]
        st.markdown(
            f'<div class="explain"><b>Sonuç:</b> En Yakın Depo tabanına kıyasla Optimizasyon, '
            f"parçalanmayı %{tr((near_m['split_rate'] - opt_m['split_rate']) / near_m['split_rate'] * 100)} azalttı, "
            f"sipariş başına maliyeti %{tr((near_m['average_cost_per_order'] - opt_m['average_cost_per_order']) / near_m['average_cost_per_order'] * 100)} düşürdü, "
            f"ortalama mesafeyi %{tr((near_m['average_distance_km'] - opt_m['average_distance_km']) / near_m['average_distance_km'] * 100)} kısalttı. "
            "Açgözlü kural ikisinin arasında kalır: parçalanmayı en çok o azaltır ama maliyeti "
            "optimizasyon kadar düşüremez, çünkü yalnızca gönderi sayısını küçültmeye bakar, "
            "toplam maliyeti değil.</div>",
            unsafe_allow_html=True,
        )

        st.markdown("---")
        st.markdown("### Parçalanma (Split) Analizi — bir sipariş neden birden fazla kutuda gidiyor?")

        # --- 0) Once KAVRAM: yonetici "split" kelimesini bilmek zorunda degil --
        st.markdown(
            '<div class="card"><h4>Önce kavram: parçalanma nedir?</h4>'
            "<p>Bir müşteri sepetine 3 ürün atıyor. Bu 3 ürünün <b>hepsi aynı depoda varsa</b> "
            "sipariş <b>tek kutuda</b> çıkar. Ama ürünlerden biri o depoda yoksa, o ürün "
            "<b>başka bir depodan</b> gönderilmek zorunda kalır. Müşteri tek sipariş verdi ama "
            "eve <b>iki ayrı kargo</b> geliyor. İşte buna <b>parçalanma (split)</b> diyoruz.</p>"
            "<p><b>Neden para kaybettirir?</b> İkinci kutu bedava değildir. Fazladan açılan her kutu "
            "için şunlar ödenir:</p>"
            f"<p>&nbsp;&nbsp;① <b>Gönderi çıkış: {tr(float(config.get('cost.dispatch_cost', 10.0)))} birim</b> — "
            "irsaliye, elleçleme, kargoya teslim gibi her kutu için bir kez oluşan sabit masraf<br>"
            f"&nbsp;&nbsp;② <b>Paketleme: {tr(float(config.get('cost.packaging_cost_per_shipment', 5.0)))} birim</b> — "
            "koli, dolgu, bant, etiket<br>"
            f"&nbsp;&nbsp;③ <b>Bölme yükü: {tr(float(config.get('cost.split_penalty', 15.0)))} birim</b> — "
            "<i>hemen aşağıda açıklanıyor</i><br>"
            f"&nbsp;&nbsp;<b>Toplam: {tr(float(config.get('cost.dispatch_cost', 10.0)) + float(config.get('cost.packaging_cost_per_shipment', 5.0)) + float(config.get('cost.split_penalty', 15.0)))} birim</b>, "
            "üstüne ikinci deponun yol ve kargo masrafı.</p>"
            '<div class="explain"><b>Bölme yükü nedir? (en çok karıştırılan kalem)</b><br>'
            "Bu, kimseye kesilen bir fatura <u>değildir</u>. Sipariş bölündüğünde ortaya çıkan "
            "ama hiçbir faturada görünmeyen yükün paraya çevrilmiş halidir:<br>"
            "&nbsp;&nbsp;• müşteri iki paketi iki ayrı gün bekler, memnuniyeti düşer<br>"
            "&nbsp;&nbsp;• iki ayrı takip numarası ve iki ayrı teslimat izlenir<br>"
            "&nbsp;&nbsp;• &quot;diğer ürünüm nerede?&quot; çağrıları çağrı merkezine yük bindirir<br>"
            "&nbsp;&nbsp;• iki paketten birinin iade edilme ihtimali artar<br>"
            "Bu yükü modele koymazsak sistem siparişi bölmeyi <b>bedava</b> sanır ve gereksiz "
            f"yere böler. Bu yüzden fazladan her kutu için sabit "
            f"{tr(float(config.get('cost.split_penalty', 15.0)))} birim eklenir "
            f"(<b>tek kutu: 0 &nbsp;·&nbsp; iki kutu: {tr(float(config.get('cost.split_penalty', 15.0)))} "
            f"&nbsp;·&nbsp; üç kutu: {tr(2 * float(config.get('cost.split_penalty', 15.0)))}</b>). "
            "Bu rakam bir varsayımdır; Ne Olurdu Testi sekmesinden değiştirip sonuca etkisini "
            "ölçebilirsiniz.</div>"
            "<p><b>Bu bölümün sorusu şu:</b> Optimizasyon bu parçalanmayı ne kadar azaltıyor ve "
            "bu kaç para ediyor?</p></div>",
            unsafe_allow_html=True,
        )

        ship_df_rows, order_rows = [], []
        for name, results_list in comparison.order_results.items():
            for r in results_list:
                order_rows.append({"order_id": r.order_id, "strategy": name,
                                   "warehouse_count": r.warehouse_count, "cost": r.estimated_cost})
                for a in r.assignments:
                    for item in a.items:
                        ship_df_rows.append({"order_id": r.order_id, "strategy": name,
                                             "warehouse_id": a.warehouse_id, "sku": item.sku,
                                             "qty": item.quantity})
        o_df = pd.DataFrame(order_rows)
        total_orders = int(len(o_df[o_df["strategy"] == "Optimizer"]))
        near_split = int((o_df[o_df["strategy"] == "NearestAvailable"]["warehouse_count"] > 1).sum())
        opt_split = int((o_df[o_df["strategy"] == "Optimizer"]["warehouse_count"] > 1).sum())
        avoided = near_split - opt_split
        piv = o_df.pivot_table(index="order_id", columns="strategy", values="warehouse_count")
        piv = piv[["NearestAvailable", "Optimizer"]].dropna()
        extra_packages = int((piv["NearestAvailable"] - piv["Optimizer"]).clip(lower=0).sum())
        pkg_cost = (float(config.get("cost.packaging_cost_per_shipment", 5.0))
                    + float(config.get("cost.dispatch_cost", 10.0))
                    + float(config.get("cost.split_penalty", 15.0)))

        # --- 1) 4 kart: her birinin altinda ne demek oldugu yazili ------------
        st.markdown("### Rakamlar")
        c1, c2, c3, c4 = st.columns(4)
        cards5 = [
            (tr(near_split, 0), "Parçalanan sipariş — En Yakın Depo",
             f"{tr(total_orders, 0)} siparişin {tr(near_split, 0)} tanesi (%{tr(near_split / total_orders * 100)}) "
             "birden fazla kutuda gidiyordu"),
            (tr(opt_split, 0), "Parçalanan sipariş — Optimizasyon",
             f"aynı siparişlerin sadece {tr(opt_split, 0)} tanesi (%{tr(opt_split / total_orders * 100)}) "
             "parçalanıyor"),
            (tr(avoided, 0), "Kurtarılan sipariş",
             "bu kadar sipariş artık müşteriye tek kutuda gidiyor"),
            (tr(extra_packages * pkg_cost, 0), "Önlenen kutu maliyeti (birim)",
             f"{tr(extra_packages, 0)} ek kutu × {tr(pkg_cost)} birim"),
        ]
        for col, (num, label, note) in zip([c1, c2, c3, c4], cards5):
            col.markdown(
                f'<div class="card"><div class="kpi-num">{num}</div>'
                f'<div class="kpi-label"><b>{label}</b><br>{note}</div></div>',
                unsafe_allow_html=True,
            )

        # --- 2) Kac kutuya bolunuyor? En sezgisel tablo ------------------------
        st.markdown("### Sipariş kaç kutuya bölünüyor?")
        st.markdown(
            f'<div class="card"><p>Aşağıdaki tablo tek soruya cevap verir: <b>{tr(total_orders, 0)} siparişin '
            "kaçı 1 kutu, kaçı 2 kutu, kaçı 3+ kutu olarak çıkıyor?</b> Soldaki sütun taban "
            "kuralı, sağdaki optimizasyon. <b>1 kutu satırının büyümesi</b> ve alt satırların "
            "küçülmesi istediğimiz şeydir.</p></div>",
            unsafe_allow_html=True,
        )
        box_rows = []
        max_wh = int(o_df["warehouse_count"].max())
        for k in range(0, max_wh + 1):
            n_near = int((o_df[o_df["strategy"] == "NearestAvailable"]["warehouse_count"] == k).sum())
            n_opt = int((o_df[o_df["strategy"] == "Optimizer"]["warehouse_count"] == k).sum())
            if n_near == 0 and n_opt == 0:
                continue
            label = "Hiç gönderilemedi (stok yok)" if k == 0 else (
                "1 kutu — sipariş bölünmedi ✓" if k == 1 else f"{k} kutu — {k} ayrı depodan")
            box_rows.append({
                "Sipariş kaç kutuya bölündü": label,
                "En Yakın Depo (adet)": n_near,
                "En Yakın Depo (%)": round(n_near / total_orders * 100, 1),
                "Optimizasyon (adet)": n_opt,
                "Optimizasyon (%)": round(n_opt / total_orders * 100, 1),
                "Değişim (adet)": n_opt - n_near,
            })
        st.dataframe(pd.DataFrame(box_rows), use_container_width=True, hide_index=True)
        one_box_near = int((o_df[o_df["strategy"] == "NearestAvailable"]["warehouse_count"] == 1).sum())
        one_box_opt = int((o_df[o_df["strategy"] == "Optimizer"]["warehouse_count"] == 1).sum())
        st.markdown(
            '<div class="explain"><b>Bu tablonun tek cümlesi:</b> Tek kutuda çıkan sipariş '
            f"sayısı <b>{tr(one_box_near, 0)} → {tr(one_box_opt, 0)}</b> yükseldi "
            f"(+{tr(one_box_opt - one_box_near, 0)} sipariş). En çok azalan grup, 2 kutuya "
            "bölünen siparişler; yani optimizasyonun kazancı ağırlıkla <b>ikinci kutuyu "
            "kapatmaktan</b> geliyor, 4-5 kutuluk uç vakalardan değil.</div>",
            unsafe_allow_html=True,
        )

        # --- 3) Somut ornek: gercek bir siparis -------------------------------
        st.markdown("### Somut örnek — gerçekten ne oluyor?")
        example = None
        for oid in piv.index:
            if piv.loc[oid, "NearestAvailable"] >= 2 and piv.loc[oid, "Optimizer"] == 1:
                example = oid
                break
        if example is not None:
            ex_near = next(r for r in comparison.order_results["NearestAvailable"] if r.order_id == example)
            ex_opt = next(r for r in comparison.order_results["Optimizer"] if r.order_id == example)
            ex_order = next(o for o in dataset.orders if o.order_id == example)
            ex_cust = dataset.customer_by_id()[ex_order.customer_id]
            near_lines = "<br>".join(
                f"&nbsp;&nbsp;📦 Kutu {i + 1}: <b>{a.warehouse_id}</b> deposundan "
                + ", ".join(f"{it.sku} × {it.quantity}" for it in a.items)
                + f" &nbsp;({tr(a.distance_km)} km)"
                for i, a in enumerate(ex_near.assignments)
            )
            opt_lines = "<br>".join(
                f"&nbsp;&nbsp;📦 Kutu {i + 1}: <b>{a.warehouse_id}</b> deposundan "
                + ", ".join(f"{it.sku} × {it.quantity}" for it in a.items)
                + f" &nbsp;({tr(a.distance_km)} km)"
                for i, a in enumerate(ex_opt.assignments)
            )
            ex_gain = ex_near.estimated_cost - ex_opt.estimated_cost
            # Hangi kararin UYGULANDIGI acikca isaretlenir: sistem Optimizasyon
            # kuralini calistirir; En Yakin Depo yalnizca karsilastirma tabanidir
            # ve hicbir siparise uygulanmaz.
            st.markdown(
                f'<div class="card"><h4>{example} — müşteri: {ex_cust.region}</h4>'
                f"<p><b>Sepet:</b> " + ", ".join(f"{i.sku} × {i.quantity}" for i in ex_order.items) + "</p>"
                '<div style="border-left:5px solid #1E8449;background:#EAF5EC;padding:10px 14px;'
                'border-radius:8px;margin:10px 0;">'
                '<p style="margin:0 0 4px 0;"><b>✅ SİSTEMİN UYGULADIĞI KARAR — Optimizasyon</b></p>'
                f"<p style=\"margin:0;\">Müşteriye <b>{ex_opt.warehouse_count} kutu</b> gider:<br>"
                f"{opt_lines}<br>&nbsp;&nbsp;→ toplam <b>{tr(ex_opt.estimated_cost)} birim</b></p></div>"
                '<div style="border-left:5px solid #C0392B;background:#FBEEEC;padding:10px 14px;'
                'border-radius:8px;margin:10px 0;">'
                '<p style="margin:0 0 4px 0;"><b>❌ UYGULANMADI — En Yakın Depo (yalnızca '
                "karşılaştırma tabanı)</b></p>"
                f"<p style=\"margin:0;\">Eski/sezgisel kural kullanılsaydı müşteriye "
                f"<b>{ex_near.warehouse_count} ayrı kutu</b> giderdi:<br>"
                f"{near_lines}<br>&nbsp;&nbsp;→ toplam <b>{tr(ex_near.estimated_cost)} birim</b></p></div>"
                f"<p style=\"color:#1E8449\"><b>Bu tek siparişte kazanç: {tr(ex_gain)} birim</b> — "
                "ve müşteri tek paket alıyor. Yukarıdaki "
                f"{tr(avoided, 0)} rakamı, bunun gibi siparişlerin sayısıdır.</p>"
                '<p style="font-size:12px;color:#5b6472;margin-top:8px;">Not: Kırmızı kutu '
                "gerçekleşen bir olay değildir; <u>aynı sipariş eski kuralla yapılsaydı</u> ne "
                "olacağının hesabıdır. Simülasyonda stoğu tüketen ve raporlanan karar yeşil "
                "kutudaki karardır.</p></div>",
                unsafe_allow_html=True,
            )
        else:
            st.info("Bu koşuda taban kuralının böldüğü ama optimizasyonun tek kutuda çözdüğü "
                    "bir sipariş bulunamadı.")

        # --- 4) Bolge bazinda: nerede sorun var? ------------------------------
        st.markdown("### Sorun hangi bölgelerde yoğunlaşıyor?")
        st.markdown(
            '<div class="card"><p>Parçalanma her bölgede aynı değildir. Yüksek parçalanma oranı '
            "olan bölge şu demektir: <b>oradaki müşterilerin sepetleri yakındaki depolardan tek "
            "seferde kapatılamıyor</b> — yani o bölgenin depolarında ürün çeşitliliği yetersiz. "
            "Bu tablo, hangi bölgede <b>stok yerleşimini düzeltmenin</b> en çok işe yarayacağını "
            "gösterir. Son sütun, optimizasyonun o bölgede sorunun ne kadarını yazılım tarafında "
            "çözebildiğini söyler; <b>kalan kısım fiziksel bir stok problemidir</b> ve ancak "
            "ürünü o bölgeye koyarak çözülür.</p></div>",
            unsafe_allow_html=True,
        )
        cust_map = {o.order_id: dataset.customer_by_id()[o.customer_id].region for o in dataset.orders}
        piv2 = piv.reset_index()
        piv2["Bölge"] = piv2["order_id"].map(cust_map)
        region_rows = []
        for region, grp in piv2.groupby("Bölge"):
            near_pct = (grp["NearestAvailable"] > 1).mean() * 100
            opt_pct = (grp["Optimizer"] > 1).mean() * 100
            region_rows.append({
                "Bölge": region,
                "Sipariş sayısı": len(grp),
                "Parçalanan sipariş % — taban kuralı": round(near_pct, 1),
                "Parçalanan sipariş % — optimizasyon": round(opt_pct, 1),
                "Optimizasyonun çözdüğü kısım (puan)": round(near_pct - opt_pct, 1),
                "Yazılımla çözülemeyen (kalan %)": round(opt_pct, 1),
            })
        reg_df = pd.DataFrame(region_rows).sort_values(
            "Yazılımla çözülemeyen (kalan %)", ascending=False
        )
        st.dataframe(reg_df, use_container_width=True, hide_index=True)
        if not reg_df.empty:
            worst = reg_df.iloc[0]
            best_fix = reg_df.sort_values("Optimizasyonun çözdüğü kısım (puan)", ascending=False).iloc[0]
            st.markdown(
                '<div class="explain"><b>Aksiyon:</b> En sorunlu bölge '
                f"<b>{worst['Bölge']}</b> — optimizasyondan sonra bile siparişlerin "
                f"%{tr(worst['Yazılımla çözülemeyen (kalan %)'])}'i parçalanmaya devam ediyor. "
                "Burada yapılacak iş yazılım değil <b>stok yerleşimidir</b>: o bölgenin deposuna "
                "eksik ürün gruplarını koymak. Buna karşılık "
                f"<b>{best_fix['Bölge']}</b> bölgesinde optimizasyon tek başına "
                f"{tr(best_fix['Optimizasyonun çözdüğü kısım (puan)'])} puanlık iyileşme "
                "sağlıyor — orada ek stok yatırımı gerekmiyor.</div>",
                unsafe_allow_html=True,
            )

        # ---- Tek siparis incelemesi (eski "waterfall" grafigi kaldirildi) ----
        # Grafik iki stratejinin kalemlerini yan yana cubuk olarak gosteriyordu
        # ama hangi rakamin ne oldugunu yazmadigi icin okunmuyordu. Yerine
        # kalem kalem, fark sutunlu ve duz Turkce yorumlu bir tablo kondu.
        st.markdown("### Tek Sipariş İncelemesi — bu siparişte tam olarak ne değişti?")
        st.markdown(
            '<div class="card"><p>Buraya kadarki tüm rakamlar <b>5.000 siparişin toplamı veya '
            "ortalamasıydı</b>. Burada ise <b>tek bir siparişi</b> seçip, iki karar kuralının o "
            "siparişte ne yaptığını "
            "ve maliyet farkının hangi kalemden doğduğunu birebir görürsünüz.</p>"
            "<p><b>Önemli — hangisi gerçekte uygulanıyor?</b> Sistem her siparişte "
            "<b>Optimizasyon</b> kuralını çalıştırır; stoğu düşen, kutusu çıkan ve raporlanan "
            "karar odur. <b>En Yakın Depo</b> hiçbir siparişe uygulanmaz — yalnızca "
            "<u>&quot;eski/sezgisel kural kullanılsaydı ne olurdu?&quot;</u> sorusunun hesabıdır, "
            "yani karşılaştırma tabanıdır.</p>"
            "<p>• <b>✅ Optimizasyon (uygulanan):</b> sepetin tamamı için toplam maliyeti en düşük "
            "depo kombinasyonu.<br>"
            "• <b>❌ En Yakın Depo (uygulanmayan taban):</b> her ürün için, o ürünü stokta "
            "bulunduran en yakın depo.</p>"
            "<p>Aşağıdaki tablodaki her satır maliyet motorunun bir kalemidir; <b>Fark</b> sütunu "
            "o kalemde uygulanan kararın kazandırdığı (+) veya bilinçli olarak fazladan harcadığı "
            "(−) tutardır.</p></div>",
            unsafe_allow_html=True,
        )
        wf_ids = order_ids[:200]
        wf_sel = st.selectbox("İncelenecek sipariş", wf_ids, index=5)
        wf = order_explanation(wf_sel)
        wf_ex = wf["explanation"]
        wf_order = wf["order"]
        near_bd = wf_ex.nearest_breakdown
        opt_bd = wf_ex.breakdown
        near_res = wf["results"]["NearestAvailable"]
        opt_res = wf["results"]["Optimizer"]

        wf_basket = ", ".join(f"{i.sku} × {i.quantity}" for i in wf_order.items)
        wf_gain_head = near_res.estimated_cost - opt_res.estimated_cost
        # Hangi karar UYGULANDI, hangisi sadece kiyas: acikca isaretlenir.
        st.markdown(
            f'<div class="card"><h4>{wf_sel} — sepet: {wf_basket}</h4>'
            '<div style="border-left:5px solid #1E8449;background:#EAF5EC;padding:10px 14px;'
            'border-radius:8px;margin:10px 0;">'
            '<p style="margin:0 0 4px 0;"><b>✅ SİSTEMİN UYGULADIĞI KARAR — Optimizasyon</b></p>'
            f"<p style=\"margin:0;\">Depo(lar): "
            f"<b>{', '.join(a.warehouse_id for a in opt_res.assignments) or 'karşılanamadı'}</b> → "
            f"{opt_res.warehouse_count} kutu, {tr(opt_res.total_distance)} km, "
            f"toplam <b>{tr(opt_res.estimated_cost)} birim</b></p></div>"
            '<div style="border-left:5px solid #C0392B;background:#FBEEEC;padding:10px 14px;'
            'border-radius:8px;margin:10px 0;">'
            '<p style="margin:0 0 4px 0;"><b>❌ UYGULANMADI — En Yakın Depo (karşılaştırma '
            "tabanı)</b></p>"
            f"<p style=\"margin:0;\">Eski/sezgisel kural kullanılsaydı: "
            f"<b>{', '.join(a.warehouse_id for a in near_res.assignments) or 'karşılanamadı'}</b> → "
            f"{near_res.warehouse_count} kutu, {tr(near_res.total_distance)} km, "
            f"toplam <b>{tr(near_res.estimated_cost)} birim</b></p></div>"
            + (
                f'<p style="color:#1E8449;margin:0;"><b>Bu siparişte fark: '
                f"{tr(wf_gain_head)} birim optimizasyon lehine.</b></p>"
                if wf_gain_head > 0.05 else
                (f'<p style="color:#C0392B;margin:0;"><b>Bu siparişte fark: '
                 f"{tr(abs(wf_gain_head))} birim optimizasyon aleyhine</b> — sebebi aşağıda "
                 "açıklanıyor.</p>"
                 if wf_gain_head < -0.05 else
                 '<p style="margin:0;"><b>Bu siparişte iki kural da aynı kararı verdi; '
                 "maliyet farkı yok.</b></p>")
            )
            + '<p style="font-size:12px;color:#5b6472;margin-top:8px;">Aşağıdaki tabloda '
            "<b>Fark</b> sütunu = kırmızı kutunun kalemi eksi yeşil kutunun kalemi. Artı değer, "
            "sistemin uyguladığı kararın o kalemde kazandırdığı tutardır.</p></div>",
            unsafe_allow_html=True,
        )

        comps = [
            ("Gönderi çıkış (dispatch)", near_bd.dispatch, opt_bd.dispatch,
             "her gönderi için bir kez alınan sabit çıkış maliyeti"),
            ("Paketleme", near_bd.packaging, opt_bd.packaging,
             "her gönderi için bir koli/paketleme maliyeti"),
            ("Mesafe", near_bd.distance, opt_bd.distance,
             "kat edilen toplam km × km birim maliyeti"),
            ("Sürücü / süre", near_bd.time, opt_bd.time,
             "yolda geçen sürenin sürücü ve zaman maliyeti"),
            ("Toplama (picking)", near_bd.picking, opt_bd.picking,
             "depoda her sipariş satırını raftan toplama işçiliği"),
            ("Yol geçiş (toll)", near_bd.toll, opt_bd.toll,
             "köprü/otoyol geçiş ücreti"),
            ("Bölme yükü (parçalama cezası)", near_bd.split, opt_bd.split,
             "siparişin birden çok kutuya bölünmesinin, faturada görünmeyen yükü"),
            ("Stok kıtlığı riski", near_bd.scarcity, opt_bd.scarcity,
             "emniyet stoğunun altına düşmenin cezası"),
            ("SLA cezası", near_bd.sla, opt_bd.sla,
             "teslim süresi taahhüdünün aşılması"),
            ("Stok taşıma", near_bd.holding, opt_bd.holding,
             "çekilen stoğun bağladığı sermaye"),
            ("Kargo (desi tarifesi)", near_bd.kargo, opt_bd.kargo,
             "ürün ölçülerinden hesaplanan desi üzerinden kargo firması ücreti"),
            ("Karşılanamayan ceza", near_bd.unfulfilled, opt_bd.unfulfilled,
             "sepetten karşılanamayan adetlerin cezası"),
        ]
        wf_rows = []
        for label, nv, ov, meaning in comps:
            if abs(nv) < 0.005 and abs(ov) < 0.005:
                continue
            d = nv - ov
            wf_rows.append({
                "Maliyet kalemi": label,
                "Bu kalem ne demek": meaning,
                "❌ En Yakın Depo (uygulanmadı)": round(nv, 2),
                "✅ Optimizasyon (uygulanan)": round(ov, 2),
                "Fark": round(d, 2),
                "Yorum": "tasarruf" if d > 0.005 else ("bilinçli ek maliyet" if d < -0.005 else "aynı"),
            })
        wf_rows.append({
            "Maliyet kalemi": "TOPLAM",
            "Bu kalem ne demek": "yukarıdaki kalemlerin toplamı",
            "❌ En Yakın Depo (uygulanmadı)": round(near_bd.total(), 2),
            "✅ Optimizasyon (uygulanan)": round(opt_bd.total(), 2),
            "Fark": round(near_bd.total() - opt_bd.total(), 2),
            "Yorum": "net",
        })
        st.dataframe(pd.DataFrame(wf_rows), use_container_width=True, hide_index=True)

        wf_gain = near_bd.total() - opt_bd.total()
        if abs(wf_gain) < 0.05:
            wf_msg = (
                "Bu siparişte iki kural <b>aynı kararı</b> verdi; maliyet farkı yok. "
                "5.000 siparişin çoğunda durum budur — tasarruf, kuralların ayrıştığı "
                f"{exec_summary.orders_changed:,} siparişten gelir. Farklı bir sipariş seçerek "
                "ayrışan örnekleri görebilirsiniz."
            )
        elif wf_gain > 0:
            drv = max((r for r in wf_rows if r["Maliyet kalemi"] != "TOPLAM"),
                      key=lambda r: r["Fark"], default=None)
            extra = ""
            if near_res.warehouse_count != opt_res.warehouse_count:
                extra = (
                    f" Mekanizma: taban kuralı siparişi {near_res.warehouse_count} gönderiye "
                    f"bölüyordu, optimizasyon {opt_res.warehouse_count} gönderi ile çözdü."
                )
            wf_msg = (
                f"Bu siparişte optimizasyon <b>{tr(wf_gain)} birim tasarruf</b> sağladı. "
                f"En büyük katkı <b>{drv['Maliyet kalemi']}</b> kaleminden geliyor "
                f"({tr(drv['Fark'])} birim).{extra}"
            )
        else:
            # Optimizasyonun daha pahali cikmasinin GERCEK sebebini soyle: en sik
            # sebep maliyet degil, v5 kritik stok kapisidir (sert kisit). Genel
            # "SLA olabilir" tahmini yerine olayin kendisi raporlanir.
            if opt_res.critical_gate_applied or opt_res.critical_fallback_used:
                cause = (
                    " <b>Sebep: kritik stok koruması.</b> Taban kuralının seçtiği ucuz depo, "
                    "bu ürün için eşik altı stokta ve müşteri o deponun koruma yarıçapı dışında "
                    "kaldığı için optimizasyon oradan gönderim yapamadı. Bu bilinçli bir takastır: "
                    "bu siparişte birkaç birim fazla ödenir, buna karşılık o deponun yakın "
                    "çevresindeki müşterilere karşı stoksuz kalma riski önlenir. Eşik ve yarıçap "
                    "değerleri <code>config/simulation.yaml → critical_stock</code> bölümünde "
                    "tanımlıdır."
                )
            else:
                cause = (
                    " Olası sebepler: emniyet stoğunu korumak (Stok kıtlığı riski satırı), "
                    "teslim süresi taahhüdünü tutturmak (SLA satırı) veya desi/kargo tarifesinin "
                    "daha ucuz çıktığı bir depo (Kargo satırı). Yukarıdaki tabloda Fark sütunu "
                    "negatif olan satırlar bu takası gösterir."
                )
            wf_msg = (
                f"Bu siparişte optimizasyonun maliyeti tabandan <b>{tr(abs(wf_gain))} birim "
                "yüksek</b>. Bu tek başına hata değildir — optimizasyon toplam maliyeti 5.000 "
                "sipariş genelinde düşürür, tek tek her siparişte değil." + cause
            )
        st.markdown(f'<div class="explain"><b>Bu siparişin okuması:</b> {wf_msg}</div>',
                    unsafe_allow_html=True)

        # ---- Senaryo karsilastirmasi ----------------------------------------
        st.markdown("### Senaryo Karşılaştırması — sonuç hangi koşullarda değişir?")
        scenario_csv = PROJECT_ROOT / "data" / "outputs" / "scenario_comparison.csv"
        st.markdown(
            '<div class="card"><h4>Bu tablo tam olarak neyi karşılaştırıyor?</h4>'
            "<p>Yukarıdaki tüm sonuçlar <b>tek bir dünya varsayımı</b> altında üretildi: belirli bir "
            "stok bolluğu, belirli bir stoksuz kalma oranı, belirli maliyet katsayıları. Haklı bir "
            "itiraz şudur: <i>'Bu sonuç sadece seçtiğiniz varsayımlar yüzünden mi çıkıyor?'</i></p>"
            "<p>Senaryo karşılaştırması bu itirazı cevaplar. <b>Aynı üç karar kuralı</b> "
            "(En Yakın Depo / Açgözlü / Optimizasyon), <b>bilerek değiştirilmiş dünyalarda</b> "
            "baştan çalıştırılır. Her senaryoda üç kural da yeniden koşar; böylece "
            "<b>senaryolar arası değil, her senaryonun KENDİ İÇİNDE kurallar arası</b> fark okunur.</p>"
            "<p><b>Doğru okuma:</b> Bir satırı diğer senaryonun satırıyla kıyaslamayın (farklı "
            "dünyalar, farklı stok seviyeleri — rakamlar kıyaslanabilir değildir). Her senaryo "
            "bloğunda <u>Optimizasyon satırının, En Yakın Depo satırına göre</u> ne kadar iyi "
            "olduğuna bakın. Optimizasyon her senaryoda önde çıkıyorsa sonuç sağlamdır; bazı "
            "senaryolarda avantaj kayboluyorsa, o koşullarda bu yatırımın getirisi düşüktür.</p>"
            "</div>",
            unsafe_allow_html=True,
        )
        scenario_desc = {
            "A_healthy_inventory": "Sağlıklı stok — depolarda geniş SKU kapsamı, stoksuz kalma çok düşük. "
                                   "İyimser durum: sepetler zaten tek depodan kapanabiliyor.",
            "B_inventory_fragmentation": "Stok dağınıklığı — ürünler depolara serpilmiş, kapsama düşük. "
                                         "Siparişi tek depodan kapatmak zor; parçalanma baskısı yüksek.",
            "C_high_stockout": "Yüksek stoksuzluk — sık stoksuz kalma ve dar stok bantları. "
                               "Karşılama oranının en çok zorlandığı senaryo.",
            "D_strong_copurchase": "Güçlü birlikte satın alma — sepetlerde çok ürünlü, birbirine bağlı "
                                   "kombinasyonlar artıyor. Sepet büyüdükçe tek depodan kapatmak zorlaşır.",
            "E_split_is_expensive": "Parçalanma pahalı — bölme yükü ve gönderi çıkış maliyeti "
                                    "yükseltildi. Birleştirmenin değerini test eder.",
            "F_distance_is_expensive": "Mesafe pahalı — km birim maliyeti yükseltildi, gönderi sabit "
                                       "maliyeti düşürüldü. Yakınlığın değerini test eder.",
        }
        if scenario_csv.exists():
            import datetime as _dt

            sc_df = pd.read_csv(scenario_csv, encoding="utf-8-sig")
            mtime = _dt.datetime.fromtimestamp(scenario_csv.stat().st_mtime)
            st.warning(
                f"Bu tablo canlı hesaplanmaz; ayrı bir toplu koşudan gelen dosyadan okunur "
                f"(`data/outputs/scenario_comparison.csv`, son güncelleme: "
                f"{mtime:%d.%m.%Y %H:%M}). Konfigürasyon veya sipariş sayısı o tarihten sonra "
                f"değiştiyse rakamlar üstteki canlı tabloyla örtüşmez. Yenilemek için: "
                f"`python scripts/compare_strategies.py`"
            )
            sc_rows = []
            for name in sc_df["scenario"].unique():
                sc_rows.append({"Senaryo": name, "Bu senaryoda ne değişti": scenario_desc.get(name, "—")})
            st.markdown("**Senaryolar ne anlama geliyor?**")
            st.dataframe(pd.DataFrame(sc_rows), use_container_width=True, hide_index=True)

            st.markdown("**Her senaryoda kuralların karşılaştırması**")
            sc_show = sc_df[[
                "scenario", "strategy", "fulfillment_rate", "split_rate",
                "average_distance_km", "average_cost_per_order", "total_estimated_cost",
            ]].rename(columns={
                "scenario": "Senaryo", "strategy": "Karar kuralı",
                "fulfillment_rate": "Karşılama oranı", "split_rate": "Parçalanma oranı",
                "average_distance_km": "Ort. mesafe (km)",
                "average_cost_per_order": "Ort. maliyet/sipariş",
                "total_estimated_cost": "Toplam maliyet",
            }).replace(STRATEGY_TR)
            st.dataframe(sc_show, use_container_width=True, hide_index=True)

            # Senaryo bazinda Optimizasyon vs En Yakin Depo ozeti
            summary_rows = []
            for name, grp in sc_df.groupby("scenario", sort=False):
                try:
                    n = grp[grp["strategy"] == "NearestAvailable"].iloc[0]
                    o = grp[grp["strategy"] == "Optimizer"].iloc[0]
                except IndexError:
                    continue
                cost_gain = (n["average_cost_per_order"] - o["average_cost_per_order"]) / n["average_cost_per_order"] * 100 \
                    if n["average_cost_per_order"] else 0.0
                split_gain = (n["split_rate"] - o["split_rate"]) / n["split_rate"] * 100 if n["split_rate"] else 0.0
                summary_rows.append({
                    "Senaryo": name,
                    "Maliyet kazancı (%)": round(cost_gain, 1),
                    "Parçalanma azalması (%)": round(split_gain, 1),
                    "Sonuç": "Optimizasyon önde" if cost_gain > 0.5
                             else ("fark yok" if cost_gain > -0.5 else "Optimizasyon geride"),
                })
            st.markdown("**Özet — her senaryoda Optimizasyon, En Yakın Depo'ya göre nerede?**")
            st.dataframe(pd.DataFrame(summary_rows), use_container_width=True, hide_index=True)
            st.markdown(
                '<div class="explain"><b>Nasıl okunur:</b> Bu son tablo tek soruyu cevaplar — '
                "<i>optimizasyonun avantajı şansa mı bağlı?</i> Tüm satırlarda 'Optimizasyon önde' "
                "yazıyorsa avantaj varsayımlara duyarlı değildir. Bir senaryoda kazanç sıfıra "
                "yaklaşıyorsa, o koşulda (örneğin stok zaten her yerde bolsa) sezgisel kural da "
                "yeterlidir; yatırımın karşılığı stoğun dağınık olduğu ve parçalanmanın pahalı "
                "olduğu koşullarda ortaya çıkar.</div>",
                unsafe_allow_html=True,
            )
        else:
            st.info(
                "Senaryo dosyası henüz üretilmemiş. Oluşturmak için: "
                "`python scripts/compare_strategies.py`"
            )

    # ===================================================================

    # ===================================================================
    with t5:
        st.subheader("Ne Olurdu Testi — \"Şu varsayımı değiştirsem sonuç değişir miydi?\"")

        base_avg = comparison.metrics["Optimizer"].average_cost_per_order
        st.markdown(
            '<div class="card"><h4>Bu ekran ne işe yarar?</h4>'
            "<p>Buraya kadarki tüm sonuçlar <b>bizim seçtiğimiz maliyet varsayımlarıyla</b> "
            "hesaplandı: kilometre başına şu kadar, her kutu için şu kadar, stoksuz kalmanın "
            "cezası bu kadar. Bu noktada sorulması gereken soru şudur: "
            "<i>bu varsayımlar yanlış çıkarsa sonuç geçerliliğini yitirir mi?</i></p>"
            "<p>Bu ekran o soruyu test eder. İlgili kaydırıcının değeri değiştirilip <b>Testi "
            "Çalıştır</b> seçildiğinde sistem <u>simülasyonu yeni varsayımla yeniden "
            "çalıştırır</u> ve sonucu taban koşuyla yan yana sunar.</p>"
            "<p><b>Bu testten elde edilen iki çıktı vardır:</b><br>"
            "1) <b>Dayanıklılık kanıtı:</b> Bir varsayım iki katına çıkarıldığında dahi optimizasyon "
            "taban kuralının önünde kalıyorsa, sonuç o varsayıma bağlı değildir; bulgu "
            "savunulabilir demektir.<br>"
            "2) <b>Hangi kalem belirleyici:</b> Bir parametre değiştiğinde sonuç belirgin şekilde "
            "değişiyorsa, o kalemin sahadaki gerçek değerinin <b>doğru ölçülmesi</b> gerekir. "
            "Sonuç neredeyse hiç değişmiyorsa o kalem karar açısından belirleyici değildir.</p></div>",
            unsafe_allow_html=True,
        )
        st.markdown(
            '<div class="explain"><b>Önce birim sorusu: "simülasyon birimi" nedir?</b><br>'
            "Bu proje gerçek Özdilek tarifesi kullanmadığı için hiçbir rakam TL değildir; "
            "hepsi <b>aynı ölçekte, kendi içinde tutarlı</b> yapay bir para birimidir "
            "(\"simülasyon birimi\"). Ölçeği tutturmak için tek referans şudur: bu koşuda "
            f"<b>ortalama bir sipariş {tr(base_avg, 0)} birime mal oluyor</b>. Yani 15 birimlik "
            "birimlik bir bölme yükü, ortalama siparişin yaklaşık "
            f"%{tr(15 / base_avg * 100, 1)}'i kadardır. Gerçek TL karşılığı istenirse tüm "
            "kalemler tek bir katsayıyla çarpılır; oranlar ve sıralama değişmez.</div>",
            unsafe_allow_html=True,
        )

        def param_note(text: str) -> None:
            st.markdown(
                f'<div style="font-size:12px;color:#5b6472;margin:-8px 0 14px 2px;'
                f'border-left:3px solid #d7dbe0;padding-left:8px;">{text}</div>',
                unsafe_allow_html=True,
            )

        col1, col2 = st.columns(2)
        with col1:
            st.markdown("**Maliyet Ayarları** — bir gönderinin neye mal olduğu")

            c_km = st.slider("Km ücreti", 0.0, 5.0, float(config.get("cost.cost_per_km", 1.2)), 0.1)
            param_note(
                f"<b>Birim:</b> simülasyon birimi / kilometre. <b>Şu an {tr(c_km, 1)}</b> → "
                f"100 km'lik bir gönderinin yol kalemi {tr(100 * c_km, 0)} birim.<br>"
                "<b>Ne test eder:</b> Yakıt/nakliye pahalanırsa ne olur? Yükseltirseniz mesafe "
                "ağırlık kazanır, sistem <u>daha yakın</u> depoları tercih etmeye başlar ve "
                "parçalanma yeniden artabilir (yakın ama eksik depolar cazip hale gelir)."
            )

            c_fixed = st.slider("Gönderi çıkış (dispatch)", 0.0, 50.0, float(config.get("cost.dispatch_cost", 10.0)), 1.0)
            param_note(
                f"<b>Birim:</b> simülasyon birimi / gönderi (sabit, mesafeden bağımsız). "
                f"<b>Şu an {tr(c_fixed, 0)}</b> → bir siparişi 3 kutuya bölmek, sırf bu kalemden "
                f"{tr(3 * c_fixed, 0)} birim demektir.<br>"
                "<b>Ne test eder:</b> Kutu başına sabit yük (irsaliye, elleçleme, kargo kabul) "
                "yüksekse birleştirmenin değeri artar. Bu değer yükseltildiğinde optimizasyonun "
                "taban kuralına olan farkının açılması beklenir."
            )

            c_split = st.slider("Bölme yükü (parçalama cezası)", 0.0, 100.0, float(config.get("cost.split_penalty", 15.0)), 1.0)
            param_note(
                f"<b>Birim:</b> simülasyon birimi / <u>ek</u> gönderi. <b>Şu an {tr(c_split, 0)}</b> "
                f"→ 1 kutu: 0, 2 kutu: {tr(c_split, 0)}, 3 kutu: {tr(2 * c_split, 0)} birim.<br>"
                "<b>Ne test eder:</b> Bu, kutu maliyetinin <u>ötesindeki</u> görünmeyen yüktür: "
                "müşteri memnuniyetsizliği, ikinci teslimat takibi, artan iade riski, çağrı "
                "merkezi. Bu sayıyı ne kadar yüksek koyarsanız \"parçalanmayı önlemek\" o kadar "
                "değerli hale gelir. Kurumun bu yükü nasıl değerlendirdiğine dair bir tahmin girilerek "
                "sonucun ne kadar değiştiği ölçülebilir."
            )

            c_pack = st.slider("Paketleme", 0.0, 50.0, float(config.get("cost.packaging_cost_per_shipment", 5.0)), 1.0)
            param_note(
                f"<b>Birim:</b> simülasyon birimi / gönderi. <b>Şu an {tr(c_pack, 0)}</b> → koli, "
                "dolgu, bant, etiket. Her ek kutu bu bedeli bir kez daha ödetir."
            )

            c_driver = st.slider("Sürücü saatlik ücreti", 0.0, 300.0, float(config.get("cost.driver_cost_per_hour", 120.0)), 10.0)
            param_note(
                f"<b>Birim:</b> simülasyon birimi / saat. <b>Şu an {tr(c_driver, 0)}</b> → "
                f"dakikada {tr(c_driver / 60, 2)} birim; 90 dakikalık bir sevkiyat "
                f"{tr(c_driver / 60 * 90, 0)} birim sürücü maliyeti demektir.<br>"
                "<b>Ne test eder:</b> Zaman maliyeti yüksekse trafik/süre öne çıkar; sistem "
                "kilometre olarak uzak ama <u>süre olarak</u> hızlı depolara kayar."
            )

        with col2:
            st.markdown("**Stok ve Risk Ayarları** — deponun elindeki mal ve onu koruma isteği")

            c_scarcity = st.slider("Stok kıtlığı ceza ağırlığı", 0.0, 300.0, float(config.get("inventory.scarcity_penalty_weight", 60.0)), 10.0)
            param_note(
                f"<b>Birim:</b> simülasyon birimi / emniyet stoğunun altına düşülen adet. "
                f"<b>Şu an {tr(c_scarcity, 0)}</b> → bir karar emniyet stoğunun 2 adet altına "
                f"iniyorsa yaklaşık {tr(2 * c_scarcity, 0)} birim ceza yazılır (A/B/C çarpanıyla "
                "değişir; A ürününde daha ağır).<br>"
                "<b>Ne test eder:</b> \"Stoğu korumak\" ile \"bugünkü siparişi ucuza göndermek\" "
                "arasındaki dengeyi. 0 yaparsanız sistem stoğu umursamaz, en ucuzu seçer. "
                "Yükseltirseniz stoğu korumak için <u>bilerek daha pahalı</u> depolara gider."
            )

            c_safety = st.slider("Safety stock oranı (%)", 0.0, 0.5, float(config.get("inventory.safety_stock_percent", 0.15)), 0.05)
            param_note(
                f"<b>Birim:</b> oran (0–0,5). <b>Şu an {tr(c_safety, 2)}</b> → her deponun her "
                f"üründeki stoğunun %{tr(c_safety * 100, 0)}'i <u>dokunulmaz rezerv</u> sayılır; "
                "sipariş karşılamada kullanılabilir sayılmaz.<br>"
                "<b>Ne test eder:</b> Temkinli stok politikasının bedeli. Yükseltirseniz "
                "kullanılabilir stok azalır → karşılama oranı düşer ve parçalanma artar. "
                "Bu kaydırıcı, stok politikasındaki temkin düzeyinin sayısal karşılığıdır."
            )

            c_carrier = st.slider("Kargo tarife çarpanı", 0.5, 3.0, float(config.get("shipping.tariff_multiplier", 1.0)), 0.1)
            param_note(
                f"<b>Birim:</b> çarpan. <b>Şu an {tr(c_carrier, 1)}</b> → "
                + ("tarife tablosundaki fiyatlar aynen kullanılıyor."
                   if abs(c_carrier - 1.0) < 0.05 else
                   f"tüm kargo firmalarının fiyatı %{tr(abs(c_carrier - 1) * 100, 0)} "
                   + ("artırıldı." if c_carrier > 1 else "düşürüldü."))
                + "<br><b>Ne test eder:</b> Kargo zammı senaryosu. Kargo, toplam maliyetin en "
                "büyük kalemidir; pahalandığında sistem küçük desili/farklı firmaya uygun "
                "kombinasyonlara kayar mı, yoksa karar değişmez mi?"
            )

            st.markdown(
                '<div style="font-size:12px;color:#5b6472;margin:6px 0 2px 2px;">'
                "<b>Aşağıdaki üç kaydırıcı için — A / B / C nedir?</b> Ürünler satış hızına göre "
                "sınıflanır: <b>A</b> = az çeşit, çok satan (hızlı devreden); <b>B</b> = orta; "
                "<b>C</b> = çok çeşit, az satan (yavaş devreden). Değer bir <u>olasılıktır</u>: "
                "0,05 demek, o gruptaki ürünlerin bir depoda stoksuz bulunma ihtimali %5 demek."
                "</div>",
                unsafe_allow_html=True,
            )
            so_a = st.slider("A ürünü stok yokluğu", 0.0, 0.5, float(config.get("inventory.stockout_probability.A", 0.05)), 0.01)
            so_b = st.slider("B ürünü stok yokluğu", 0.0, 0.6, float(config.get("inventory.stockout_probability.B", 0.15)), 0.01)
            so_c = st.slider("C ürünü stok yokluğu", 0.0, 0.7, float(config.get("inventory.stockout_probability.C", 0.35)), 0.01)
            param_note(
                f"<b>Şu an:</b> A %{tr(so_a * 100, 0)} · B %{tr(so_b * 100, 0)} · "
                f"C %{tr(so_c * 100, 0)} ihtimalle stoksuz.<br>"
                "<b>Ne test eder:</b> Bu üç değer, depolardaki stok disiplinini temsil eder. Üçünü "
                "birlikte yükseltmek, stoğun daha dağınık ve eksik olduğu bir düzeni modellemek "
                "demektir; beklenen sonuç karşılama oranının düşmesi ve parçalanmanın artmasıdır. "
                "Belirleyici olan, bu zorlaştırılmış koşulda dahi optimizasyonun taban kuralının "
                "önünde kalıp kalmadığıdır."
            )

        n_orders = st.slider("Test sipariş sayısı", 200, 2000, 600, 100)
        param_note(
            f"<b>Birim:</b> adet sipariş. <b>Şu an {tr(n_orders, 0)}</b> — taban koşu "
            f"{tr(comparison.metrics['Optimizer'].total_orders, 0)} siparişle yapıldı. Test "
            "küçük tutulur ki sonuç saniyeler içinde gelsin. <b>Dikkat:</b> bu yüzden test "
            "sütunundaki mutlak rakamlar taban sütunuyla birebir kıyaslanmamalı; bakılacak şey "
            "<u>test içindeki stratejiler arası fark</u> ve değişimin <u>yönüdür</u>. Kesin "
            "rakam gerekiyorsa 2000'e çekin."
        )

        if st.button("Testi Çalıştır", type="primary"):
            with st.spinner("Test simülasyonu çalışıyor..."):
                scenario = run_quick_scenario(
                    {
                        "cost": {"cost_per_km": c_km, "dispatch_cost": c_fixed, "packaging_cost_per_shipment": c_pack,
                                 "split_penalty": c_split, "driver_cost_per_hour": c_driver},
                        "inventory": {"scarcity_penalty_weight": c_scarcity, "safety_stock_percent": c_safety,
                                      "stockout_probability": {"A": so_a, "B": so_b, "C": so_c}},
                        "shipping": {"tariff_multiplier": c_carrier},
                    },
                    n_orders,
                )
            base = pd.DataFrame([m.as_dict() for m in comparison.metrics.values()])
            rows_w = []
            for name in ["NearestAvailable", "Greedy", "Optimizer"]:
                b = base[base["strategy"] == name].iloc[0]
                s = scenario[scenario["strategy"] == name].iloc[0]
                rows_w.append({
                    "Karar kuralı": STRATEGY_TR[name],
                    "Taban parçalanma (%)": round(b["split_rate"] * 100, 2),
                    "Test parçalanma (%)": round(s["split_rate"] * 100, 2),
                    "Taban maliyet/sipariş": round(b["average_cost_per_order"], 2),
                    "Test maliyet/sipariş": round(s["average_cost_per_order"], 2),
                    "Test karşılama (%)": round(s["fulfillment_rate"] * 100, 2),
                })
            st.markdown("### Sonuç — Taban koşu vs Test koşusu")
            st.dataframe(pd.DataFrame(rows_w), use_container_width=True, hide_index=True)

            b_o = base[base["strategy"] == "Optimizer"].iloc[0]
            b_n = base[base["strategy"] == "NearestAvailable"].iloc[0]
            s_o = scenario[scenario["strategy"] == "Optimizer"].iloc[0]
            s_n = scenario[scenario["strategy"] == "NearestAvailable"].iloc[0]

            def _edge(near_row, opt_row) -> float:
                """Optimizasyonun En Yakin Depo tabanina karsi maliyet ustunlugu (%)."""
                nc = float(near_row["average_cost_per_order"])
                return (nc - float(opt_row["average_cost_per_order"])) / nc * 100 if nc else 0.0

            base_edge = _edge(b_n, b_o)
            edge = _edge(s_n, s_o)
            verdict = (
                "Optimizasyonun üstünlüğü bu varsayım altında da <b>korunuyor</b> — sonuç "
                "seçtiğiniz parametreye bağlı değil."
                if edge > 0.5 else
                "Bu varsayım altında optimizasyonun üstünlüğü <b>kayboluyor</b>. Bu önemli bir "
                "bulgudur: bu koşulda sezgisel kural da yeterlidir, yatırımın karşılığı yoktur."
            )
            st.markdown(
                '<div class="explain"><b>Nasıl okunur:</b><br>'
                f"1) <b>Optimizasyonun tabana karşı üstünlüğü:</b> taban koşuda "
                f"%{tr(base_edge)} ucuzdu; bu testte %{tr(edge)} ucuz. {verdict}<br>"
                f"2) <b>Değişimin yönü:</b> Optimizasyonda parçalanma "
                f"{tr((s_o['split_rate'] - b_o['split_rate']) * 100)} puan, sipariş başına "
                f"maliyet {tr(s_o['average_cost_per_order'] - b_o['average_cost_per_order'])} "
                "birim değişti (eksi = iyileşme, artı = kötüleşme).<br>"
                f"3) <b>Karşılama oranı:</b> testte %{tr(s_o['fulfillment_rate'] * 100)}. "
                "Bu oran ciddi düştüyse maliyet iyileşmesi aldatıcıdır — sistem ucuzlamamış, "
                "sadece daha az sipariş karşılamıştır. Önce bu satıra bakın.</div>",
                unsafe_allow_html=True,
            )

    # ===================================================================
    with t6:
        st.subheader("Sık Sorulan Sorular ve Metodoloji")
        faqs = [
            ("Parçalanma oranı nedir, neden önemli?",
             "Sipariş birden fazla depodan geliyorsa parçalanmıştır; her parça ayrı gönderim ve "
             "paketleme maliyeti demektir. Azaltmak = daha az maliyet."),
            ("Neden bazı siparişler karşılanamıyor?",
             "Varsayımsal stok yokluğu (A %5, B %15, C %35) nedeniyle ürün hiçbir depoda yoksa "
             "sipariş karşılanamaz. Ne Olurdu Testi sekmesinden stok yokluğu "
             "olasılıklarını 0'a çekerek karşılama %100'e yaklaşır."),
            ("Maliyet birimi TL mi?",
             "Hayır, simülasyon birimidir. Gerçek tarifeler gelene kadar göreceli karşılaştırma içindir."),
            ("Haritalardaki çizgiler neden düz?",
             "Kuş uçuşu (Haversine) mesafesidir. GOOGLE_MAPS_API_KEY tanımlanırsa gerçek karayolu "
             "rotaları gösterilir; yoksa sistem tahminle çalışır ve bunu etiketler."),
            ("Safety stock ve stok kıtlığı cezası ne işe yarar?",
             "Optimizer bir depodaki stoğu tüketmenin gelecekteki satışları riske atıp atmayacağını "
             "hesaplar. Az stoklu yakın depo yerine bol stoklu uzak depoyu seçebilir — bu, "
             "'stok maliyetine göre routing' özelliğidir."),
            ("Karşı-gerçek (counterfactual) analiz nedir?",
             "'En yakın depo seçilseydi ne olurdu?' sorusunun cevabıdır. Kararın denetlenebilir "
             "olmasını sağlar — yalnızca 'model böyle dedi' demez, nedenini gösterir."),
            ("'Tasarruf' kelimesi ne kadar doğru?",
             "Yalnızca tahmini lojistik maliyet farkıdır; kâr değildir. Gerçek kâr için gelir, ürün "
             "maliyeti, iade ve operasyon giderleri gerekir (contribution margin ile yaklaşılabilir)."),
            ("Gerçek Özdilek verisiyle nasıl çalışır?",
             "Veri yükleme katmanı CSV okur; gerçek sipariş/stok CSV'leri aynı formatta gelirse "
             "algoritmalar ve bu ekran değişmeden çalışır."),
        ]
        for q, a in faqs:
            with st.expander(q):
                st.markdown(a)
        st.markdown(
            '<div class="card"><h4>Metodoloji</h4>'
            "<p><b>Sorun:</b> Sipariş hangi depo/depolardan, hangi rota ile, hangi stok seviyesi "
            "korunarak gönderilirse şirket için en avantajlı karar olur?</p>"
            "<p><b>Çözüm:</b> Haversine ile aday filtreleme → (opsiyonel) gerçek rota → OR-Tools CP-SAT "
            "optimizasyonu: gönderim + mesafe + sürücü + paketleme + toll + split + stok kıtlığı + SLA "
            "maliyetlerini birlikte minimize eder; karar gerekçesi ve karşı-gerçek analiziyle açıklanır.</p>"
            "<p>Sabitler config/simulation.yaml içindedir ve simülasyon varsayımıdır.</p></div>",
            unsafe_allow_html=True,
        )


if __name__ == "__main__":
    main()