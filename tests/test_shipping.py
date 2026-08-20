"""Faz S1/S2 - kargo tarifeleri, desi, kurallar motoru ve token testleri."""

from __future__ import annotations

import pytest

from src.config.config import load_config
from src.domain.models import Product
from src.routing.base import RouteInfo  # noqa: F401  (import sanity)
from src.shipping.carrier_service import CarrierService
from src.shipping.tariffs import hesapla_desi, hesapla_sevkiyat_desi, kargo_maliyeti, kargo_sec, load_tariffs
from src.shipping.token import (
    MockTokenProvider,
    MOCK_TOKEN,
    get_token,
    get_token_provider,
)

TARIF = {
    "kargo_firmalari": [
        {"id": 1, "ad": "Yurtiçi Kargo", "taban_fiyat_1_desi": 65.0, "ek_desi_ucreti": 6.5,
         "teslimat_sla_gun": 2, "uygun_kategoriler": ["Tekstil", "Ev_Tekstili", "Gıda"]},
        {"id": 2, "ad": "MNG Kargo", "taban_fiyat_1_desi": 58.0, "ek_desi_ucreti": 5.8,
         "teslimat_sla_gun": 3, "uygun_kategoriler": ["Tekstil", "Ev_Tekstili"]},
        {"id": 3, "ad": "Horoz Lojistik", "taban_fiyat_1_desi": 280.0, "ek_desi_ucreti": 12.0,
         "teslimat_sla_gun": 5, "uygun_kategoriler": ["Buyuk_Ev_Yasam", "Mobilya"]},
    ]
}


class TestDesi:
    def test_volume_formula(self):
        # 40x30x15 = 18000 / 3000 = 6; max(6, 2) = 6
        assert hesapla_desi(40, 30, 15, 2) == 6

    def test_weight_dominates(self):
        # desi 1 ama agirlik 12 -> 12 top
        assert hesapla_desi(30, 20, 5, 12) == 12

    def test_rounds_up(self):
        assert hesapla_desi(40, 30, 15, 2) == 6  # exact
        assert hesapla_desi(41, 30, 15, 2) == 7  # 6.15 -> 7

    def test_negative_rejected(self):
        with pytest.raises(ValueError):
            hesapla_desi(-1, 10, 10, 1)


class TestSevkiyatDesi:
    def test_sums_across_lines_and_quantity(self):
        # satir 1: desi 6 x 3 adet = 18; satir 2: desi 1 x 2 adet = 2 -> toplam 20
        toplam = hesapla_sevkiyat_desi([(40, 30, 15, 2, 3), (10, 10, 10, 0.1, 2)])
        assert toplam == 18 + 2

    def test_single_line_matches_hesapla_desi_times_quantity(self):
        assert hesapla_sevkiyat_desi([(40, 30, 15, 2, 5)]) == hesapla_desi(40, 30, 15, 2) * 5


class TestRuleEngine:
    def test_cheapest_textile_carrier(self):
        # desi 6: Yurtici=65+5*6.5=97.5, MNG=58+5*5.8=87.0 -> MNG kazanir
        secim = kargo_sec(TARIF, "Tekstil", 6)
        assert secim["atana_kargo"] == "MNG Kargo"
        assert secim["toplam_maliyet"] == pytest.approx(87.0)
        assert secim["teslimat_taahhudu"] == "3 İş Günü"

    def test_heavy_product_only_heavy_carrier(self):
        # Buyuk_Ev_Yasam: sadece Horoz uygun
        secim = kargo_sec(TARIF, "Buyuk_Ev_Yasam", 192)
        assert secim["atana_kargo"] == "Horoz Lojistik"
        assert secim["toplam_maliyet"] == pytest.approx(280 + 191 * 12.0)

    def test_no_eligible_carrier_returns_none(self):
        assert kargo_sec(TARIF, "KIRTASIYE", 5) is None

    def test_cost_formula(self):
        firm = TARIF["kargo_firmalari"][0]
        assert kargo_maliyeti(firm, 1) == 65.0
        assert kargo_maliyeti(firm, 3) == 65.0 + 2 * 6.5

    def test_max_desi_eliminates_oversized_shipment(self):
        # MNG max_desi 300 -> desi 350 icin elenir, uygun firma kalmaz
        tarif = {
            "kargo_firmalari": [
                {"id": 1, "ad": "MNG Kargo", "taban_fiyat_1_desi": 58.0, "ek_desi_ucreti": 5.8,
                 "teslimat_sla_gun": 3, "max_desi": 300, "uygun_kategoriler": ["Tekstil"]},
            ]
        }
        assert kargo_sec(tarif, "Tekstil", 350) is None
        # desi sinirin altindaysa normal calisir
        assert kargo_sec(tarif, "Tekstil", 100) is not None

    def test_firm_without_max_desi_has_no_limit(self):
        # Horoz Lojistik (TARIF fixture) max_desi tanimlamiyor -> her desi'de uygun
        assert kargo_sec(TARIF, "Buyuk_Ev_Yasam", 100000) is not None


class TestCarrierService:
    def test_service_with_mapping(self, tmp_path):
        path = tmp_path / "tarife.json"
        path.write_text(__import__("json").dumps(TARIF), encoding="utf-8")
        config = load_config().with_overrides(
            {"shipping": {"enabled": True, "tariffs_file": str(path),
                          "category_map": {"TEKSTIL": "Tekstil", "EV": "Buyuk_Ev_Yasam"}}}
        )
        svc = CarrierService(config)
        # katalog kategori TEKSTIL -> tarife Tekstil -> MNG (desi 6, agirlik 1)
        c = svc.assign("TEKSTIL", 40, 30, 15, 1)
        assert c is not None and c.atana_kargo == "MNG Kargo"
        # katalog kategori EV -> Buyuk_Ev_Yasam -> Horoz
        c2 = svc.assign("EV", 120, 80, 60, 35)
        assert c2.atana_kargo == "Horoz Lojistik"
        # kategori eslendi (config'in temel category_map'i KIRTASIYE'yi de tasir)
        # ama bu kucuk test tarifesinde "Kırtasiye" tasiyan hicbir firma yok ->
        # STANDARD_FALLBACK ile standart maliyet uygulanir, None DEGIL (S1 bug fix)
        c3 = svc.assign("KIRTASIYE", 10, 10, 10, 1)
        assert c3 is not None and c3.kaynak == "STANDARD_FALLBACK"

    def test_disabled_service_returns_none(self):
        config = load_config().with_overrides({"shipping": {"enabled": False}})
        svc = CarrierService(config)
        assert svc.assign("TEKSTIL", 40, 30, 15, 1) is None

    def _fallback_config(self, tmp_path, tarif=None):
        tarif = tarif or TARIF
        path = tmp_path / "tarife.json"
        path.write_text(__import__("json").dumps(tarif), encoding="utf-8")
        return load_config().with_overrides(
            {
                "shipping": {
                    "enabled": True,
                    "tariffs_file": str(path),
                    "category_map": {"TEKSTIL": "Tekstil", "EV": "Buyuk_Ev_Yasam"},
                    "fallback_tariff": {"taban_fiyat_1_desi": 75.0, "ek_desi_ucreti": 7.5, "teslimat_sla_gun": 4},
                }
            }
        )

    def test_no_eligible_firm_falls_back_to_standard_cost(self, tmp_path):
        # kategori eslendi (TEKSTIL->Tekstil) ama hicbir firma Tekstil'i tasimiyor
        tarif = {"kargo_firmalari": [
            {"id": 1, "ad": "Horoz Lojistik", "taban_fiyat_1_desi": 280.0, "ek_desi_ucreti": 12.0,
             "teslimat_sla_gun": 5, "uygun_kategoriler": ["Buyuk_Ev_Yasam"]},
        ]}
        svc = CarrierService(self._fallback_config(tmp_path, tarif))
        c = svc.assign("TEKSTIL", 40, 30, 15, 1)
        assert c is not None
        assert c.kaynak == "STANDARD_FALLBACK"
        assert c.toplam_maliyet == pytest.approx(kargo_maliyeti(
            {"taban_fiyat_1_desi": 75.0, "ek_desi_ucreti": 7.5}, hesapla_desi(40, 30, 15, 1)
        ))

    def test_unmapped_category_still_returns_none_not_fallback(self, tmp_path):
        # fallback yalnizca "kategori eslendi ama firma yok" durumunda calisir;
        # katalog kategorisi category_map'te hic yoksa (kural motoruna girmedi) None doner
        svc = CarrierService(self._fallback_config(tmp_path))
        assert svc.map_category("BILINMEYEN_KATEGORI") is None
        assert svc.assign("BILINMEYEN_KATEGORI", 10, 10, 10, 1) is None

    def test_assign_for_shipment_sums_basket_and_picks_dominant_category(self, tmp_path):
        svc = CarrierService(self._fallback_config(tmp_path))
        agir_urun = Product("SKU1", "EV", "A", 0.5, 20.0, 5.0, unit_length_cm=120, unit_width_cm=80, unit_height_cm=60)
        hafif_urun = Product("SKU2", "TEKSTIL", "B", 0.5, 0.5, 1.0, unit_length_cm=10, unit_width_cm=10, unit_height_cm=10)
        c = svc.assign_for_shipment([(agir_urun, 1), (hafif_urun, 3)])
        assert c is not None
        assert c.atana_kargo == "Horoz Lojistik"  # toplam agirlikca EV baskin (20kg x 1 >> 0.5kg x 3)
        # desi: EV birimi 120x80x60/3000=192 (agirlik 20kg'i asar) + 3x TEKSTIL
        # biriminde hacim 0.33 ama agirlik 0.5kg baskin -> desi=1 x 3 adet = 3
        assert c.hesaplanan_desi == 192 + 3

    def test_assign_for_shipment_empty_or_disabled(self):
        config = load_config().with_overrides({"shipping": {"enabled": False}})
        assert CarrierService(config).assign_for_shipment([]) is None


class TestToken:
    def test_mock_without_env(self, monkeypatch):
        monkeypatch.delenv("NAVLUNGO_USERNAME", raising=False)
        monkeypatch.delenv("NAVLUNGO_PASSWORD", raising=False)
        config = load_config()
        provider = get_token_provider(config)
        assert isinstance(provider, MockTokenProvider)
        result = provider.al()
        assert result.kaynak == "SIMULATION"
        assert result.access_token.startswith("SIMULATION_TOKEN_")

    def test_get_token_never_raises(self, monkeypatch):
        monkeypatch.delenv("NAVLUNGO_USERNAME", raising=False)
        monkeypatch.delenv("NAVLUNGO_PASSWORD", raising=False)
        result = get_token(load_config())
        assert result.kaynak == "SIMULATION"
        assert result.access_token == MOCK_TOKEN