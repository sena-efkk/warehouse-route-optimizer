"""Main simulation run: 3 strategies on the same dataset, exports, charts,
maps and sample-order explainability.

Usage:
    python scripts/run_simulation.py [--seed 42] [--orders 5000]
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
from src.data_generation.pipeline import generate_dataset, write_dataset_to_csv
from src.distance.haversine import HaversineDistanceProvider
from src.metrics.calculator import compare_metric
from src.metrics.export import (
    write_metrics_table,
    write_order_results,
    write_shipment_assignments,
)
from src.routing.google_routes import GoogleRoutesProvider
from src.routing.service import RoutingService, HybridDistanceAdapter
from src.simulation.comparison import run_comparison
from src.sourcing.greedy_sourcing import GreedyStrategy
from src.sourcing.nearest_warehouse import NearestAvailableStrategy
from src.sourcing.optimization_sourcing import OptimizationStrategy
from src.visualization.charts import plot_metric_comparison
from src.visualization.explain import explain_order
from src.visualization.maps import warehouse_network_map

PROJECT_ROOT = Path(__file__).resolve().parent.parent

TABLE_HEADER = ["Metric", "Nearest", "Greedy", "Optimizer"]


def format_table(metrics: dict) -> str:
    rows = [
        ("Fulfillment Rate", "fulfillment_rate", "{:.4f}"),
        ("Split Rate", "split_rate", "{:.4f}"),
        ("Avg Warehouses / Order", "average_warehouses_per_order", "{:.3f}"),
        ("Avg Distance (km)", "average_distance_km", "{:.2f}"),
        ("Avg Cost / Order", "average_cost_per_order", "{:.2f}"),
        ("Total Cost", "total_estimated_cost", "{:.0f}"),
        ("Single-WH Orders", "single_warehouse_orders", "{:.0f}"),
        ("Unfulfilled Orders", "unfulfilled_order_count", "{:.0f}"),
        ("Avg Split Cost", "average_split_order_cost", "{:.2f}"),
        ("Avg Non-split Cost", "average_nonsplit_order_cost", "{:.2f}"),
    ]
    lines = ["| Metric | Nearest | Greedy | Optimizer |", "| --- | ---: | ---: | ---: |"]
    for label, attr, fmt in rows:
        vals = " | ".join(fmt.format(getattr(metrics[s], attr)) for s in ["NearestAvailable", "Greedy", "Optimizer"])
        lines.append(f"| {label} | {vals} |")
    return "\n".join(lines)


def build_distance_chain(config, warehouses):
    """SIMULATION_FAST -> plain Haversine. REAL_ROUTE -> hybrid Google + cache."""
    mode = config.get("sourcing.mode", "SIMULATION_FAST")
    if mode == "REAL_ROUTE":
        google = None
        if GoogleRoutesProvider.configured():
            google = GoogleRoutesProvider()
        service = RoutingService.build(config, google_provider=google)
        adapter = HybridDistanceAdapter(
            service, candidate_count=int(config.get("routing.candidate_warehouse_count", 5))
        )
        return adapter, lambda order, customer: adapter.build_order_info(order, customer, warehouses)
    return HaversineDistanceProvider(), None


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the sourcing strategy comparison")
    parser.add_argument("--seed", type=int, default=None)
    parser.add_argument("--orders", type=int, default=None)
    parser.add_argument("--explain-orders", type=str, default="1,2,3",
                        help="comma separated 1-based order indices to explain")
    parser.add_argument("--config", type=str, default=None)
    args = parser.parse_args()

    config = load_config(args.config)
    if args.orders:
        config = config.with_overrides({"orders": {"order_count": args.orders}})

    dataset = generate_dataset(config, seed=args.seed)
    write_dataset_to_csv(dataset)

    strategies = [
        NearestAvailableStrategy(),
        GreedyStrategy(),
        OptimizationStrategy(mode=config.get("optimization.mode", "weighted")),
    ]

    distance_provider, routing_builder = build_distance_chain(config, dataset.warehouses)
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

    print(f"\n=== Strategy Comparison (seed={config.get('simulation.seed')}, "
          f"orders={len(dataset.orders)}, warehouses={len(dataset.warehouses)}) ===")
    print(format_table(comparison.metrics))

    base = comparison.metrics["NearestAvailable"]
    opt = comparison.metrics["Optimizer"]
    print("\n=== Optimizer vs Nearest baseline (relative %) ===")
    for label, attr, better_when in [
        ("Split Rate", "split_rate", "lower"),
        ("Avg Cost / Order", "average_cost_per_order", "lower"),
        ("Avg Distance", "average_distance_km", "lower"),
        ("Fulfillment Rate", "fulfillment_rate", "higher"),
    ]:
        va = getattr(base, attr)
        vb = getattr(opt, attr)
        rel = (vb - va) / va * 100 if va else 0.0
        sign = "-" if (rel < 0) == (better_when == "lower") else "+"
        print(f"  {label}: {va:.4f} -> {vb:.4f} ({sign}{abs(rel):.2f}% {'better' if (rel < 0) == (better_when == 'lower') else 'worse'})")

    outputs = PROJECT_ROOT / "data" / "outputs"
    outputs.mkdir(parents=True, exist_ok=True)
    write_order_results(comparison.order_results, outputs / "order_results.csv")
    write_shipment_assignments(comparison.order_results, outputs / "shipment_assignments.csv")
    write_metrics_table(comparison.metrics, outputs / "strategy_metrics.csv")

    charts = plot_metric_comparison(comparison.metrics, outputs / "charts")
    (outputs / "maps").mkdir(parents=True, exist_ok=True)
    warehouse_network_map(dataset.warehouses, outputs / "maps" / "warehouse_network.html")
    print("\nwrote outputs:")
    for f in ["order_results.csv", "shipment_assignments.csv", "strategy_metrics.csv"]:
        print(f"  data/outputs/{f}")
    for c in charts:
        print(f"  {c.relative_to(PROJECT_ROOT)}")
    print("  data/outputs/maps/warehouse_network.html")

    idxs = [int(i) for i in args.explain_orders.split(",") if i.strip()]
    by_order_id: dict[str, dict[str, object]] = {}
    for name, res in comparison.order_results.items():
        for r in res:
            by_order_id.setdefault(r.order_id, {})[name] = r
    explain_idx = [i for i in idxs if 1 <= i <= len(dataset.orders)]
    for idx in explain_idx:
        order = dataset.orders[idx - 1]
        customer = dataset.customer_by_id()[order.customer_id]
        results_by_strategy = by_order_id[order.order_id]
        print("\n" + explain_order(order, customer, results_by_strategy))


if __name__ == "__main__":
    main()

