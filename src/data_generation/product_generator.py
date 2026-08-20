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
    dim_min, dim_max = config.get("products.dimension_range_cm", [5, 150])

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
            products.append(
                Product(
                    sku=sku,
                    category=rng.choice(categories),
                    abc_segment=segment,
                    popularity_score=round(scaled, 4),
                    unit_weight=round(rng.uniform(w_min, w_max), 3),
                    unit_volume=round(rng.uniform(v_min, v_max), 3),
                    handling_cost=round(rng.uniform(h_min, h_max), 2),
                    sale_price=round(rng.uniform(s_min, s_max), 2),
                    unit_cost=round(rng.uniform(c_min, c_max), 2),
                    unit_length_cm=round(rng.uniform(dim_min, dim_max), 1),
                    unit_width_cm=round(rng.uniform(dim_min, dim_max), 1),
                    unit_height_cm=round(rng.uniform(dim_min, dim_max), 1),
                )
            )
    return ProductCatalogue(products)
