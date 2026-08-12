"""Sprint 6 - synthetic order generation with popularity-weighted SKU
selection, co-purchase rules and small-basket-biased sizes.

SIMULATION ASSUMPTION: basket sizes, line quantities and co-purchase
probabilities are configurable assumptions, not observed Özdilek demand.
"""

from __future__ import annotations

import random
from datetime import datetime, timedelta

from src.config.config import Config
from src.data_generation.copurchase import CopurchaseRule
from src.data_generation.customer_generator import Customer
from src.data_generation.product_generator import ProductCatalogue
from src.domain.models import Order, OrderItem


def _draw_basket_size(rng: random.Random, dist: dict[str, float], max_size: int) -> int:
    sizes = sorted(int(k) for k in dist.keys())
    weights = [float(dist[str(s)]) for s in sizes]
    size = rng.choices(sizes, weights=weights, k=1)[0]
    return min(size, max_size)


def _draw_quantity(rng: random.Random, config: Config) -> int:
    p_one = float(config.get("orders.quantity_one_probability", 0.75))
    if rng.random() < p_one:
        return 1
    return rng.randint(2, int(config.get("orders.max_line_quantity", 3)))


def generate_orders(
    catalogue: ProductCatalogue,
    customers: list[Customer],
    rules: list[CopurchaseRule],
    config: Config,
    seed: int | None = None,
) -> list[Order]:
    rng = random.Random(seed if seed is not None else config.get("simulation.seed", 42))
    order_count = int(config.get("orders.order_count", 5000))
    days = int(config.get("orders.days", 60))
    max_basket = int(config.get("orders.max_basket_size", 8))
    basket_dist = {str(k): v for k, v in config.section("orders.basket_size_distribution").items()}
    express_share = float(config.get("orders.express_share", 0.15))

    products = catalogue.products
    sku_weights = [p.popularity_score for p in products]
    rules_by_source: dict[str, list[CopurchaseRule]] = {}
    for rule in rules:
        rules_by_source.setdefault(rule.source_sku, []).append(rule)

    start = datetime(2025, 1, 1, 8, 0, 0)
    step = timedelta(minutes=(days * 24 * 60) / max(1, order_count))

    orders: list[Order] = []
    for i in range(order_count):
        customer = rng.choice(customers)
        target_size = _draw_basket_size(rng, basket_dist, max_basket)

        picked: list[str] = []
        added: set[str] = set()
        while len(picked) < target_size:
            anchor = rng.choices(products, weights=sku_weights, k=1)[0].sku
            if anchor not in added:
                picked.append(anchor)
                added.add(anchor)
            for rule in rules_by_source.get(anchor, []):
                if rule.target_sku not in added and rng.random() < rule.probability:
                    picked.append(rule.target_sku)
                    added.add(rule.target_sku)

        created_at = start + step * i + timedelta(seconds=rng.randint(0, 300))
        service_level = "EXPRESS" if rng.random() < express_share else "STANDARD"
        items = [OrderItem(sku=sku, quantity=_draw_quantity(rng, config)) for sku in picked]
        orders.append(
            Order(
                order_id=f"ORD{i+1:05d}",
                customer_id=customer.customer_id,
                created_at=created_at,
                items=items,
                service_level=service_level,
            )
        )
    return orders
