"""Sprint 19 - Monte Carlo: repeat dataset + comparison across seeds.

A single-seed result is not evidence of robustness; mean/std across seeds
shows how much results depend on the random dataset.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from src.config.config import Config
from src.data_generation.pipeline import generate_dataset
from src.distance.base import IDistanceProvider
from src.metrics.calculator import StrategyMetrics, compute_metrics
from src.simulation.comparison import run_comparison
from src.sourcing.base import SourcingStrategy


@dataclass
class MonteCarloSummary:
    metric_names: list[str] = field(default_factory=list)
    data: dict[str, dict[str, dict[str, tuple[float, float]]]] = field(default_factory=dict)
    # data[strategy][metric] = (mean, std)

    def to_records(self) -> list[dict]:
        rows = []
        for strategy, metrics in self.data.items():
            for metric, (mean, std) in metrics.items():
                rows.append({"strategy": strategy, "metric": metric, "mean": mean, "std": std})
        return rows


def run_monte_carlo(
    config: Config,
    strategies: list[SourcingStrategy],
    distance_provider: IDistanceProvider,
    seeds: list[int] | None = None,
) -> MonteCarloSummary:
    seeds = seeds or list(
        range(
            int(config.get("monte_carlo.seed_range", [1, 8])[0]),
            int(config.get("monte_carlo.seed_range", [1, 8])[1]) + 1,
        )
    )

    per_seed: dict[str, list[StrategyMetrics]] = {s.name: [] for s in strategies}
    for seed in seeds:
        dataset = generate_dataset(config, seed=seed)
        comparison = run_comparison(
            config,
            dataset.warehouses,
            dataset.customers,
            dataset.orders,
            dataset.inventory_state(),
            strategies,
            distance_provider,
            products=dataset.products,
        )
        for name, metrics in comparison.metrics.items():
            per_seed[name].append(metrics)

    summary = MonteCarloSummary()
    metric_names = [
        "fulfillment_rate",
        "split_rate",
        "average_warehouses_per_order",
        "average_distance_km",
        "average_cost_per_order",
        "total_estimated_cost",
        "unfulfilled_order_count",
    ]
    summary.metric_names = metric_names

    for name, metric_list in per_seed.items():
        summary.data[name] = {}
        for metric in metric_names:
            values = [getattr(m, metric) for m in metric_list]
            mean = sum(values) / len(values)
            std = (sum((v - mean) ** 2 for v in values) / len(values)) ** 0.5
            summary.data[name][metric] = (mean, std)
    return summary


def summarize_monte_carlo(summary: MonteCarloSummary) -> list[dict]:
    return summary.to_records()
