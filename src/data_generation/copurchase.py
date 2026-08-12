"""Sprint 4 - co-purchase (association) rule model and generation.

SIMULATION ASSUMPTION: rules are synthetic and configured in simulation.yaml.
When real Market Basket Analysis output arrives, the same mechanism can be
fed with actual association rules (a CSV loader is provided).
"""

from __future__ import annotations

import random
from pathlib import Path

import pandas as pd

from src.config.config import Config
from src.data_generation.product_generator import ProductCatalogue
from src.domain.models import CopurchaseRule


def generate_copurchase_rules(
    catalogue: ProductCatalogue, config: Config, seed: int | None = None
) -> list[CopurchaseRule]:
    rng = random.Random(seed if seed is not None else config.get("simulation.seed", 42))
    rule_count = int(config.get("copurchase.rule_count", 40))
    p_lo, p_hi = config.get("copurchase.probability_range", [0.30, 0.85])
    seg_weights = config.section("copurchase.source_segment_weights")
    max_rules_per_product = int(config.get("copurchase.max_rules_per_product", 2))

    products = catalogue.products
    by_segment: dict[str, list[Product]] = {}
    for p in products:
        by_segment.setdefault(p.abc_segment, []).append(p)

    rules: list[CopurchaseRule] = []
    used_pairs: set[tuple[str, str]] = set()
    source_counts: dict[str, int] = {}

    attempts = 0
    while len(rules) < rule_count and attempts < rule_count * 100:
        attempts += 1
        segment = rng.choices(
            list(seg_weights.keys()), weights=[seg_weights[k] for k in seg_weights], k=1
        )[0]
        pool = by_segment.get(segment, products)
        source = rng.choice(pool)
        if source_counts.get(source.sku, 0) >= max_rules_per_product:
            continue
        # targets weighted by popularity -> popular SKUs co-purchase more
        targets = [p for p in products if p.sku != source.sku]
        target = rng.choices(targets, weights=[p.popularity_score for p in targets], k=1)[0]
        pair = (source.sku, target.sku)
        if pair in used_pairs or (target.sku, source.sku) in used_pairs:
            continue
        used_pairs.add(pair)
        source_counts[source.sku] = source_counts.get(source.sku, 0) + 1
        rules.append(
            CopurchaseRule(source_sku=source.sku, target_sku=target.sku, probability=round(rng.uniform(p_lo, p_hi), 3))
        )
    return rules


def load_copurchase_rules(path: str | Path) -> list[CopurchaseRule]:
    """Load rules from CSV (source_sku,target_sku,probability).

    This is the integration point for real Market Basket Analysis output.
    """
    df = pd.read_csv(path, encoding="utf-8-sig")
    rules = []
    for _, row in df.iterrows():
        rules.append(
            CopurchaseRule(
                source_sku=str(row["source_sku"]),
                target_sku=str(row["target_sku"]),
                probability=float(row["probability"]),
            )
        )
    return rules
