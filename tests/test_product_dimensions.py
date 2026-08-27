"""Faz 0 - urun fiziksel boyutlarinin tutarliligi.

REGRESYON: boyutlar bir zamanlar unit_volume'dan BAGIMSIZ uretiliyordu ve
'products.dimension_range_cm' config'te hic tanimli olmadigi icin kod
varsayilani [5, 150] cm devredeydi. Sonuc:

  - ortalama urun ~398 litre (config sinirlari 0.05-40 L iken)
  - birim desi ortalama 133, max 616
  - kargo ucreti toplam maliyetin %91.6'si
  - kargo ucreti depo secimine gore DEGISMEDIGI icin (ayni sepet nereden
    cikarsa ayni desi) tum kaynaklandirma sinyali bastiriliyordu:
    Optimizer'in NearestAvailable'a gore kazanci %0.82 goruntusu veriyordu.

Duzeltme sonrasi ayni olcumde kazanc %7.44. Bu testler o duzeltmeyi kilitler.
"""

from __future__ import annotations

import pytest

from src.config.config import load_config
from src.data_generation.product_generator import generate_products
from src.shipping.tariffs import hesapla_desi


@pytest.fixture(scope="module")
def katalog():
    config = load_config().with_overrides({"products": {"product_count": 300}})
    return generate_products(config, seed=42).products


def test_boyutlar_unit_volume_ile_tutarli(katalog):
    """L x W x H, unit_volume ile ayni hacmi vermeli (yalnizca yuvarlama sapmasi)."""
    for p in katalog:
        boyuttan_litre = (p.unit_length_cm * p.unit_width_cm * p.unit_height_cm) / 1000.0
        assert boyuttan_litre == pytest.approx(p.unit_volume, rel=0.05), (
            f"{p.sku}: boyutlar {boyuttan_litre:.2f} L ima ediyor, "
            f"unit_volume {p.unit_volume} L -> ayni urunun iki hacmi var"
        )


def test_hacim_config_sinirlari_icinde(katalog):
    v_min, v_max = load_config().get("products.unit_volume_range_l", [0.05, 40.0])
    for p in katalog:
        assert v_min <= p.unit_volume <= v_max, f"{p.sku}: {p.unit_volume} L sinir disi"


def test_desi_makul_aralikta(katalog):
    """En buyuk urun (40 L, 15 kg) desi ~14 olmali; 100'lu desiler kalibrasyon hatasidir."""
    desiler = [p.desi for p in katalog]
    assert max(desiler) <= 20, f"asiri desi: max={max(desiler)} (kalibrasyon bozuk)"
    ortalama = sum(desiler) / len(desiler)
    assert 1 <= ortalama <= 15, f"ortalama desi {ortalama:.1f} makul aralikta degil"


def test_desi_hacimle_artar(katalog):
    """Daha buyuk hacim, esit agirlikta daha yuksek desi vermeli (monotonluk)."""
    kucuk = min(katalog, key=lambda p: p.unit_volume)
    buyuk = max(katalog, key=lambda p: p.unit_volume)
    d_kucuk = hesapla_desi(kucuk.unit_length_cm, kucuk.unit_width_cm, kucuk.unit_height_cm, 0.1)
    d_buyuk = hesapla_desi(buyuk.unit_length_cm, buyuk.unit_width_cm, buyuk.unit_height_cm, 0.1)
    assert d_buyuk > d_kucuk


def test_tum_boyutlar_pozitif(katalog):
    for p in katalog:
        assert min(p.unit_length_cm, p.unit_width_cm, p.unit_height_cm) > 0, p.sku
