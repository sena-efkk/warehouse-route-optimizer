"""Sprint 3 - synthetic product catalogue with ABC segmentation.

SIMULATION ASSUMPTION: the popularity distribution below is synthetic.
It models a typical retail Pareto effect (a few SKUs drive most demand)
but is NOT derived from Özdilek sales data.
"""

from __future__ import annotations

import random
from dataclasses import dataclass

from src.config.config import Config
from src.domain.models import Product


@dataclass
class ProductCatalogue:
    products: list[Product]

    def by_sku(self) -> dict[str, Product]:
        return {p.sku: p for p in self.products}

    def skus(self) -> list[str]:
        return [p.sku for p in self.products]


def generate_products(config: Config, seed: int | None = None) -> ProductCatalogue:
    rng = random.Random(seed if seed is not None else config.get("simulation.seed", 42))
    count = int(config.get("products.product_count", 200))
    abc = config.section("products.abc_distribution")
    zipf_s = float(config.get("products.zipf_s", 1.2))
    categories = config.get("products.categories", ["GENEL"])
    w_min, w_max = config.get("products.unit_weight_range_kg", [0.05, 15.0])
    v_min, v_max = config.get("products.unit_volume_range_l", [0.05, 40.0])
    h_min, h_max = config.get("products.handling_cost_range", [1.0, 6.0])
    s_min, s_max = config.get("products.sale_price_range", [50, 800])
    c_min, c_max = config.get("products.unit_cost_range", [20, 500])
    # v6: boyutlar unit_volume'DAN turetilir (bagimsiz uretilmez).
    #
    # Onceki davranis: uc kenar da uniform(dimension_range_cm) ile BAGIMSIZ
    # cekiliyordu. 'dimension_range_cm' config'te hic tanimli olmadigi icin kod
    # varsayilani [5, 150] devredeydi -> ortalama urun 78 cm'lik bir kup, yani
    # ~398 litre. Ayni urunun unit_volume alani ise 0.05-40 L araligindaydi:
    # tek urunun iki celiskili hacmi vardi ve desi hesabi BOYUTLARI kullaniyordu.
    #
    # Sonuc: birim desi ortalama 133 (medyan 80, max 616) -> kargo ucreti toplam
    # maliyetin %91.6'sina cikiyor ve depo secimiyle DEGISMEDIGI icin (ayni sepet
    # nereden cikarsa ayni desi) tum kaynaklandirma sinyalini bastiriyordu.
    #
    # Yeni davranis: hacim korunur (L x W x H = unit_volume), sekil rastgele
    # en-boy oranlariyla cesitlenir. Boylece desi fiziksel olarak tutarlidir.
    aspect_lo, aspect_hi = config.get("products.aspect_ratio_range", [0.6, 1.6])

    def _boyutlar(hacim_litre: float) -> tuple[float, float, float]:
        kenar = (hacim_litre * 1000.0) ** (1.0 / 3.0)   # cm, esit kenarli kup
        r1 = rng.uniform(aspect_lo, aspect_hi)
        r2 = rng.uniform(aspect_lo, aspect_hi)
        r3 = 1.0 / (r1 * r2)                            # carpim 1 -> hacim korunur
        return (
            round(max(kenar * r1, 0.5), 1),
            round(max(kenar * r2, 0.5), 1),
            round(max(kenar * r3, 0.5), 1),
        )

    # segment sizes (A first, then B, then C)
    total = float(sum(abc.values()))
    a_count = round(count * abc.get("A", 0.2) / total)
    b_count = round(count * abc.get("B", 0.3) / total)
    sizes = {"A": a_count, "B": b_count, "C": count - a_count - b_count}

    products: list[Product] = []
    sku_index = 0
    for segment in ("A", "B", "C"):
        # Zipf weights inside the segment -> a few SKUs dominate demand
        weights = [1.0 / (rank**zipf_s) for rank in range(1, sizes[segment] + 1)]
        w_sum = sum(weights)
        probs = [w / w_sum for w in weights]
        for rank in range(sizes[segment]):
            sku_index += 1
            sku = f"SKU{sku_index:03d}"
            popularity = probs[rank]
            # scale popularity to [0.15, 1.0] so no product is truly dead
            scaled = 0.15 + 0.85 * (popularity / max(probs))
            hacim = round(rng.uniform(v_min, v_max), 3)
            en_cm, boy_cm, yuk_cm = _boyutlar(hacim)
            products.append(
                Product(
                    sku=sku,
                    category=rng.choice(categories),
                    abc_segment=segment,
                    popularity_score=round(scaled, 4),
                    unit_weight=round(rng.uniform(w_min, w_max), 3),
                    unit_volume=hacim,
                    handling_cost=round(rng.uniform(h_min, h_max), 2),
                    sale_price=round(rng.uniform(s_min, s_max), 2),
                    unit_cost=round(rng.uniform(c_min, c_max), 2),
                    unit_length_cm=en_cm,
                    unit_width_cm=boy_cm,
                    unit_height_cm=yuk_cm,
                )
            )
    return ProductCatalogue(products)
