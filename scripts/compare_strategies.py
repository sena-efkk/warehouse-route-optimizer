"""Sprint 18-19 - scenario sensitivity analysis and Monte Carlo comparison.

Usage:
    python scripts/compare_strategies.py [--scenarios A,B,...] [--monte-carlo]
"""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import argparse
from pathlib import Path

from src.config.config import load_config
from src.distance.haversine import HaversineDistanceProvider
from src.metrics.export import (
    write_monte_carlo_summary,
    write_scenario_comparison,
)
from src.simulation.monte_carlo import run_monte_carlo
from src.simulation.scenarios import SCENARIO_OVERRIDES, run_scenarios
from src.sourcing.greedy_sourcing import GreedyStrategy
from src.sourcing.nearest_warehouse import NearestAvailableStrategy
from src.sourcing.optimization_sourcing import OptimizationStrategy
from src.visualization.charts import plot_monte_carlo, plot_scenario_comparison

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--scenarios", type=str, default=",".join(SCENARIO_OVERRIDES.keys()))
    parser.add_argument("--monte-carlo", action="store_true")
    parser.add_argument("--mc-seeds", type=str, default=None, help="e.g. 1-5")
    parser.add_argument("--mc-orders", type=int, default=None)
    parser.add_argument("--seed", type=int, default=None)
    parser.add_argument("--orders", type=int, default=None)
    parser.add_argument("--config", type=str, default=None)
    args = parser.parse_args()

    config = load_config(args.config)
    if args.orders:
        config = config.with_overrides({"orders": {"order_count": args.orders}})

    strategies = [
        NearestAvailableStrategy(),
        GreedyStrategy(),
        OptimizationStrategy(mode=config.get("optimization.mode", "weighted")),
    ]
    distance_provider = HaversineDistanceProvider()
    outputs = PROJECT_ROOT / "data" / "outputs"
    outputs.mkdir(parents=True, exist_ok=True)

    if args.scenarios:
        names = [s.strip() for s in args.scenarios.split(",") if s.strip()]
        scenario_results = run_scenarios(
            config, strategies, distance_provider, scenario_names=names, seed=args.seed
        )
        write_scenario_comparison(scenario_results, outputs / "scenario_comparison.csv")
        plot_scenario_comparison(scenario_results, outputs / "charts")
        plot_scenario_comparison(scenario_results, outputs / "charts")
        print("\n=== Scenario comparison ===")
        for scenario, by_strategy in scenario_results.items():
            line = ", ".join(
                f"{s}: split={by_strategy[s].split_rate:.1%} cost={by_strategy[s].average_cost_per_order:.1f}"
                for s in by_strategy
            )
            print(f"  {scenario:24s} | {line}")

    if args.monte_carlo:
        mc_config = config
        if args.mc_orders:
            mc_config = mc_config.with_overrides({"orders": {"order_count": args.mc_orders}})
        seeds = None
        if args.mc_seeds:
            lo, hi = (int(x) for x in args.mc_seeds.split("-"))
            seeds = list(range(lo, hi + 1))
        summary = run_monte_carlo(mc_config, strategies, distance_provider, seeds=seeds)
        write_monte_carlo_summary(summary, outputs / "monte_carlo_summary.csv")
        plot_monte_carlo(summary, outputs / "charts")
        print("\n=== Monte Carlo (mean ± std across seeds) ===")
        for strategy, metrics in summary.data.items():
            print(f"  {strategy}:")
            for metric in summary.metric_names:
                mean, std = metrics[metric]
                print(f"    {metric:32s} {mean:10.4f} ± {std:10.4f}")

    print(f"\noutputs written to {outputs}")


if __name__ == "__main__":
    main()

