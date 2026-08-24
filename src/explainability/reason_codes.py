"""v2 reason codes for the decision explainer."""

from __future__ import annotations

from enum import Enum


class ReasonCode(str, Enum):
    AVOIDED_ORDER_SPLIT = "AVOIDED_ORDER_SPLIT"
    LOWER_TOTAL_COST = "LOWER_TOTAL_COST"
    PRESERVED_CRITICAL_STOCK = "PRESERVED_CRITICAL_STOCK"
    FULL_BASKET_FROM_SINGLE_WAREHOUSE = "FULL_BASKET_FROM_SINGLE_WAREHOUSE"
    LOWER_DISTANCE_COST = "LOWER_DISTANCE_COST"
    LOWER_TOLL_COST = "LOWER_TOLL_COST"
    BETTER_SLA = "BETTER_SLA"
    AVOIDED_STOCKOUT = "AVOIDED_STOCKOUT"
    LOWER_HOLDING_COST = "LOWER_HOLDING_COST"
    SAME_AS_NEAREST = "SAME_AS_NEAREST"
    # v3
    FULL_BASKET_SINGLE_WAREHOUSE = "FULL_BASKET_SINGLE_WAREHOUSE"
    LOWER_ROUTE_COST = "LOWER_ROUTE_COST"
    LOWER_STOCK_RISK = "LOWER_STOCK_RISK"
    CLOSER_WAREHOUSE = "CLOSER_WAREHOUSE"
    INSUFFICIENT_STOCK = "INSUFFICIENT_STOCK"
    PARTIAL_FULFILLMENT = "PARTIAL_FULFILLMENT"
    TOLL_AVOIDED = "TOLL_AVOIDED"
    HIGHWAY_AVOIDED = "HIGHWAY_AVOIDED"
    # v5: kritik stok korumasi (mesafe kapisi)
    CRITICAL_STOCK_GATE = "CRITICAL_STOCK_GATE"
    CRITICAL_STOCK_FALLBACK = "CRITICAL_STOCK_FALLBACK"

    @property
    def explanation_tr(self) -> str:
        return {
            ReasonCode.AVOIDED_ORDER_SPLIT: "Sipariş parçalanması önlendi (tek depo karşılıyor)",
            ReasonCode.LOWER_TOTAL_COST: "Toplam lojistik maliyeti düşürüyor",
            ReasonCode.PRESERVED_CRITICAL_STOCK: "Başka depodaki kritik stoğu (safety stock) koruyor",
            ReasonCode.FULL_BASKET_FROM_SINGLE_WAREHOUSE: "Sepetin tamamını tek depodan karşılıyor",
            ReasonCode.LOWER_DISTANCE_COST: "Gönderim mesafesi daha kısa",
            ReasonCode.LOWER_TOLL_COST: "Yol geçiş (toll) maliyeti daha düşük",
            ReasonCode.BETTER_SLA: "Teslimat süresi SLA hedefine uygun",
            ReasonCode.AVOIDED_STOCKOUT: "Stok yokluğu riski oluşturmuyor",
            ReasonCode.LOWER_HOLDING_COST: "Daha düşük stok taşıma maliyeti",
            ReasonCode.SAME_AS_NEAREST: "En yakın depo çözümüyle aynı",
            ReasonCode.FULL_BASKET_SINGLE_WAREHOUSE: "Sepetin tamamı tek depodan karşılanıyor (tek gönderi)",
            ReasonCode.LOWER_ROUTE_COST: "Rota maliyeti daha düşük",
            ReasonCode.LOWER_STOCK_RISK: "Sipariş sonrası stok riski daha düşük (safety stock korunuyor)",
            ReasonCode.CLOSER_WAREHOUSE: "Müşteriye daha yakın",
            ReasonCode.INSUFFICIENT_STOCK: "Bu depo sepeti tek başına karşılayamıyor",
            ReasonCode.PARTIAL_FULFILLMENT: "Kısmi karşılama (tek başına yeterli değil)",
            ReasonCode.TOLL_AVOIDED: "Ücretli yoldan kaçınılıyor",
            ReasonCode.HIGHWAY_AVOIDED: "Otoyoldan kaçınılıyor",
            ReasonCode.CRITICAL_STOCK_GATE: "Kritik stoklu depo (eşik altı) mesafe kapısı dışında olduğu için kullanılmadı",
            ReasonCode.CRITICAL_STOCK_FALLBACK: "Açık alternatif yok; kritik depodan karşılama zorunlu (fallback)",
        }[self]
