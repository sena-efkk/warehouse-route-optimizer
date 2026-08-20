"""Faz S1 - kargo atama servisi (uygulama katmani).

Katalog kategorisini (TEKSTIL vb.) tarife dosyasindaki kategoriye esler
(config 'shipping.category_map') ve CarrierAssignment uretir.

kaynak alani:
  SIMULATION_TARIFF - kargo_tarifeleri.json'daki sentetik degerlerle eslesen firma
  STANDARD_FALLBACK - kategori/boyut hicbir firmaya uymadi, config'teki
                       shipping.fallback_tariff standart ucreti uygulandi
  REAL_TARIFF        - rezerve: gercek Navlungo sozlesme tarifesi baglandiginda
                       kullanilacak (bu surumde hicbir kod yolu bunu uretmez)
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from src.config.config import Config
from src.shipping.tariffs import hesapla_desi, hesapla_sevkiyat_desi, kargo_maliyeti, kargo_sec, load_tariffs


@dataclass(frozen=True)
class CarrierAssignment:
    atana_kargo: str
    toplam_maliyet: float
    hesaplanan_desi: int
    teslimat_taahhudu: str
    teslimat_sla_gun: int
    kaynak: str = "SIMULATION_TARIFF"   # REAL_TARIFF | SIMULATION_TARIFF | STANDARD_FALLBACK

    def as_dict(self) -> dict:
        return {
            "atana_kargo": self.atana_kargo,
            "toplam_maliyet": self.toplam_maliyet,
            "hesaplanan_desi": self.hesaplanan_desi,
            "teslimat_taahhudu": self.teslimat_taahhudu,
            "kaynak": self.kaynak,
        }


class CarrierService:
    """Kargo firmasi secim servisi. Config'ten yuklenir, seed'sizdir (fiyat matrisi).

    Tarife dosyasindaki degerler sentetik varsayimdir; gercek sozlesme tarifeleri
    geldiginde ayni dosya formatiyla degistirilir.
    """

    def __init__(self, config: Config, tariffs_path: str | Path | None = None):
        self.enabled = bool(config.get("shipping.enabled", False))
        self.category_map = dict(config.get("shipping.category_map", {}) or {})
        self.tariff_multiplier = float(config.get("shipping.tariff_multiplier", 1.0))
        self.fallback_tariff = config.get("shipping.fallback_tariff")
        path = tariffs_path or config.get("shipping.tariffs_file")
        self.tariff_data = load_tariffs(path) if self.enabled else {}

    def map_category(self, catalog_category: str) -> str | None:
        return self.category_map.get(catalog_category)

    def assign(
        self,
        catalog_category: str,
        en_cm: float,
        boy_cm: float,
        yukseklik_cm: float,
        agirlik_kg: float,
    ) -> CarrierAssignment | None:
        """Tek kalem/tek birim kisayolu (bkz. assign_for_shipment: sepet bazli hesap icin)."""
        if not self.enabled:
            return None
        kategori = self.map_category(catalog_category)
        if kategori is None:
            return None  # bu katalog kategorisi icin uygun kargo firmasi tanimli degil
        desi = hesapla_desi(en_cm, boy_cm, yukseklik_cm, agirlik_kg)
        return self.assign_by_desi(kategori, desi)

    def assign_by_desi(self, kategori: str, desi: int) -> CarrierAssignment | None:
        """Kategori + toplam desi verildiginde firma secer; hicbiri uymazsa
        shipping.fallback_tariff standart ucretine duser (kural motorunu
        durdurmaz, bkz. tariffs.kargo_sec docstring)."""
        if not self.enabled:
            return None
        secim = kargo_sec(self.tariff_data, kategori, desi)
        if secim is not None:
            return CarrierAssignment(
                atana_kargo=secim["atana_kargo"],
                toplam_maliyet=round(secim["toplam_maliyet"] * self.tariff_multiplier, 2),
                hesaplanan_desi=secim["hesaplanan_desi"],
                teslimat_taahhudu=secim["teslimat_taahhudu"],
                teslimat_sla_gun=secim["teslimat_sla_gun"],
                kaynak="SIMULATION_TARIFF",
            )
        if not self.fallback_tariff:
            return None
        maliyet = kargo_maliyeti(self.fallback_tariff, desi)
        sla_gun = int(self.fallback_tariff["teslimat_sla_gun"])
        return CarrierAssignment(
            atana_kargo="Standart Kargo (uygun firma bulunamadı)",
            toplam_maliyet=round(maliyet * self.tariff_multiplier, 2),
            hesaplanan_desi=desi,
            teslimat_taahhudu=f"{sla_gun} İş Günü",
            teslimat_sla_gun=sla_gun,
            kaynak="STANDARD_FALLBACK",
        )

    def assign_for_shipment(self, kalemler: list[tuple[object, int]]) -> CarrierAssignment | None:
        """Bir gonderideki TUM satirlar uzerinden kargo atar (sepet bazli).

        kalemler: [(product, adet), ...]. Kategori, toplam agirligi (birim agirlik x
        adet) en yuksek olan urunden; desi, tum satirlarin toplamindan gelir - tek
        bir "dominant" urunun 1 biriminden hesaplanan eski davranistan farkli olarak
        coklu adetli/coklu urunlu sepetleri dogru fiyatlandirir.
        """
        if not self.enabled or not kalemler:
            return None
        dominant_product, _ = max(kalemler, key=lambda pair: pair[0].unit_weight * pair[1])
        kategori = self.map_category(dominant_product.category)
        if kategori is None:
            return None
        toplam_desi = hesapla_sevkiyat_desi(
            [
                (p.unit_length_cm, p.unit_width_cm, p.unit_height_cm, p.unit_weight, adet)
                for p, adet in kalemler
            ]
        )
        return self.assign_by_desi(kategori, toplam_desi)
