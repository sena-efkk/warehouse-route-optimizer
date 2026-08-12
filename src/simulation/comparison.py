"""Sprint 17 - fair strategy comparison on the same initial inventory.

Each strategy is executed against its own deep copy of the initial
inventory snapshot, guaranteeing isolation (tested in tests/test_isolation.py).
"""

from __future__ import annotations

from dataclasses import dataclass

from src.config.config import Config
from src.distance.base import IDistanceProvider
from src.domain.models import SourcingResult
from src.metrics.calculator import StrategyMetrics, compute_metrics
from src.simulation.engine import SimulationEngine
from src.sourcing.base import SourcingStrategy


@dataclass
class ComparisonResult:
    metrics: dict[str, StrategyMetrics]
    order_results: dict[str, list[SourcingResult]]


def run_comparison(
    config: Config,
    warehouses,
    customers,
    orders,
    initial_inventory,
    strategies: list[SourcingStrategy],
    distance_provider: IDistanceProvider,
    routing_builder=None,
    products=None,
) -> ComparisonResult:
    metrics: dict[str, StrategyMetrics] = {}
    order_results: dict[str, list[SourcingResult]] = {}

    for strategy in strategies:
        engine = SimulationEngine(
            config=config,
            warehouses=warehouses,
            customers=customers,
            orders=orders,
            initial_inventory=initial_inventory,
            distance_provider=distance_provider,
            routing_builder=routing_builder,
            products={p.sku: p for p in (products or [])},
        )
        run = engine.run(strategy)
        results = list(run.results.values())
        order_results[strategy.name] = results
        metrics[strategy.name] = compute_metrics(strategy.name, results)

    return ComparisonResult(metrics=metrics, order_results=order_results)
