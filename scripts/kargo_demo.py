"""Kargo motoru demo (Navlungo token mimarisi + desi + kurallar).

Usage:
    python scripts/kargo_demo.py
"""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.config.config import load_config
from src.shipping.carrier_service import CarrierService
from src.shipping.tariffs import hesapla_desi
from src.shipping.token import get_token


def main() -> None:
    config = load_config()
    token = get_token(config)
    print(f"Sistem Doğrulaması: Başarılı (Token: {token.access_token} — kaynak: {token.kaynak})")
    print("(Navlungo kullanıcı adı/şifre env'e tanımlanırsa bu adım canlı token döndürür.)\n")

    svc = CarrierService(config)
    print("--- ÖZDİLEK LOJİSTİK SİMÜLASYON TESTLERİ ---")

    senaryolar = [
        ("Senaryo 1: Bornoz ve Havlu Seti", "TEKSTIL", 40, 30, 15, 2),
        ("Senaryo 2: Büyük Ev Yaşam Ürünü", "EV", 120, 80, 60, 35),
        ("Senaryo 3: Ev Tekstili (Mutfak)", "MUTF_UK", 35, 25, 10, 1),
        ("Senaryo 4: Elektronik (hızlı kargo)", "ELEKTRONIK", 30, 22, 8, 1.2),
        ("Senaryo 5: Kırtasiye", "KIRTASIYE", 20, 15, 5, 0.5),
        ("Senaryo 6: Aşırı Büyük Tekstil Paketi (dev halı seti)", "TEKSTIL", 200, 150, 120, 40),
    ]
    for baslik, kategori, en, boy, yukseklik, agirlik in senaryolar:
        desi = hesapla_desi(en, boy, yukseklik, agirlik)
        secim = svc.assign(kategori, en, boy, yukseklik, agirlik)
        print(f"\n[{baslik}] ({kategori} | {en}x{boy}x{yukseklik} cm | {agirlik} kg)")
        print(f"  Desi: ({en}*{boy}*{yukseklik})/3000 = {desi}")
        if secim is None:
            print("  Öneri: Bu katalog kategorisi için tanımlı kargo eşlemesi yok (kargo maliyeti hesaba katılmadı)")
        else:
            print(f"  Öneri: {secim.atana_kargo} | Maliyet: {secim.toplam_maliyet:.2f} TL | "
                  f"Süre: {secim.teslimat_taahhudu} (kaynak: {secim.kaynak})")


if __name__ == "__main__":
    main()