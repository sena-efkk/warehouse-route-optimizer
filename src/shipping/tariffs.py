"""Faz S1 - kargo tarifeleri, desi hesabi ve kurallar motoru (saf fonksiyonlar).

Turk kargo standardi: desi = (en_cm * boy_cm * yukseklik_cm) / 3000.
Kargo firmasi: tasima agirligi = max(hesaplanan_desi, agirlik_kg), yukari yuvarlanir.
Kurallar: urun kategorisi firmanin 'uygun_kategoriler' listesinde yoksa elenir;
firmanin 'max_desi' sinirini asan gonderiler de elenir (buyuk urun standart
kargodan duser); kalanlar arasinda en dusuk maliyetli secilir (Amazon tarzi
kurallar motoru).

Sepet/gonderi bazli hesap icin hesapla_sevkiyat_desi kullanilir: gonderideki
her satirin (birim desi x adet) toplami alinir - tek bir "en agir urun" ile
sinirli kalinmaz.

SIMULATION ASSUMPTION: fiyatlar kargo_tarifeleri.json icindeki sentetik degerlerdir;
gercek Ozdilek kargo sozlesme tarifeleri degildir.
"""

from __future__ import annotations

import json
import math
from pathlib import Path


def hesapla_desi(en_cm: float, boy_cm: float, yukseklik_cm: float, agirlik_kg: float) -> int:
    """Desi = (en*boy*yukseklik)/3000; tasima agirligi = max(desi, agirlik), yukari yuvarla."""
    if min(en_cm, boy_cm, yukseklik_cm, agirlik_kg) < 0:
        raise ValueError("boyutlar ve agirlik negatif olamaz")
    desi = (en_cm * boy_cm * yukseklik_cm) / 3000.0
    return math.ceil(max(desi, agirlik_kg))


def hesapla_sevkiyat_desi(kalemler: list[tuple[float, float, float, float, int]]) -> int:
    """Bir gonderideki TUM satirlarin toplam desisi (birim desi x adet, satirlar toplanir).

    kalemler: [(en_cm, boy_cm, yukseklik_cm, agirlik_kg, adet), ...]
    Sepet bazli maliyet icin gereklidir: tek bir "en agir urun"un 1 biriminden
    hesaplanan desi, coklu adetli siparislerde gercek hacmi/agirligi yansitmaz.
    """
    return sum(hesapla_desi(en, boy, yukseklik, agirlik) * adet for en, boy, yukseklik, agirlik, adet in kalemler)


def load_tariffs(path: str | Path) -> dict:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def kargo_maliyeti(firma: dict, desi: int) -> float:
    """taban_fiyat_1_desi + (desi - 1) * ek_desi_ucreti"""
    maliyet = float(firma["taban_fiyat_1_desi"])
    if desi > 1:
        maliyet += (desi - 1) * float(firma["ek_desi_ucreti"])
    return round(maliyet, 2)


def kargo_sec(tariff_data: dict, kategori: str, desi: int) -> dict | None:
    """Kategoriye ve boyuta (max_desi) uygun firmalar arasindan en ucuz olani secer.

    Uygun firma yoksa None doner (durdurucu degil: cagiran taraf - CarrierService -
    standart bir fallback maliyetle devam eder, bkz. shipping.fallback_tariff).
    """
    en_iyi = None
    en_dusuk = float("inf")
    for firma in tariff_data.get("kargo_firmalari", []):
        if kategori not in firma.get("uygun_kategoriler", []):
            continue
        if desi > float(firma.get("max_desi", math.inf)):
            continue  # gonderi bu firmanin tasiyabildigi boyuttan buyuk
        maliyet = kargo_maliyeti(firma, desi)
        if maliyet < en_dusuk:
            en_dusuk = maliyet
            en_iyi = {
                "atana_kargo": firma["ad"],
                "toplam_maliyet": maliyet,
                "hesaplanan_desi": desi,
                "teslimat_taahhudu": f"{firma['teslimat_sla_gun']} İş Günü",
                "teslimat_sla_gun": int(firma["teslimat_sla_gun"]),
            }
    return en_iyi
