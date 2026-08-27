"""Faz 0 - karakterizasyon (snapshot) testi: regresyon kilidi.

Amac: maliyet motoru, optimizer veya veri uretimindeki bir degisikligin
TOPLAM sonuclari fark etmeden kaydirmasini engellemek.

Bugune kadar boyle bir kilit yoktu: ornek olarak split_penalty semantigini
degistirmek 129 testin hicbirini kirmiyordu.

Snapshot KASITLI olarak degisebilir. Bir duzeltme veya iyilestirme sonrasi:
    python -m pytest tests/test_characterization.py --snapshot-update
komutuyla yenilenir; diff'i incelemek ve commit mesajinda GEREKCESINI yazmak
gerekir. Sessizce yenilemek testin tum degerini yok eder.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.config.config import load_config
from src.data_generation.pipeline import generate_dataset
from src.distance.haversine import HaversineDistanceProvider
from src.simulation.comparison import run_comparison
from src.sourcing.greedy_sourcing import GreedyStrategy
from src.sourcing.nearest_warehouse import NearestAvailableStrategy
from src.sourcing.optimization_sourcing import OptimizationStrategy

SNAPSHOT = Path(__file__).parent / "snapshots" / "baseline_metrics.json"

# Kucuk ama temsili: 200 siparis, 60 urun, 400 musteri, seed 42.
# Tam 5000'lik kosu CI icin fazla yavas; bu boyut regresyonu yakalamaya yeter.
OVERRIDES = {
    "orders": {"order_count": 200},
    "products": {"product_count": 60},
    "customers": {"customer_count": 400},
}

# Snapshot'ta karsilastirilan alanlar. Kayan noktali toplamlar icin bagil
# tolerans kullaniliyor (platform/BLAS farklari son basamagi oynatabilir).
TAM_ESLESME = [
    "total_orders",
    "fulfilled_orders",
    "single_warehouse_orders",
    "split_orders",
    "max_warehouses_per_order",
    "unfulfilled_order_count",
    "unfulfilled_item_count",
    "critical_gate_orders",
    "critical_fallback_orders",
]
YAKLASIK_ESLESME = [
    "fulfillment_rate",
    "split_rate",
    "average_warehouses_per_order",
    "average_distance_km",
    "total_distance_km",
    "average_cost_per_order",
    "total_estimated_cost",
    "average_scarcity_cost",
    "average_sla_cost",
    "average_holding_cost",
    "average_kargo_cost",
]


def _kosu() -> dict:
    config = load_config().with_overrides(OVERRIDES)
    dataset = generate_dataset(config, seed=42)
    comparison = run_comparison(
        config,
        dataset.warehouses,
        dataset.customers,
        dataset.orders,
        dataset.inventory_state(),
        [
            NearestAvailableStrategy(),
            GreedyStrategy(),
            OptimizationStrategy(mode="weighted"),
        ],
        HaversineDistanceProvider(),
        products=dataset.products,
    )
    return {name: m.as_dict() for name, m in comparison.metrics.items()}


@pytest.fixture(scope="module")
def guncel():
    return _kosu()


@pytest.fixture(scope="module", autouse=True)
def _snapshot_guncelle(request, guncel):
    """--snapshot-update verildiyse snapshot'i yeniden yaz (bilincli yenileme)."""
    if request.config.getoption("--snapshot-update"):
        SNAPSHOT.parent.mkdir(parents=True, exist_ok=True)
        SNAPSHOT.write_text(
            json.dumps(guncel, indent=2, ensure_ascii=False), encoding="utf-8"
        )


def test_snapshot_dosyasi_var():
    assert SNAPSHOT.exists(), (
        f"snapshot yok: {SNAPSHOT}\n"
        "olusturmak icin: python -m pytest tests/test_characterization.py --snapshot-update"
    )


def test_stratejiler_ayni(guncel):
    beklenen = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    assert sorted(guncel) == sorted(beklenen), "karsilastirilan strateji kumesi degisti"


@pytest.mark.parametrize("alan", TAM_ESLESME)
def test_tamsayi_metrikleri_degismedi(guncel, alan):
    beklenen = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    for strateji in beklenen:
        assert guncel[strateji][alan] == beklenen[strateji][alan], (
            f"{strateji}.{alan}: {beklenen[strateji][alan]} -> {guncel[strateji][alan]}"
        )


@pytest.mark.parametrize("alan", YAKLASIK_ESLESME)
def test_surekli_metrikleri_degismedi(guncel, alan):
    beklenen = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    for strateji in beklenen:
        assert guncel[strateji][alan] == pytest.approx(
            beklenen[strateji][alan], rel=1e-6
        ), f"{strateji}.{alan}: {beklenen[strateji][alan]} -> {guncel[strateji][alan]}"
