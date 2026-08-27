"""Sprint 18 - scenario / sensitivity analysis.

Each scenario is a set of config overrides. Values are SIMULATION
ASSUMPTIONS, not observed Özdilek parameters.
"""

from __future__ import annotations

from src.config.config import Config, deep_merge
from src.data_generation.pipeline import Dataset, generate_dataset
from src.distance.base import IDistanceProvider
from src.metrics.calculator import StrategyMetrics
from src.simulation.comparison import run_comparison
from src.sourcing.base import SourcingStrategy

SCENARIO_OVERRIDES: dict[str, dict] = {
    "A_healthy_inventory": {
        "inventory.stockout_probability": {"A": 0.01, "B": 0.03, "C": 0.08},
        "inventory.hub_sku_coverage": 0.98,
        "inventory.satellite_sku_coverage": {"A": 0.90, "B": 0.60, "C": 0.30},
    },
    "B_inventory_fragmentation": {
        "inventory.stockout_probability": {"A": 0.10, "B": 0.25, "C": 0.45},
        "inventory.satellite_sku_coverage": {"A": 0.60, "B": 0.25, "C": 0.10},
        "inventory.hub_sku_coverage": 0.80,
    },
    "C_high_stockout": {
        "inventory.stockout_probability": {"A": 0.15, "B": 0.30, "C": 0.55},
        "inventory.satellite_stock_range": [5, 60],
        "inventory.hub_stock_range": [30, 200],
    },
    "D_strong_copurchase": {
        "copurchase.rule_count": 80,
        "copurchase.probability_range": [0.65, 0.95],
    },
    # NOT: 'cost.shipment_fixed_cost' YALNIZCA dispatch_cost tanimli degilse
    # okunur (bkz. CostModel.__init__ geri uyumluluk fallback'i). simulation.yaml
    # dispatch_cost tanimladigi icin o anahtari override etmek ETKISIZDI - bu iki
    # senaryo sessizce yarim calisiyordu. Canli anahtar: cost.dispatch_cost
    "E_split_is_expensive": {
        "cost.split_penalty": 60.0,
        "cost.dispatch_cost": 45.0,
    },
    "F_distance_is_expensive": {
        "cost.cost_per_km": 4.0,
        "cost.dispatch_cost": 20.0,
    },
}


def _expand_dotted(overrides: dict) -> dict:
    """{'a.b.c': v} -> {'a': {'b': {'c': v}}} for deep_merge."""
    out: dict = {}
    for key, value in overrides.items():
        node = out
        parts = key.split(".")
        for part in parts[:-1]:
            node = node.setdefault(part, {})
        node[parts[-1]] = value
    return out


def scenario_config(base: Config, scenario_name: str) -> Config:
    overrides = SCENARIO_OVERRIDES[scenario_name]
    merged = deep_merge(
        base.to_dict(),
        {"scenario": {"name": scenario_name}, **_expand_dotted(overrides)},
    )
    return Config(merged, base.path)


def run_scenario(
    base_config: Config,
    scenario_name: str,
    strategies: list[SourcingStrategy],
    distance_provider: IDistanceProvider,
    seed: int | None = None,
    routing_builder=None,
) -> dict[str, StrategyMetrics]:
    config = scenario_config(base_config, scenario_name)
    dataset: Dataset = generate_dataset(config, seed=seed)
    comparison = run_comparison(
        config,
        dataset.warehouses,
        dataset.customers,
        dataset.orders,
        dataset.inventory_state(),
        strategies,
        distance_provider,
        routing_builder=routing_builder,
        products=dataset.products,
    )
    return comparison.metrics


def run_scenarios(
    base_config: Config,
    strategies: list[SourcingStrategy],
    distance_provider: IDistanceProvider,
    scenario_names: list[str] | None = None,
    seed: int | None = None,
) -> dict[str, dict[str, StrategyMetrics]]:
    names = scenario_names or list(SCENARIO_OVERRIDES.keys())
    return {
        name: run_scenario(base_config, name, strategies, distance_provider, seed=seed)
        for name in names
    }
