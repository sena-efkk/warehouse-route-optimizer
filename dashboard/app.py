"""Özdilek Lojistik Simülasyonu v2 - Karar Destek Arayüzü.

8 sekme: Yönetici Özeti / Sipariş Kaynaklandırma / Stok Haritası / Analizler /
Split Analizi / Rota Ekonomisi / Ne Olurdu Testi / SSS-Metodoloji.

Tüm veriler SENTETİK varsayımlardır; gerçek Özdilek verisi değildir.
"""

from __future__ import annotations

import sys
from pathlib import Path

import folium
import matplotlib
import pandas as pd
import streamlit as st

matplotlib.use("Agg")
import matplotlib.pyplot as plt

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
from src.inventory.availability import FulfillmentClass, classify_warehouse
from src.routing.google_routes import GoogleRoutesProvider
from src.routing.haversine_route import HaversineRouteProvider
from src.routing.openrouteservice_route import OpenRouteServiceRouteProvider
from src.routing.polyline_utils import decode_polyline
from src.routing.route_profiles import RouteProfile
from src.routing.service import HybridDistanceAdapter, RoutingService
from src.simulation.comparison import run_comparison
from src.simulation.cost import CostModel
from src.sourcing.base import SourcingContext
from src.sourcing.candidate_selector import select_candidates
from src.sourcing.coverage import least_cost_split
from src.sourcing.critical_stock import CriticalStockPolicy
from src.sourcing.greedy_sourcing import GreedyStrategy
from src.sourcing.nearest_warehouse import NearestAvailableStrategy
from src.sourcing.optimization_sourcing import OptimizationStrategy
from src.sourcing.plan_generator import generate_partial_report, generate_plans
from src.visualization.maps import add_legend, inventory_sku_map, order_shipment_map, warehouse_network_map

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
    <p>Depo seçimi + stok zekâsı + rota ekonomisi + karar açıklanabilirliği</p>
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
    from collections import Counter

    counter: Counter = Counter()
    total_cost = 0.0
    assigned = 0
    for r in results:
        for a in r.assignments:
            if a.atana_kargo:
                counter[a.atana_kargo] += 1
                assigned += 1
                total_cost += a.kargo_maliyeti
    return {"counts": dict(counter), "assigned": assigned, "total_cost": total_cost}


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
        top_explanations.append(
            {
                "plan": plan,
                "explanation": explain_plan(plan, order, customer, ctx, alternatives=plans[:idx] + plans[idx + 1 :]),
                "comparison": (
                    compare_plans(plan, plans[1], order, customer, ctx)
                    if idx == 0 and len(plans) > 1
                    else None
                ),
                "distance_km": sum(ctx.distance_km(w, customer) for w in plan.warehouses_used),
                "duration_max": max([ctx.duration_minutes(w) or 0 for w in plan.warehouses_used] or [0]),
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

    t1, t2, t3, t4, t5, t6, t7, t8 = st.tabs(
        ["1. Yönetici Özeti", "2. Sipariş Kaynaklandırma", "3. Stok Haritası", "4. Analizler",
         "5. Split Analizi", "6. Rota Ekonomisi", "7. Ne Olurdu Testi", "8. SSS / Metodoloji"]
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
            (f"{exec_summary.total_orders:,}", "Analiz edilen sipariş"),
            (f"{exec_summary.savings_total:,.0f}", "Toplam lojistik tasarruf (sim. birimi)"),
            (f"{exec_summary.savings_per_order:.2f}", "Sipariş başına tasarruf"),
            (f"%{exec_summary.split_reduction_pct:.0f}", "Split (parçalama) azalması"),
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
                (f"%{exec_summary.distance_reduction_pct:.0f}", "Toplam mesafe azalması"),
                (f"{exec_summary.avoided_splits:,}", "Önlenen split sipariş"),
                (f"{exec_summary.extra_packages_avoided:,}", "Önlenen ek paket/gönderi"),
                (f"{exec_summary.orders_changed:,}", "Optimizer'ın karar değiştirdiği sipariş"),
            ],
        ):
            col.markdown(
                f'<div class="card"><div class="kpi-num">{num}</div>'
                f'<div class="kpi-label">{label}</div></div>',
                unsafe_allow_html=True,
            )

        st.markdown(
            f'<div class="explain"><b>Neden tasarruf edildi?</b><br>'
            f"Optimizer, en yakın depo yaklaşımına kıyasla parçalanmayı %{exec_summary.split_reduction_pct:.0f} "
            f"azalttı ({exec_summary.avoided_splits} sipariş tek depodan karşılandı), gönderim mesafesini "
            f"%{exec_summary.distance_reduction_pct:.0f} kısalttı ve toplam lojistik maliyetini "
            f"%{exec_summary.savings_pct:.1f} düşürdü. "
            f"Toplam {exec_summary.extra_packages_avoided} paket/gönderi gereksiz açılmadı.</div>",
            unsafe_allow_html=True,
        )
        if exec_summary.biggest_opportunity:
            opp = exec_summary.biggest_opportunity
            st.markdown(
                f'<div class="card"><h4>En büyük fırsat — stok konumlandırma</h4>'
                f"<p><b>{opp['sku']}</b>: {opp['far_fulfillment_count']} siparişte ürün 80 km'den uzak "
                f"depolardan karşılanmak zorunda kaldı.</p>"
                f"<p>{opp['suggestion']}</p></div>",
                unsafe_allow_html=True,
            )
        st.markdown("### Tasarruf dağılımı (sipariş başına, sim. birimi)")
        bucket_df = pd.DataFrame(
            [{"Tasarruf aralığı": k, "Sipariş sayısı": v} for k, v in exec_summary.savings_buckets.items()]
        )
        st.dataframe(bucket_df, use_container_width=True, hide_index=True)
        st.markdown(
            '<div class="card"><p><b>Okuma:</b> Bu dağılım yöneticiye "optimizasyonun gerçek ticari '
            "değeri hangi siparişlerde ortaya çıkıyor\" sorusunu cevaplar. Büyük çoğunluk 0-25 birim "
            "aralığındaysa, kaynaklar yalnızca yüksek tasarruflu siparişlere odaklanabilir.</p></div>",
            unsafe_allow_html=True,
        )

        # Kargo firmasi dagilimi (Optimizer kararlari uzerinden)
        opt_results = comparison.order_results.get("Optimizer", [])
        cdist = carrier_distribution(opt_results)
        if cdist["assigned"] > 0:
            st.markdown("### Kargo firması dağılımı (Optimizer kararları — sentetik tarife)")
            rows_c = []
            for firma, adet in sorted(cdist["counts"].items(), key=lambda kv: -kv[1]):
                rows_c.append({"Kargo firması": firma, "Sipariş/gönderi sayısı": adet,
                               "Pay (%)": round(adet / cdist["assigned"] * 100, 1)})
            st.dataframe(pd.DataFrame(rows_c), use_container_width=True, hide_index=True)
            st.caption(f"Kargo atanan gönderi: {cdist['assigned']} | Tahmini toplam kargo maliyeti: "
                       f"{cdist['total_cost']:,.0f} simülasyon birimi "
                       "(fiyat matrisi kargo_tarifeleri.json — sentetik varsayımdır)")

        # v5: kritik stok korumasi bilgilendirmesi (agrega)
        cs_cfg = config.get("critical_stock", {})
        if cs_cfg.get("enabled", False):
            st.markdown("### Kritik Stok Koruması (v5 — bilgilendirme)")
            th = cs_cfg.get("threshold_units", {})
            rd = cs_cfg.get("radius_km", {})
            st.markdown(
                '<div class="card"><p><b>Kural:</b> SKU bazında depo stoğu (ATP) eşiğin altına düşerse '
                "depo o ürün için <b>kritik</b> sayılır. Kritik depo, yarıçapı dışındaki siparişlere o ürünü "
                "göndermez (mesafe kapısı) ve aday sıralamasında geriye itilir. Yerel siparişler (yarıçap "
                "içindeki müşteriler) normal karşılanır; hiç açık alternatif yoksa kapı gevşer ve kritik "
                "depodan karşılama yapılır (fallback) — fulfillment korunur.</p>"
                f"<p><b>Eşik (adet):</b> HUB {th.get('HUB', 20)} | SATELLITE {th.get('SATELLITE', 10)} &nbsp;&nbsp;"
                f"<b>Yarıçap (km):</b> HUB {rd.get('HUB', 120)} | SATELLITE {rd.get('SATELLITE', 50)} &nbsp;&nbsp;"
                f"<b>Sıralama demotion:</b> {cs_cfg.get('ranking_demotion_km', 100)} km sanal ceza</p></div>",
                unsafe_allow_html=True,
            )
            cs_rows = []
            for name, metrics in comparison.metrics.items():
                cs_rows.append({
                    "Strateji": STRATEGY_TR.get(name, name),
                    "Kapı uygulanan sipariş": metrics.critical_gate_orders,
                    "Fallback (zorunlu kritik depo)": metrics.critical_fallback_orders,
                })
            cs_df = pd.DataFrame(cs_rows)
            st.dataframe(cs_df, use_container_width=True, hide_index=True)
            st.caption("Kapı yalnızca Optimizer stratejisinde uygulanır (matematiksel kaynaklandırma); "
                       "fallback sayısı yüksekse eşik/yarıçap değerleri config/simulation.yaml "
                       "→ critical_stock bölümünden kalibre edilmelidir.")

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
        if not plans:
            st.warning("Geçerli fulfillment planı üretilemedi (stok yetersiz).")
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
                f"kargo {c['kargo_maliyeti']:.1f} birim ({c['teslimat']})"
                + (f" [{c['kaynak']}]" if c["kaynak"] else "")
                for c in carriers
            )
            st.markdown(
                f'<div class="card strategy-card" style="border-left-color:{COLORS["Optimizer"] if idx == 0 else "#7F8C8D"};">'
                f"<h4>{medal} #{idx + 1} — {plan.warehouses_used[0] if len(plan.warehouses_used) == 1 else '+'.join(plan.warehouses_used)} "
                f"({source_label})</h4>"
                f"<p>Gönderi: {plan.shipments} | Mesafe: {item['distance_km']:.1f} km | Süre: {item['duration_max']:.0f} dk | "
                f"Karşılama: %{plan.coverage * 100:.0f}</p>"
                f"<p>Rota (kargo hariç): <b>{plan.route_cost:.1f}</b> | Kargo: <b>{plan.kargo_cost:.1f}</b> | "
                f"Split: {plan.split_cost:.1f} | Stok riski: {plan.inventory_risk:.1f} | SLA: {plan.sla_cost:.1f} | "
                f"Stok taşıma: {plan.holding_cost:.1f} → <b>Toplam: {plan.total_cost:.1f}</b></p>"
                f"<p>Kargo (dahil): {carrier_html}</p>"
                f'<div class="explain"><b>NEDEN #{idx + 1}?</b><br>{bullets}'
                + (f"<br>{warnings}" if warnings else "")
                + "</div></div>",
                unsafe_allow_html=True,
            )

        # ---- B vs C counterfactual -----------------------------------------
        if len(plans) > 1:
            bc_compare = top[0]["comparison"]
            if bc_compare:
                st.markdown("### Neden #1 de #2 değil? (karşılaştırma)")
                comp_df = pd.DataFrame(bc_compare["rows"])
                st.dataframe(comp_df, use_container_width=True, hide_index=True)
                st.markdown(f'<div class="explain"><b>Sonuç:</b> {bc_compare["narrative"]}</div>', unsafe_allow_html=True)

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

        # ---- Custom Order (Önizleme) ----------------------------------------
        with st.expander("Özel Sipariş (Custom Order) — önizleme, stok tüketmez"):
            st.markdown(
                "Teslimat bölgesi + ürün/miktar girip aynı pipeline'ı çalıştırın. "
                "Bu bir <b>önizlemedir</b>: simülasyon stoğu tüketilmez (Preview). "
                "'Execute' yalnızca stok kopyası üzerinde hesap yapar, ana veri değişmez.",
            )
            c1, c2 = st.columns(2)
            cust_regions = sorted({c.region for c in dataset.customers})
            c_region = c1.selectbox("Teslimat bölgesi", cust_regions, key="custom_region")
            c_reg_cfg = next(r for r in config.get("customers.regions", []) if r["name"] == c_region)
            cust_lat, cust_lon = float(c_reg_cfg["center_lat"]), float(c_reg_cfg["center_lon"])
            custom_items = []
            for row_i in range(3):
                with st.columns([2, 1, 1])[0]:
                    pass
            skus = [p.sku for p in dataset.products]
            c_sku1 = c1.selectbox("Ürün 1", skus, key="custom_sku1")
            c_q1 = c2.number_input("Miktar 1", 1, 20, 1, key="custom_q1")
            cc1, cc2 = st.columns(2)
            c_sku2 = cc1.selectbox("Ürün 2 (opsiyonel)", ["(yok)"] + skus, key="custom_sku2")
            c_q2 = cc2.number_input("Miktar 2", 1, 20, 1, key="custom_q2", disabled=c_sku2 == "(yok)")
            c_sku3 = st.selectbox("Ürün 3 (opsiyonel)", ["(yok)"] + skus, key="custom_sku3")
            c_q3 = st.number_input("Miktar 3", 1, 20, 1, key="custom_q3", disabled=c_sku3 == "(yok)")
            execute_mode = st.checkbox("Execute modu (stok kopyasında sipariş sonrası stoku göster)", value=False)
            if st.button("Özel Siparişi Analiz Et", type="secondary"):
                custom_items = [(c_sku1, c_q1)]
                if c_sku2 != "(yok)":
                    custom_items.append((c_sku2, c_q2))
                if c_sku3 != "(yok)":
                    custom_items.append((c_sku3, c_q3))
                custom_order = type("O", (), {
                    "order_id": "CUSTOM",
                    "customer_id": "CUSTOM_C",
                    "created_at": None,
                    "items": [type("I", (), {"sku": s, "quantity": q})() for s, q in custom_items],
                    "service_level": "STANDARD",
                    "total_units": sum(q for _, q in custom_items),
                })()
                custom_customer = type("C", (), {"customer_id": "CUSTOM_C", "region": c_region,
                                                 "latitude": cust_lat, "longitude": cust_lon, "location": None})()
                ctx = make_ctx()
                custom_customer.location = type("P", (), {"latitude": cust_lat, "longitude": cust_lon})()
                ctx.customer = custom_customer
                cplans = generate_plans(custom_order, custom_customer, ctx)
                cpartial = generate_partial_report(custom_order, custom_customer, ctx)
                st.markdown(f"**{c_region}** bölgesine {sum(q for _, q in custom_items)} adet ürün için üretilen planlar:")
                if not cplans:
                    st.warning("Bu sepeti karşılayan geçerli plan yok.")
                for i, p in enumerate(cplans[:3]):
                    st.markdown(
                        f'<div class="card"><p><b>#{i + 1} — {p.warehouses_used}</b> ({p.source}) | '
                        f"Gönderi: {p.shipments} | Toplam: <b>{p.total_cost:.1f}</b> "
                        f"(rota {p.route_cost:.1f} + split {p.split_cost:.1f} + stok riski {p.inventory_risk:.1f})</p></div>",
                        unsafe_allow_html=True,
                    )
                if execute_mode:
                    st.markdown("**Execute (önizleme kopyası) — sipariş sonrası stok:**")
                    rows_e = []
                    for r in cpartial:
                        rows_e.append({"Depo": r["warehouse_id"], "Sınıf": r["classification"],
                                       "Sonrası stok": " | ".join(f"{k}: {v}" for k, v in r["stock_after"].items())})
                    st.dataframe(pd.DataFrame(rows_e), use_container_width=True, hide_index=True)
                st.markdown(
                    '<div class="card"><p>Not: Bu analiz <b>önizlemedir</b>; simülasyonun ana stoğu '
                    "tüketilmedi (Preview). Execute yalnızca kopya üzerinde hesap yapar.</p></div>",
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
            candidates.append({"Depo": w.warehouse_id, "Ad": w.name, "Rol": w.type,
                               "Stok": stock, "Mesafe (km)": round(km, 1), "Tahmini maliyet": round(cost, 1),
                               "Kritik Stok": "EVET" if critical else "-",
                               "Mesafe Kapısı": "KAPALI" if gated else ("-" if not critical else "açık")})
        cand_df = pd.DataFrame(candidates).sort_values("Tahmini maliyet")
        st.markdown(f"### SKU-{sku} için {qty} adet: stok bulunan {len(candidates)} depo")
        if not candidates:
            st.warning("Bu miktarı karşılayan depo bulunamadı.")
        else:
            nearest = min(cand_df["Mesafe (km)"])
            cheapest_depo = cand_df.iloc[0]
            nearest_depo = cand_df[cand_df["Mesafe (km)"] == nearest].iloc[0]
            st.dataframe(cand_df, use_container_width=True, hide_index=True)
            insight = (
                f"En yakın depo <b>{nearest_depo['Depo']}</b> ({nearest_depo['Mesafe (km)']} km, "
                f"maliyet {nearest_depo['Tahmini maliyet']}) iken en ucuz depo "
                f"<b>{cheapest_depo['Depo']}</b> ({cheapest_depo['Mesafe (km)']} km, "
                f"maliyet {cheapest_depo['Tahmini maliyet']})."
            )
            st.markdown(
                '<div class="explain"><b>İçgörü:</b> ' + insight + "</div>",
                unsafe_allow_html=True,
            )
            m = inventory_sku_map(dataset.warehouses, lambda wid, s: inv.get(wid, s), sku)
            add_legend(m, [("Büyük mavi = bol stok", "#1F618D"), ("Küçük mavi = az stok", "#AED6F1"), ("Gri = stok yok", "#95A5A6")])
            st_folium(m, width="100%", height=460)
            gated_rows = [c for c in candidates if c["Mesafe Kapısı"] == "KAPALI"]
            if gated_rows:
                st.markdown(
                    '<div class="explain"><b>Kritik stok kapısı:</b> '
                    f"{len(gated_rows)} depo eşik altı stokta ve bu bölgeye yarıçap dışında kaldığı için "
                    "optimizer bu siparişte o depolardan gönderim yapamaz (açık alternatif varsa). "
                    "Depolar: " + ", ".join(c["Depo"] for c in gated_rows) + ".</div>",
                    unsafe_allow_html=True,
                )

    # ===================================================================
    with t4:
        st.subheader("Analizler — Strateji Karşılaştırması")
        metrics_df = pd.DataFrame([m.as_dict() for m in comparison.metrics.values()])
        display = metrics_df.rename(
            columns={
                "strategy": "Strateji", "fulfillment_rate": "Karşılama (%)", "split_rate": "Parçalanma (%)",
                "average_warehouses_per_order": "Ort. depo/sipariş", "average_distance_km": "Ort. mesafe (km)",
                "average_cost_per_order": "Ort. maliyet/sipariş", "total_estimated_cost": "Toplam maliyet",
                "unfulfilled_order_count": "Karşılanamayan", "average_split_order_cost": "Maliyet (parçalı)",
                "average_nonsplit_order_cost": "Maliyet (tek parça)",
                "average_scarcity_cost": "Ort. stok riski", "average_sla_cost": "Ort. SLA cezası",
                "average_kargo_cost": "Ort. kargo maliyeti", "average_holding_cost": "Ort. stok taşıma",
            }
        ).replace({"NearestAvailable": "En Yakın Depo", "Greedy": "Açgözlü", "Optimizer": "Optimizasyon"})
        display["Karşılama (%)"] = (display["Karşılama (%)"] * 100).round(2)
        display["Parçalanma (%)"] = (display["Parçalanma (%)"] * 100).round(2)
        st.dataframe(display, use_container_width=True, hide_index=True)

        opt_m = metrics_df[metrics_df["strategy"] == "Optimizer"].iloc[0]
        near_m = metrics_df[metrics_df["strategy"] == "NearestAvailable"].iloc[0]
        st.markdown(
            f'<div class="explain"><b>Sonuç:</b> Optimizasyon parçalanmayı '
            f"%{ (near_m['split_rate'] - opt_m['split_rate']) / near_m['split_rate'] * 100:.1f} azalttı, "
            f"maliyeti %{ (near_m['average_cost_per_order'] - opt_m['average_cost_per_order']) / near_m['average_cost_per_order'] * 100:.1f} düşürdü, "
            f"mesafeyi %{ (near_m['average_distance_km'] - opt_m['average_distance_km']) / near_m['average_distance_km'] * 100:.1f} kısalttı.</div>",
            unsafe_allow_html=True,
        )

        st.markdown("### Karar Su Şelalesi (waterfall) — örnek sipariş")
        wf_ids = order_ids[:200]
        wf_sel = st.selectbox("Su şelalesi için sipariş", wf_ids, index=5)
        wf = order_explanation(wf_sel)
        wf_ex = wf["explanation"]
        near_bd = wf_ex.nearest_breakdown
        opt_bd = wf_ex.breakdown
        comps = [
            ("Gönderim çıkış + paketleme", near_bd.dispatch + near_bd.packaging, opt_bd.dispatch + opt_bd.packaging),
            ("Mesafe", near_bd.distance, opt_bd.distance),
            ("Sürücü/süre", near_bd.time, opt_bd.time),
            ("Toplama", near_bd.picking, opt_bd.picking),
            ("Toll", near_bd.toll, opt_bd.toll),
            ("Parçalama", near_bd.split, opt_bd.split),
            ("Stok kıtlığı riski", near_bd.scarcity, opt_bd.scarcity),
            ("SLA", near_bd.sla, opt_bd.sla),
        ]
        fig, ax = plt.subplots(figsize=(9, 4))
        labels = [c[0] for c in comps]
        x = range(len(labels))
        ax.bar(x, [c[2] for c in comps], width=0.4, label="Optimizer", color=COLORS["Optimizer"])
        ax.bar([i + 0.4 for i in x], [c[1] for c in comps], width=0.4, label="En Yakın Depo", color=COLORS["NearestAvailable"])
        ax.set_xticks([i + 0.2 for i in x])
        ax.set_xticklabels(labels, rotation=20, fontsize=8)
        ax.set_ylabel("sim. birimi")
        ax.legend(fontsize=8)
        ax.grid(axis="y", alpha=0.3)
        st.pyplot(fig)

        scenario_csv = PROJECT_ROOT / "data" / "outputs" / "scenario_comparison.csv"
        if scenario_csv.exists():
            st.markdown("### Senaryo karşılaştırması")
            st.dataframe(pd.read_csv(scenario_csv, encoding="utf-8-sig"), use_container_width=True, hide_index=True)

    # ===================================================================
    with t5:
        st.subheader("Split Analizi — Parçalanmanın Maliyeti")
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
        near_split = int((o_df[o_df["strategy"] == "NearestAvailable"]["warehouse_count"] > 1).sum())
        opt_split = int((o_df[o_df["strategy"] == "Optimizer"]["warehouse_count"] > 1).sum())
        avoided = near_split - opt_split
        extra_packages = 0
        piv = o_df.pivot_table(index="order_id", columns="strategy", values="warehouse_count")
        piv = piv[["NearestAvailable", "Optimizer"]].dropna()
        extra_packages = int((piv["NearestAvailable"] - piv["Optimizer"]).clip(lower=0).sum())
        pkg_cost = float(config.get("cost.packaging_cost_per_shipment", 5.0)) + float(config.get("cost.dispatch_cost", 10.0))
        c1, c2, c3, c4 = st.columns(4)
        for col, (num, label) in zip(
            [c1, c2, c3, c4],
            [
                (f"{near_split:,}", "Split sipariş — En Yakın Depo"),
                (f"{opt_split:,}", "Split sipariş — Optimizer"),
                (f"{avoided:,}", "Önlenen split sipariş"),
                (f"{extra_packages * pkg_cost:,.0f}", "Önlenen paket/gönderim maliyeti"),
            ],
        ):
            col.markdown(f'<div class="card"><div class="kpi-num">{num}</div><div class="kpi-label">{label}</div></div>', unsafe_allow_html=True)
        st.markdown(
            '<div class="card"><p><b>Okuma:</b> Projenin ana hipotezi bu ekrandadır. '
            "Sipariş parçalandığında her parça yeni bir gönderim + paketleme maliyeti üretir. "
            "Optimizer, parçalanmayı birleştirerek bu maliyetleri önler. "
            "Yukarıdaki rakamlar simülasyon varsayımıyla hesaplanmıştır.</p></div>",
            unsafe_allow_html=True,
        )
        st.markdown("### Bölge bazında parçalanma (En Yakın Depo)")
        cust_map = {o.order_id: dataset.customer_by_id()[o.customer_id].region for o in dataset.orders}
        piv2 = piv.reset_index()
        piv2["Bölge"] = piv2["order_id"].map(cust_map)
        region_rows = []
        for region, grp in piv2.groupby("Bölge"):
            region_rows.append({
                "Bölge": region, "Sipariş": len(grp),
                "Nearest parçalanma (%)": round((grp["NearestAvailable"] > 1).mean() * 100, 1),
                "Optimizer parçalanma (%)": round((grp["Optimizer"] > 1).mean() * 100, 1),
            })
        st.dataframe(pd.DataFrame(region_rows).sort_values("Nearest parçalanma (%)", ascending=False), use_container_width=True, hide_index=True)

    # ===================================================================
    with t6:
        st.subheader("Rota Ekonomisi — Hızlı mı, Ücretsiz mi?")
        st.markdown(
            '<div class="card"><p>Her aday depo için iki rota profili karşılaştırılır: '
            "<b>FASTEST</b> (ücretli yol dahil, kısa süre) ve <b>NO_TOLL</b> (ücretli yoldan kaçınır). "
            "Gerçek karayolu verisi (Google API anahtarı) yoksa sistem tahmini değerlerle çalışır "
            
"ve toll = 0 gösterir; veri kaynağı her satırda etiketlenir.</p></div>",
            unsafe_allow_html=True,
        )
        rt_orders = [o.order_id for o in dataset.orders[:500]]
        rt_sel = st.selectbox("Sipariş", rt_orders, index=10)
        rt_order = next(o for o in dataset.orders if o.order_id == rt_sel)
        rt_customer = dataset.customer_by_id()[rt_order.customer_id]
        ranked = sorted(dataset.warehouses, key=lambda w: haversine_km(rt_customer.latitude, rt_customer.longitude, w.latitude, w.longitude))[:5]
        cost_model = CostModel(config)
        provider = HaversineRouteProvider()
        rows = []
        for w in ranked:
            fast = provider.get_route(rt_customer.location, w.location, "FASTEST")
            free = provider.get_route(rt_customer.location, w.location, "NO_TOLL")
            rows.append({
                "Depo": w.warehouse_id,
                "FASTEST km": round(fast.distance_km, 1),
                "FASTEST süre (dk)": round((fast.duration_seconds or 0) / 60),
                "FASTEST toll": fast.toll_cost if fast.toll_cost is not None else "Bilinmiyor",
                "FASTEST maliyet": round(cost_model.shipment_cost(fast.distance_km, 1, (fast.duration_seconds or 0) / 60, fast.toll_cost), 1),
                "NO_TOLL km": round(free.distance_km, 1),
                "NO_TOLL süre (dk)": round((free.duration_seconds or 0) / 60),
                "NO_TOLL toll": free.toll_cost if free.toll_cost is not None else "Bilinmiyor",
                "NO_TOLL maliyet": round(cost_model.shipment_cost(free.distance_km, 1, (free.duration_seconds or 0) / 60, free.toll_cost), 1),
                "Veri kaynağı": "HAVERSINE" if not GoogleRoutesProvider.configured() else "GOOGLE_ROUTES",
            })
        st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)
        if not (GoogleRoutesProvider.configured() or OpenRouteServiceRouteProvider.configured()):
            st.warning("Routing API anahtarı tanımlı değil — rota değerleri kuş uçuşu (Haversine) "
                       "tahminidir; toll bilgisi bilinmiyor. OPENROUTESERVICE_API_KEY veya "
                       "GOOGLE_MAPS_API_KEY tanımlarsanız gerçek karayolu mesafe/süre/toll gösterilir.")

        # Üst yönetici özeti (spec 32)
        st.markdown("### Seçili sipariş — rota ekonomisi özeti")
        re_order = st.selectbox("Sipariş", [o.order_id for o in dataset.orders[:500]], index=10, key="route_econ_order")
        re_o = next(o for o in dataset.orders if o.order_id == re_order)
        re_cust = dataset.customer_by_id()[re_o.customer_id]
        re_analysis = order_plan_analysis(re_order)
        if re_analysis["plans"]:
            re_best = re_analysis["plans"][0]
            re_wid = re_best.warehouses_used[0]
            re_ctx = re_analysis["ctx"]
            re_km = re_ctx.distance_km(re_wid, re_cust)
            re_dur = re_ctx.duration_minutes(re_wid)
            re_provider = HaversineRouteProvider()
            re_fast = re_provider.get_route(re_cust.location, re_ctx.warehouse_by_id(re_wid).location, RouteProfile.FASTEST.value)
            re_free = re_provider.get_route(re_cust.location, re_ctx.warehouse_by_id(re_wid).location, RouteProfile.NO_HIGHWAY_NO_TOLL.value)
            cost_model = CostModel(config)
            re_fast_cost = cost_model.shipment_cost(re_fast.distance_km, 1, (re_fast.duration_seconds or 0) / 60, re_fast.toll_cost)
            re_free_cost = cost_model.shipment_cost(re_free.distance_km, 1, (re_free.duration_seconds or 0) / 60, re_free.toll_cost)
            re_kalemler = [(re_ctx.products[i.sku], i.quantity) for i in re_o.items if re_ctx.products.get(i.sku) is not None]
            carrier_line = ""
            if re_kalemler:
                from src.shipping.carrier_service import CarrierService

                carrier = CarrierService(config).assign_for_shipment(re_kalemler)
                if carrier:
                    carrier_line = (f"<p><b>Kargo:</b> {carrier.atana_kargo} — desi {carrier.hesaplanan_desi} — "
                                    f"{carrier.toplam_maliyet:.2f} TL — {carrier.teslimat_taahhudu} "
                                    f"(kaynak: {carrier.kaynak})</p>")
                else:
                    carrier_line = "<p><b>Kargo:</b> Kategori kargo tarifesine eşlenmedi — kargo maliyeti hesaba katılmadı</p>"
            st.markdown(
                f'<div class="card"><h4>Önerilen depo: {re_wid}</h4>'
                f"<p><b>Varsayılan rota (ücretsiz, otobansız):</b> {re_free.distance_km:.1f} km / "
                f"{(re_free.duration_seconds or 0) / 60:.0f} dk — maliyet {re_free_cost:.1f}</p>"
                f"<p><b>Hızlı alternatif (ücretli olabilir):</b> {re_fast.distance_km:.1f} km / "
                f"{(re_fast.duration_seconds or 0) / 60:.0f} dk — maliyet {re_fast_cost:.1f}</p>"
                f"<p><b>Maliyet farkı:</b> {re_free_cost - re_fast_cost:+.1f} | "
                f"<b>Zaman farkı:</b> {((re_free.duration_seconds or 0) - (re_fast.duration_seconds or 0)) / 60:+.0f} dk</p>"
                f"{carrier_line}"
                f"<p>Veri kaynağı: {'OPENROUTESERVICE' if OpenRouteServiceRouteProvider.configured() else ('GOOGLE_ROUTES' if GoogleRoutesProvider.configured() else 'HAVERSINE tahmini')}</p></div>",
                unsafe_allow_html=True,
            )

    # ===================================================================
    with t7:
        st.subheader("Ne Olurdu Testi — Parametre Duyarlılık Analizi")
        st.markdown(
            """<div class="card"><p>Kaydırıcılar simülasyon varsayımlarını değiştirir;
            "Testi Çalıştır" yeni ayarlarla küçük bir simülasyon koşar ve taban sonuçla
            karşılaştırır. Bu, akademik olarak sensitivity analysis'tir: bir parametre
            değişince kararlar nasıl değişiyor?</p></div>""",
            unsafe_allow_html=True,
        )
        col1, col2 = st.columns(2)
        with col1:
            st.markdown("**Maliyet Ayarları**")
            c_km = st.slider("Km ücreti", 0.0, 5.0, float(config.get("cost.cost_per_km", 1.2)), 0.1)
            c_fixed = st.slider("Gönderim çıkış (dispatch)", 0.0, 50.0, float(config.get("cost.dispatch_cost", 10.0)), 1.0)
            c_split = st.slider("Parçalama cezası", 0.0, 100.0, float(config.get("cost.split_penalty", 15.0)), 1.0)
            c_pack = st.slider("Paketleme", 0.0, 50.0, float(config.get("cost.packaging_cost_per_shipment", 5.0)), 1.0)
            c_driver = st.slider("Sürücü saatlik ücreti", 0.0, 300.0, float(config.get("cost.driver_cost_per_hour", 120.0)), 10.0)
        with col2:
            st.markdown("**Stok ve Risk Ayarları**")
            c_scarcity = st.slider("Stok kıtlığı ceza ağırlığı", 0.0, 300.0, float(config.get("inventory.scarcity_penalty_weight", 60.0)), 10.0)
            c_safety = st.slider("Safety stock oranı (%)", 0.0, 0.5, float(config.get("inventory.safety_stock_percent", 0.15)), 0.05)
            c_carrier = st.slider("Kargo tarife çarpanı", 0.5, 3.0, float(config.get("shipping.tariff_multiplier", 1.0)), 0.1,
                                  help="SENTETİK duyarlılık: tüm kargo firması fiyatlarını çarpar (ör. MNG pahalılaşırsa sistem Yurtiçi'ne kayar mı?)")
            so_a = st.slider("A ürünü stok yokluğu", 0.0, 0.5, float(config.get("inventory.stockout_probability.A", 0.05)), 0.01)
            so_b = st.slider("B ürünü stok yokluğu", 0.0, 0.6, float(config.get("inventory.stockout_probability.B", 0.15)), 0.01)
            so_c = st.slider("C ürünü stok yokluğu", 0.0, 0.7, float(config.get("inventory.stockout_probability.C", 0.35)), 0.01)
        n_orders = st.slider("Test sipariş sayısı", 200, 2000, 600, 100)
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
                    "Strateji": STRATEGY_TR[name],
                    "Taban parçalanma (%)": round(b["split_rate"] * 100, 2),
                    "Test parçalanma (%)": round(s["split_rate"] * 100, 2),
                    "Taban maliyet/sipariş": round(b["average_cost_per_order"], 2),
                    "Test maliyet/sipariş": round(s["average_cost_per_order"], 2),
                    "Test karşılama (%)": round(s["fulfillment_rate"] * 100, 2),
                })
            st.markdown("### Taban vs Test")
            st.dataframe(pd.DataFrame(rows_w), use_container_width=True, hide_index=True)
            b_o = base[base["strategy"] == "Optimizer"].iloc[0]
            s_o = scenario[scenario["strategy"] == "Optimizer"].iloc[0]
            st.markdown(
                f'<div class="explain"><b>Yorum:</b> Parçalanma '
                f"{s_o['split_rate'] - b_o['split_rate']:+.2f} puan, maliyet/sipariş "
                f"{s_o['average_cost_per_order'] - b_o['average_cost_per_order']:+.2f} birim değişti. "
                "Negatif = iyileşme, pozitif = kötüleşme.</div>",
                unsafe_allow_html=True,
            )

    # ===================================================================
    with t8:
        st.subheader("Sık Sorulan Sorular ve Metodoloji")
        faqs = [
            ("Parçalanma oranı nedir, neden önemli?",
             "Sipariş birden fazla depodan geliyorsa parçalanmıştır; her parça ayrı gönderim ve "
             "paketleme maliyeti demektir. Azaltmak = daha az maliyet."),
            ("Neden bazı siparişler karşılanamıyor?",
             "Varsayımsal stok yokluğu (A %5, B %15, C %35) nedeniyle ürün hiçbir depoda yoksa "
             "sipariş karşılanamaz. 7. sekmeden olasılıkları 0'a çekerek karşılama %100'e yaklaşır."),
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