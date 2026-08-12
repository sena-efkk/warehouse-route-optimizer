"""Özdilek Lojistik Simülasyonu - Strateji Karşılaştırma ve Karar Destek Ekranı.

Bu arayüz simülasyon sonuçlarını sunar. Tüm veriler SENTETİK varsayımlardır;
gerçek Özdilek satış/stok/maliyet verisi değildir.

Çalıştırma:  streamlit run dashboard/app.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import folium
import pandas as pd
import streamlit as st

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from streamlit_folium import st_folium

from src.config.config import load_config
from src.data_generation.pipeline import generate_dataset
from src.distance.haversine import HaversineDistanceProvider
from src.metrics.calculator import compute_metrics
from src.routing.google_routes import GoogleRoutesProvider
from src.routing.service import HybridDistanceAdapter, RoutingService
from src.simulation.comparison import run_comparison
from src.sourcing.greedy_sourcing import GreedyStrategy
from src.sourcing.nearest_warehouse import NearestAvailableStrategy
from src.sourcing.optimization_sourcing import OptimizationStrategy
from src.visualization.maps import (
    add_legend,
    inventory_sku_map,
    order_shipment_map,
    split_hotspot_map,
    warehouse_network_map,
)

# ---------------------------------------------------------------------------
# Görsel kimlik
# ---------------------------------------------------------------------------
OZDILEK_RED = "#C8102E"
NAVY = "#1B2A41"
BG = "#F6F7F9"

COLORS = {"NearestAvailable": "#C0392B", "Greedy": "#E67E22", "Optimizer": "#1E8449"}
STRATEGY_TR = {"NearestAvailable": "En Yakın Depo", "Greedy": "Açgözlü (Öncelikli Birleştirme)", "Optimizer": "Matematiksel Optimizasyon"}

st.set_page_config(
    page_title="Özdilek Lojistik Simülasyonu",
    layout="wide",
    initial_sidebar_state="collapsed",
)

st.markdown(
    f"""
    <style>
    .stApp {{ background: {BG}; }}
    .app-header {{
        background: linear-gradient(90deg, {NAVY} 0%, {OZDILEK_RED} 100%);
        color: white; padding: 22px 28px; border-radius: 14px; margin-bottom: 14px;
    }}
    .app-header h1 {{ color: white; font-size: 26px; margin: 0; font-family: 'Segoe UI', Arial; }}
    .app-header p {{ color: rgba(255,255,255,0.9); margin: 4px 0 0 0; font-size: 13px; }}
    .chip {{
        display:inline-block; background: rgba(255,255,255,0.16); color: white;
        border-radius: 999px; padding: 3px 12px; margin: 6px 6px 0 0;
        font-size: 12px; font-family: 'Segoe UI', Arial;
    }}
    .card {{
        background: white; border: 1px solid #e3e6ea; border-radius: 12px;
        padding: 14px 18px; margin: 6px 0 14px 0; box-shadow: 0 1px 3px rgba(0,0,0,0.06);
        font-family: 'Segoe UI', Arial;
    }}
    .card h4 {{ margin: 0 0 6px 0; color: {NAVY}; font-size: 15px; }}
    .card p {{ margin: 2px 0; color: #333; font-size: 13px; }}
    .strategy-card {{ border-left: 6px solid; border-radius: 10px; }}
    .kpi {{ font-size: 26px; font-weight: 700; color: {NAVY}; }}
    .kpi-label {{ font-size: 12px; color: #5b6472; }}
    .explain {{
        background: #FFF8E1; border-left: 4px solid #F1C40F; border-radius: 8px;
        padding: 10px 14px; margin: 8px 0; font-size: 13px; color: #4a3f10;
        font-family: 'Segoe UI', Arial;
    }}
    .notice {{
        background: #FDECEC; border: 1px solid #F5B7B1; border-radius: 8px;
        padding: 8px 14px; font-size: 12px; color: #7B241C; margin-bottom: 10px;
    }}
    .legend-row {{ display:flex; align-items:center; gap:8px; margin:3px 0; font-size:12px; }}
    .swatch {{ width:14px; height:14px; border-radius:3px; display:inline-block; border:1px solid #999; }}
    </style>
    """,
    unsafe_allow_html=True,
)

st.markdown(
    f"""
    <div class="app-header">
        <h1>Özdilek Lojistik Simülasyonu</h1>
        <p>Depo Seçimi ve Sipariş Parçalama — Strateji Karşılaştırma ve Karar Destek Ekranı</p>
        <span class="chip">SENTETİK VERİ</span>
        <span class="chip">GERÇEK VERİ DEĞİLDİR</span>
    </div>
    """,
    unsafe_allow_html=True,
)
st.markdown(
    '<div class="notice">Uyarı: Bu ekrandaki tüm rakamlar simülasyon varsayımıdır. '
    "Özdilek'in gerçek satış, stok veya maliyet verisini temsil etmez. "
    "Gerçek veri geldiğinde aynı ekran gerçek rakamlarla çalışmaya devam eder.</div>",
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
        adapter = HybridDistanceAdapter(
            service, candidate_count=int(config.get("routing.candidate_warehouse_count", 5))
        )
        dataset = get_dataset()
        return adapter, lambda order, customer: adapter.build_order_info(order, customer, dataset.warehouses)
    return HaversineDistanceProvider(), None


@st.cache_data
def get_strategies():
    config = get_config()
    return [
        NearestAvailableStrategy(),
        GreedyStrategy(),
        OptimizationStrategy(mode=config.get("optimization.mode", "weighted")),
    ]


def _load_outputs() -> dict | None:
    """Önce data/outputs'taki CSV dosyalarını kullan (hızlı açılış)."""
    out = PROJECT_ROOT / "data" / "outputs"
    metrics_path = out / "strategy_metrics.csv"
    orders_path = out / "order_results.csv"
    shipments_path = out / "shipment_assignments.csv"
    if not (metrics_path.exists() and orders_path.exists() and shipments_path.exists()):
        return None
    try:
        metrics_df = pd.read_csv(metrics_path, encoding="utf-8-sig")
        order_df = pd.read_csv(orders_path, encoding="utf-8-sig")
        ship_df = pd.read_csv(shipments_path, encoding="utf-8-sig")
        return {"metrics_df": metrics_df, "order_df": order_df, "ship_df": ship_df}
    except Exception:
        return None


@st.cache_data(show_spinner="Simülasyon hazırlanıyor (ilk açılışta 2-3 dakika sürebilir)...")
def baseline_results():
    cached = _load_outputs()
    if cached is not None:
        return cached

    config = get_config()
    dataset = get_dataset()
    dp, builder = get_distance_chain()
    comparison = run_comparison(
        config, dataset.warehouses, dataset.customers, dataset.orders,
        dataset.inventory_state(), get_strategies(), dp, routing_builder=builder,
    )
    metrics_df = pd.DataFrame([m.as_dict() for m in comparison.metrics.values()])
    rows, ship_rows = [], []
    for name, results in comparison.order_results.items():
        for r in results:
            rows.append({
                "order_id": r.order_id, "strategy": name,
                "warehouse_count": r.warehouse_count,
                "total_distance_km": round(r.total_distance, 3),
                "estimated_cost": r.estimated_cost,
                "fulfilled": int(r.fulfilled),
                "unfulfilled_units": sum(i.quantity for i in r.unfulfilled_items),
            })
            for a in r.assignments:
                for item in a.items:
                    ship_rows.append({
                        "order_id": r.order_id, "strategy": name,
                        "warehouse_id": a.warehouse_id, "sku": item.sku,
                        "quantity": item.quantity,
                        "distance_km": round(a.distance_km, 3),
                        "estimated_cost": round(a.estimated_cost, 2),
                    })
    return {
        "metrics_df": metrics_df,
        "order_df": pd.DataFrame(rows),
        "ship_df": pd.DataFrame(ship_rows),
    }


def run_quick_scenario(overrides: dict, order_count: int) -> pd.DataFrame:
    base = get_config()
    cfg = base.with_overrides({**overrides, "orders": {"order_count": order_count}})
    dataset = generate_dataset(cfg)
    dp, _ = get_distance_chain()
    comparison = run_comparison(
        cfg, dataset.warehouses, dataset.customers, dataset.orders,
        dataset.inventory_state(), get_strategies(), dp,
    )
    return pd.DataFrame([m.as_dict() for m in comparison.metrics.values()])


def strategy_legend() -> str:
    return (
        '<div class="legend-row"><span class="swatch" style="background:#C0392B"></span>'
        "En Yakın Depo (Nearest) - naive yaklaşım, çok parçalı gönderi</div>"
        '<div class="legend-row"><span class="swatch" style="background:#E67E22"></span>'
        "Açgözlü Birleştirme (Greedy) - önce en çok ürünü karşılayan depo</div>"
        '<div class="legend-row"><span class="swatch" style="background:#1E8449"></span>'
        "Matematiksel Optimizasyon - maliyeti gerçekten en aza indiren karar</div>"
    )


# ---------------------------------------------------------------------------
# Uygulama
# ---------------------------------------------------------------------------
def main() -> None:
    config = get_config()
    dataset = get_dataset()
    warehouse_by_id = {w.warehouse_id: w for w in dataset.warehouses}

    tab1, tab2, tab3, tab4, tab5, tab6 = st.tabs(
        [
            "1. Depo Ağı",
            "2. Sipariş Kaynaklandırma",
            "3. Analizler",
            "4. Stok Zekâsı",
            "5. Ne Olurdu Testi",
            "6. Sık Sorulan Sorular",
        ]
    )

    # =======================================================================
    # SEKME 1 — DEPO AĞI
    # =======================================================================
    with tab1:
        st.subheader("Depo Ağı — Genel Bakış")
        st.markdown(
            '<div class="card"><p>Haritada Özdilek\'in 26 deposu görünüyor. '
            "Haritadaki noktalara tıklayarak depo adını ve rolünü görebilirsiniz.</p></div>",
            unsafe_allow_html=True,
        )
        m = warehouse_network_map(dataset.warehouses)
        add_legend(
            m,
            [
                ("HUB — e-ticaret ana dağıtım deposu (geniş stok)", "#8B0000"),
                ("SATELLITE — mağaza deposu (müşteriye yakın, sınırlı stok)", "#1F618D"),
            ],
        )
        st_folium(m, width="100%", height=520)
        st.markdown(
            '<div class="card"><h4>Depo rolleri ne anlama gelir?</h4>'
            "<p><b>HUB</b> (3 adet): İnegöl, Osmangazi ve Yalova. Ürün yelpazesi geniştir, "
            "çok satan ve az satan ürünlerin neredeyse tamamı burada bulunur.</p>"
            "<p><b>SATELLITE</b> (23 adet): AVM ve mağaza depoları. Müşteriye yakındır "
            "(düşük mesafe, düşük kargo ücreti) ama yalnızca çok satan ürünleri taşır.</p>"
            "<p><b>Neden önemli?</b> Siparişlerin büyük kısmı mağaza depolarına yakın "
            "bölgelerden gelir; ama sepetin tamamı orada yoksa sistem ikinci bir depodan "
            "tamamlamak zorunda kalır — bu, projenin araştırma konusu olan "
            "\"sipariş parçalama\" problemidir.</p></div>",
            unsafe_allow_html=True,
        )
        role_counts = pd.DataFrame(
            [
                {"Depo": w.warehouse_id, "Adı": w.name, "Rol": "HUB (ana dağıtım)" if w.type == "HUB" else "SATELLITE (mağaza)",
                 "Enlem": round(w.latitude, 3), "Boylam": round(w.longitude, 3)}
                for w in dataset.warehouses
            ]
        )
        st.markdown("<h5>Depo listesi</h5>", unsafe_allow_html=True)
        st.dataframe(role_counts, use_container_width=True, hide_index=True)

    # =======================================================================
    # SEKME 2 — SİPARİŞ KAYNAKLANDIRMA (EN ÖNEMLİ)
    # =======================================================================
    with tab2:
        st.subheader("Sipariş Kaynaklandırma — Algoritmaların Kararı")
        st.markdown(
            '<div class="card"><p>Bu ekran projenin kalbidir. Bir sipariş seçin; '
            "aynı siparişin 3 farklı algoritma tarafından <b>hangi depo(lar)dan</b> "
            "karşılandığını, kaç gönderi oluştuğunu ve tahmini maliyeti görün. "
            "Amaç: <b>aynı sepeti daha az gönderiyle ve daha ucuz karşılamak</b>.</p></div>",
            unsafe_allow_html=True,
        )

        data = baseline_results()
        order_df = data["order_df"]
        ship_df = data["ship_df"]
        order_ids = order_df["order_id"].unique().tolist()
        selected = st.selectbox("Sipariş seçin", order_ids, index=100, help="Sepeti görüntülemek istediğiniz siparişi seçin")
        order = next(o for o in dataset.orders if o.order_id == selected)
        customer = dataset.customer_by_id()[order.customer_id]

        # Sepet paneli
        basket_lines = " | ".join(f"{i.sku} x{i.quantity}" for i in order.items)
        st.markdown(
            f'<div class="card"><h4>Seçilen sipariş: {selected}</h4>'
            f"<p><b>Müşteri bölgesi:</b> {customer.region} (müşteri {customer.customer_id})</p>"
            f"<p><b>Sepet:</b> {basket_lines}</p>"
            f"<p><b>Problem:</b> Bu ürünlerin hepsi aynı depoda stokta mı? "
            "Değilse hangi depo(lar)dan gönderelim?</p></div>",
            unsafe_allow_html=True,
        )

        # Üç strateji kartı
        st.markdown("### Algoritmaların kararları")
        st.markdown(strategy_legend(), unsafe_allow_html=True)
        cols = st.columns(3)
        for col, name in zip(cols, ["NearestAvailable", "Greedy", "Optimizer"]):
            row = order_df[(order_df["order_id"] == selected) & (order_df["strategy"] == name)].iloc[0]
            ship_part = ship_df[(ship_df["order_id"] == selected) & (ship_df["strategy"] == name)]
            color = COLORS[name]
            status = (
                "Karşılanamadı (stok yok)"
                if not row["fulfilled"]
                else "Karşılandı"
            )
            lines = []
            for wid, grp in ship_part.groupby("warehouse_id"):
                items = ", ".join(f"{r['sku']} x{r['quantity']}" for _, r in grp.iterrows())
                km = grp["distance_km"].iloc[0]
                cost = grp["estimated_cost"].iloc[0]
                lines.append(f"{wid} → {items} · {km:.1f} km · maliyet {cost:.1f}")
            body = "<br>".join(lines) if lines else "(gönderi yok)"
            why = {
                "NearestAvailable": "Her ürün için stoklu EN YAKIN depo seçildi. "
                "Karar birleştirme yapılmadığı için gönderi sayısı yüksek çıkabilir.",
                "Greedy": "Önce sepetin en büyük kısmını karşılayan depo seçildi, "
                "kalan için başka depo arandı. Parçalanmayı azaltmayı hedefler.",
                "Optimizer": "Maliyet formülü çözüldü: sabit gönderi ücreti + km ücreti "
                "+ parçalama cezası birlikte değerlendirilip EN UCUZ kombinasyon seçildi.",
            }[name]
            st.markdown(
                f'<div class="card strategy-card" style="border-left-color:{color};">'
                f"<h4>{STRATEGY_TR[name]}</h4>"
                f"<p>{body}</p>"
                f"<p><b>Sonuç:</b> {int(row['warehouse_count'])} gönderi · "
                f"{row['total_distance_km']:.1f} km · <b>maliyet {row['estimated_cost']:.1f}</b></p>"
                f"<p><b>Durum:</b> {status}</p>"
                f'<div class="explain"><b>Neden bu karar?</b> {why}</div>'
                f"</div>",
                unsafe_allow_html=True,
            )

        # Harita
        st.markdown("### Harita üzerinde karşılaştırma")
        strategy = st.radio(
            "Haritada gösterilecek algoritma",
            ["NearestAvailable", "Greedy", "Optimizer"],
            format_func=lambda n: STRATEGY_TR[n],
            horizontal=True,
        )
        row = order_df[(order_df["order_id"] == selected) & (order_df["strategy"] == strategy)].iloc[0]
        ship_part = ship_df[(ship_df["order_id"] == selected) & (ship_df["strategy"] == strategy)]
        assignments = []
        for wid, grp in ship_part.groupby("warehouse_id"):
            assignments.append(
                type(
                    "A",
                    (),
                    {
                        "warehouse_id": wid,
                        "items": [type("I", (), {"sku": r["sku"], "quantity": int(r["quantity"])})() for _, r in grp.iterrows()],
                        "distance_km": float(grp["distance_km"].iloc[0]),
                        "estimated_cost": float(grp["estimated_cost"].iloc[0]),
                    },
                )()
            )
        m = order_shipment_map(order, customer, assignments, dataset.warehouses, warehouse_by_id)
        add_legend(
            m,
            [
                ("Müşteri (siparişin gideceği nokta)", "#27AE60"),
                ("Seçilen depo (gönderi kaynağı)", "#C0392B"),
                ("Düz çizgi = kuş uçuşu mesafe (Haversine, gerçek yol değil)", "#95A5A6"),
            ],
        )
        st_folium(m, width="100%", height=500)
        st.markdown(
            '<div class="card"><h4>Bu ekran nasıl okunur?</h4>'
            "<p>1) Önce sepeti inceleyin: kaç ürün, kaçar adet, müşteri hangi bölgede.</p>"
            "<p>2) Soldaki 3 kart, aynı sipariş için 3 algoritmanın kararını gösterir. "
            "Gönderi sayısına ve maliyete bakın.</p>"
            "<p>3) Örneğin <b>En Yakın Depo</b> 2 gönderi üretirken <b>Optimizasyon</b> 1 gönderi "
            "üretiyorsa, optimizasyon birleştirme sayesinde daha ucuza mal oldu demektir.</p>"
            "<p>4) Haritada hangi depodan hangi müşteriye gidildiğini görün. "
            "Çizgiler kuş uçuşudur; gerçek yol mesafesi daha uzundur.</p></div>",
            unsafe_allow_html=True,
        )

    # =======================================================================
    # SEKME 3 — ANALİZLER
    # =======================================================================
    with tab3:
        st.subheader("Analizler — Strateji Karşılaştırma Tablosu")
        st.markdown(
            '<div class="card"><p>Simülasyon 5.000 siparişi 3 algoritmayla karşıladı. '
            "Aşağıdaki tablo, her algoritmanın tüm performans rakamlarını gösterir. "
            "Strateji renkleri: <span style=color:#C0392B>kırmızı = En Yakın Depo</span>, "
            '<span style=color:#E67E22>turuncu = Açgözlü</span>, '
            '<span style=color:#1E8449>yeşil = Optimizasyon</span>.</p></div>',
            unsafe_allow_html=True,
        )
        data = baseline_results()
        raw_metrics = data["metrics_df"]
        metrics_df = raw_metrics.replace({"NearestAvailable": "En Yakın Depo", "Greedy": "Açgözlü", "Optimizer": "Optimizasyon"})
        display = metrics_df.rename(
            columns={
                "strategy": "Strateji",
                "fulfillment_rate": "Karşılama Oranı (%)",
                "split_rate": "Parçalanma Oranı (%)",
                "average_warehouses_per_order": "Sipariş Başına Ort. Depo",
                "average_distance_km": "Ort. Mesafe (km)",
                "average_cost_per_order": "Ort. Maliyet / Sipariş",
                "total_estimated_cost": "Toplam Tahmini Maliyet",
                "single_warehouse_orders": "Tek Depolu Sipariş (adet)",
                "unfulfilled_order_count": "Karşılanamayan Sipariş (adet)",
                "average_split_order_cost": "Ort. Maliyet (parçalı sipariş)",
                "average_nonsplit_order_cost": "Ort. Maliyet (tek parça sipariş)",
            }
        )
        for col in ["Karşılama Oranı (%)", "Parçalanma Oranı (%)"]:
            display[col] = (display[col] * 100).round(2)
        display = display[
            ["Strateji", "Karşılama Oranı (%)", "Parçalanma Oranı (%)", "Sipariş Başına Ort. Depo",
             "Ort. Mesafe (km)", "Ort. Maliyet / Sipariş", "Toplam Tahmini Maliyet",
             "Tek Depolu Sipariş (adet)", "Karşılanamayan Sipariş (adet)",
             "Ort. Maliyet (parçalı sipariş)", "Ort. Maliyet (tek parça sipariş)"]
        ]
        st.dataframe(display, use_container_width=True, hide_index=True)

        # Otomatik yorum kutusu (orijinal strateji adlarıyla hesap)
        opt = raw_metrics[raw_metrics["strategy"] == "Optimizer"].iloc[0]
        near = raw_metrics[raw_metrics["strategy"] == "NearestAvailable"].iloc[0]
        split_imp = (near["split_rate"] - opt["split_rate"]) / near["split_rate"] * 100
        cost_imp = (near["average_cost_per_order"] - opt["average_cost_per_order"]) / near["average_cost_per_order"] * 100
        dist_imp = (near["average_distance_km"] - opt["average_distance_km"]) / near["average_distance_km"] * 100
        st.markdown(
            f'<div class="explain"><b>Sonuç ne anlatıyor?</b><br>'
            f"Optimizasyon, en yakın depo yaklaşımına göre sipariş parçalanmasını "
            f"<b>%{split_imp:.1f}</b> azalttı (yüzde {near['split_rate']*100:.1f} → "
            f"yüzde {opt['split_rate']*100:.1f}), sipariş başına maliyeti <b>%{cost_imp:.1f}</b> "
            f"düşürdü ({near['average_cost_per_order']:.1f} → {opt['average_cost_per_order']:.1f}) "
            f"ve ortalama gönderi mesafesini <b>%{dist_imp:.1f}</b> kısalttı. "
            "Yani daha az paket, daha kısa yol, daha düşük maliyet.</div>",
            unsafe_allow_html=True,
        )

        st.markdown("### Grafikler")
        st.markdown(strategy_legend(), unsafe_allow_html=True)
        chart_specs = [
            ("split_rate", "Parçalanma Oranı (%)", "Hangi algoritma siparişleri en az parçalıyor?"),
            ("average_cost_per_order", "Ortalama Maliyet / Sipariş", "Hangi algoritma en ucuz?"),
            ("average_warehouses_per_order", "Sipariş Başına Ort. Depo Sayısı", "1'e yakın = tek depodan karşılama"),
            ("average_distance_km", "Ortalama Mesafe (km)", "Düşük = daha az yol = daha hızlı teslimat"),
            ("fulfillment_rate", "Karşılama Oranı (%)", "Yüksek = daha az karşılanamayan sipariş"),
            ("total_estimated_cost", "Toplam Tahmini Maliyet", "5000 siparişin toplam maliyeti"),
        ]
        colg1, colg2 = st.columns(2)
        for i, (attr, label, caption) in enumerate(chart_specs):
            colg = colg1 if i % 2 == 0 else colg2
            colors = [COLORS["NearestAvailable"], COLORS["Greedy"], COLORS["Optimizer"]]
            vals = {row["strategy"]: row[attr] for _, row in metrics_df.iterrows()}
            chart_df = pd.DataFrame(
                {
                    "En Yakın Depo": [vals["En Yakın Depo"]],
                    "Açgözlü": [vals["Açgözlü"]],
                    "Optimizasyon": [vals["Optimizasyon"]],
                },
                index=[label],
            )
            with colg:
                st.markdown(f"**{label}**")
                st.caption(caption)
                st.bar_chart(chart_df, color=colors)

        scenario_csv = PROJECT_ROOT / "data" / "outputs" / "scenario_comparison.csv"
        if scenario_csv.exists():
            st.markdown("### Senaryo karşılaştırması (parametre değişiklikleri)")
            sc = pd.read_csv(scenario_csv, encoding="utf-8-sig")
            st.caption("6 senaryo: stok bolluğu, stok parçalanması, yüksek stok eksikliği, "
                       "güçlü birliktelik, pahalı parçalama, pahalı mesafe.")
            st.dataframe(sc, use_container_width=True, hide_index=True)

    # =======================================================================
    # SEKME 4 — STOK ZEKÂSI
    # =======================================================================
    with tab4:
        st.subheader("Stok Zekâsı — Ürün ve Bölge Analizleri")
        st.markdown(
            '<div class="card"><p>İki analiz aracı var: <b>(1)</b> seçtiğiniz ürünün hangi '
            "depolarda ne kadar stoğu olduğunu gösteren harita, <b>(2)</b> siparişlerin "
            "hangi bölgelerde en çok parçalandığını gösteren ısı haritası.</p></div>",
            unsafe_allow_html=True,
        )

        skus = [p.sku for p in dataset.products]
        sku = st.selectbox("Ürün seçin (SKU kodu)", skus, index=0)
        inv = dataset.inventory_state()
        lookup = lambda wid, s: inv.get(wid, s)
        m = inventory_sku_map(dataset.warehouses, lookup, sku)
        add_legend(
            m,
            [
                ("Mavi büyük nokta = yüksek stok", "#1F618D"),
                ("Mavi küçük nokta = az stok", "#AED6F1"),
                ("Gri küçük nokta = bu üründe stok yok", "#95A5A6"),
                ("Nokta büyüklüğü stok miktarıyla orantılıdır", "#FFFFFF"),
            ],
        )
        st_folium(m, width="100%", height=480)
        stock_table = pd.DataFrame(
            [
                {"Depo": w.warehouse_id, "Ad": w.name, "Rol": w.type, "Stok": inv.get(w.warehouse_id, sku)}
                for w in dataset.warehouses
            ]
        ).sort_values("Stok", ascending=False)
        st.markdown(
            f'<div class="card"><h4>Ürün {sku} — stok durumu</h4>'
            "<p>Nokta büyüklüğü stok miktarıdır. Müşterilerle aynı bölgedeki depolarda "
            "bu ürün yoksa, bu ürünü içeren siparişler parçalanır (ikinci bir depodan "
            "gönderim yapılır). Bu tabloya bakıp \"hangi depoya stok konulmalı\" "
            "fikri çıkarılabilir.</p></div>",
            unsafe_allow_html=True,
        )
        st.dataframe(stock_table, use_container_width=True, hide_index=True)

        st.markdown("### Sipariş parçalama yoğunluğu — bölge bazında")
        data = baseline_results()
        ship_df = data["ship_df"]
        order_df = data["order_df"]
        merge = order_df[order_df["strategy"] == "NearestAvailable"][["order_id", "warehouse_count"]]
        cust_df = pd.DataFrame(
            [{"order_id": o.order_id, "region": dataset.customer_by_id()[o.customer_id].region} for o in dataset.orders]
        )
        merged = merge.merge(cust_df, on="order_id")
        region_rows = []
        for region, grp in merged.groupby("region"):
            split_count = int((grp["warehouse_count"] > 1).sum())
            region_rows.append(
                {
                    "Bölge": region,
                    "Sipariş sayısı": len(grp),
                    "Parçalanan sipariş": split_count,
                    "Parçalanma Oranı (%)": round(split_count / len(grp) * 100, 1),
                }
            )
        region_df = pd.DataFrame(region_rows).sort_values("Parçalanma Oranı (%)", ascending=False)
        cfg_regions = {r["name"]: r for r in config.get("customers.regions", [])}
        hotspot_rows = []
        for _, r in region_df.iterrows():
            cfg = cfg_regions.get(r["Bölge"], {})
            hotspot_rows.append(
                {
                    "region": r["Bölge"],
                    "orders": int(r["Sipariş sayısı"]),
                    "split_rate": r["Parçalanma Oranı (%)"] / 100,
                    "center_lat": cfg.get("center_lat", 40.0),
                    "center_lon": cfg.get("center_lon", 29.0),
                }
            )
        m2 = split_hotspot_map([h for h in hotspot_rows if h["orders"] >= 10])
        add_legend(
            m2,
            [
                ("Pembe/sarı alan = parçalanma yoğunluğu yüksek bölge", "#F1C40F"),
                ("Nokta üstü mavi = düşük parçalanma", "#3498DB"),
                ("Turuncu nokta = orta parçalanma", "#E67E22"),
                ("Kırmızı nokta = yüksek parçalanma", "#C0392B"),
            ],
        )
        st_folium(m2, width="100%", height=460)
        st.markdown(
            '<div class="card"><h4>Bu harita ne söylüyor?</h4>'
            "<p>Depo ağı Bursa/İstanbul'da yoğunlaştığı için bu bölgelerdeki siparişler "
            "genellikle tek depodan karşılanır. Bölge merkezinden uzak bölgelerde "
            "(örn. Antalya, Aydın) sepetin yakındaki mağaza deposunda eksik kalması "
            "daha olasıdır, bu yüzden parçalanma oranı yükselir.</p>"
            "<p><b>Yönetim kararına çevirisi:</b> Parçalanmanın yüksek olduğu bölgeye "
            "yakın depolarda en çok birlikte satılan ürünlerin (co-purchase) stokları "
            "artırılırsa, gönderi sayısı ve maliyet düşer.</p></div>",
            unsafe_allow_html=True,
        )
        st.dataframe(region_df, use_container_width=True, hide_index=True)

    # =======================================================================
    # SEKME 5 — NE OLURDU TESTİ
    # =======================================================================
    with tab5:
        st.subheader("Ne Olurdu Testi — Parametre Değişikliği Deneyleri")
        st.markdown(
            """<div class="card"><p>Alttaki kaydırıcılar simülasyonun maliyet ve stok
            varsayımlarını değiştirir. <b>"Testi Çalıştır"</b> dediğinizde yeni ayarlarla
            küçük bir simülasyon koşar ve sonucu mevcut sonuçla (taban) karşılaştırır.
            Taban sonuç değişmez — bu sayede "parametre değişse ne olurdu?"
            sorusu güvenle cevaplanır.</p></div>""",
            unsafe_allow_html=True,
        )

        col1, col2 = st.columns(2)
        with col1:
            st.markdown("**Maliyet Ayarları**")
            st.markdown(
                """<div class="card"><p><b>Km ücreti:</b> gönderinin her kilometresi için
                eklenen maliyet. Artarsa, mesafe uzaklığı önem kazanır.</p>
                <p><b>Gönderi sabit ücreti:</b> her gönderi için, mesafeden bağımsız
                ödenen sabit ücret (paket açma, kargoya teslim...).</p>
                <p><b>Parçalama cezası:</b> sipariş 2+ depodan gelirse eklenen ceza.
                Yüksek olursa algoritma birleştirmeye daha çok önem verir.</p>
                <p>Birimler "simülasyon birimi"dir — Türk Lirası değildir.</p></div>""",
                unsafe_allow_html=True,
            )
            c_km = st.slider("Km ücreti", 0.0, 5.0, float(config.get("cost.cost_per_km", 1.2)), 0.1)
            c_fixed = st.slider("Gönderi sabit ücreti", 0.0, 80.0, float(config.get("cost.shipment_fixed_cost", 30.0)), 1.0)
            c_split = st.slider("Parçalama cezası", 0.0, 100.0, float(config.get("cost.split_penalty", 15.0)), 1.0)
        with col2:
            st.markdown("**Stok Ayarları**")
            st.markdown(
                """<div class="card"><p><b>Stok yokluğu olasılıkları:</b> bir ürünün hiçbir
                depoda bulunamama olasılığı. A = çok satan ürünler, B = orta satan,
                C = az satan (long-tail) ürünler.</p>
                <p>C için olasılık yüksek tutuldu çünkü az satan ürünler mağaza
                depolarında tutulmaz; bu da gerçekçilik içindir.</p>
                <p>Olasılıkları 0'a çekerseniz tüm siparişler karşılanır;
                yükseltirseniz karşılanamayan sipariş artar.</p></div>""",
                unsafe_allow_html=True,
            )
            so_a = st.slider("A ürünü stok yokluğu olasılığı", 0.0, 0.5, float(config.get("inventory.stockout_probability.A", 0.05)), 0.01)
            so_b = st.slider("B ürünü stok yokluğu olasılığı", 0.0, 0.6, float(config.get("inventory.stockout_probability.B", 0.15)), 0.01)
            so_c = st.slider("C ürünü stok yokluğu olasılığı", 0.0, 0.7, float(config.get("inventory.stockout_probability.C", 0.35)), 0.01)
        n_orders = st.slider("Test simülasyonundaki sipariş sayısı", 200, 2000, 600, 100,
                             help="Yüksek = daha güvenilir ama daha yavaş test")

        if st.button("Testi Çalıştır", type="primary"):
            with st.spinner("Test simülasyonu çalışıyor... (birkaç dakika sürebilir)"):
                scenario = run_quick_scenario(
                    {
                        "cost": {"cost_per_km": c_km, "shipment_fixed_cost": c_fixed, "split_penalty": c_split},
                        "inventory": {"stockout_probability": {"A": so_a, "B": so_b, "C": so_c}},
                    },
                    n_orders,
                )
            base = baseline_results()["metrics_df"]
            base_o = base[base["strategy"] == "Optimizer"].iloc[0]
            scen_o = scenario[scenario["strategy"] == "Optimizer"].iloc[0]
            rows_w = []
            for name in ["NearestAvailable", "Greedy", "Optimizer"]:
                b = base[base["strategy"] == name].iloc[0]
                s = scenario[scenario["strategy"] == name].iloc[0]
                rows_w.append(
                    {
                        "Strateji": STRATEGY_TR[name],
                        "Taban parçalanma (%)": round(b["split_rate"] * 100, 2),
                        "Test parçalanma (%)": round(s["split_rate"] * 100, 2),
                        "Fark (puan)": round((s["split_rate"] - b["split_rate"]) * 100, 2),
                        "Taban maliyet/sipariş": round(b["average_cost_per_order"], 2),
                        "Test maliyet/sipariş": round(s["average_cost_per_order"], 2),
                        "Maliyet farkı": round(s["average_cost_per_order"] - b["average_cost_per_order"], 2),
                        "Test karşılama (%)": round(s["fulfillment_rate"] * 100, 2),
                    }
                )
            st.markdown("### Taban (mevcut) vs Test (yeni ayarlar)")
            st.dataframe(pd.DataFrame(rows_w), use_container_width=True, hide_index=True)
            split_delta = (scen_o["split_rate"] - base_o["split_rate"]) * 100
            cost_delta = scen_o["average_cost_per_order"] - base_o["average_cost_per_order"]
            st.markdown(
                f'<div class="explain"><b>Yorum:</b> Yeni ayarlarda parçalanma oranı '
                f"{'+' if split_delta > 0 else ''}{split_delta:.1f} puan, sipariş başına maliyet "
                f"{'+' if cost_delta > 0 else ''}{cost_delta:.1f} birim değişti. "
                "Pozitif değer = kötüleşme, negatif = iyileşme.</div>",
                unsafe_allow_html=True,
            )

    # =======================================================================
    # SEKME 6 — SIK SORULAN SORULAR
    # =======================================================================
    with tab6:
        st.subheader("Sık Sorulan Sorular")
        faqs = [
            ("Parçalanma oranı nedir, neden bu kadar önemli?",
             "Bir sipariş birden fazla depodan gönderiliyorsa \"parçalanmış\" sayılır. "
             "Her parça ayrı gönderi ücreti ve paketleme maliyeti demektir. "
             "Parçalanmayı azaltmak = daha az gönderi = daha düşük maliyet."),
            ("Neden bazı siparişler karşılanamıyor (%6-7 civarı)?",
             "Varsayım gereği stok yokluğu olasılıkları var (A %5, B %15, C %35). "
             "Ürün hiçbir depoda bulunmuyorsa sipariş karşılanamaz. Bu bilinçli bir "
             "ayardır; 5. sekmeden 0'a çekerseniz karşılama %100'e yaklaşır."),
            ("Maliyet birimi nedir, TL mi?",
             "Hayır, \"simülasyon birimi\"dir. Gerçek kargo/desi tarifeleri gelene kadar "
             "göreceli karşılaştırma için kullanılır."),
            ("Haritalardaki çizgiler neden düz?",
             "Çizgiler kuş uçuşu (Haversine) mesafedir. Gerçek karayolu için Google "
             "Routes API anahtarı gerekir; anahtar olmadan sistem Haversine ile çalışır "
             "ve bu durumu etiketlerde belirtir."),
            ("Kabuk (dashboard) neden ilk açılışta yavaş?",
             "İlk açılışta 5.000 siparişlik simülasyon çalıştırılır (~2-3 dk) ve sonuç "
             "hafızaya alınır. Sonraki sekmeler anında açılır. Sonuçlar "
             "data/outputs klasörüne de yazılır; oradaki CSV dosyaları Excel/Power BI'da "
             "açılabilir."),
            ("Gerçek Özdilek verisiyle bu ekran nasıl çalışır?",
             "Veri yükleme katmanı zaten CSV okur (data/generated klasörü). Gerçek "
             "sipariş/stok CSV'leri aynı formatta çıkınca üretici kod yerine yükleme "
             "kodunu kullanmak yeterli — algoritmalar ve bu ekran değişmez."),
            ("Haritada hangi renk hangi depo tipini gösteriyor?",
             "Koyu kırmızı = HUB (e-ticaret ana dağıtım, geniş stok), "
             "mavi = SATELLITE (mağaza deposu, müşteriye yakın)."),
            ("Sonuçlar tek seferlik mi, güvenilir mi?",
             "Hayır; Monte Carlo çalışması 5 farklı rastgelelik anahtarı (seed) ile "
             "tekrarlandı ve sonuçların sapması küçük çıktı (örn. parçalanma ±%3). "
             "Yani sonuçlar dataset'e aşırı bağımlı değil (data/outputs/monte_carlo_summary.csv)."),
        ]
        for q, a in faqs:
            with st.expander(q):
                st.markdown(a)


if __name__ == "__main__":
    main()