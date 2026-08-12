"""Explain a single order across strategies (Sprint 21 / 34).

Usage:
    python scripts/explain_order.py ORD00042 [--seed 42]
"""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import argparse
import sys

from src.config.config import load_config
from src.data_generation.pipeline import generate_dataset
from src.distance.haversine import HaversineDistanceProvider
from src.simulation.engine import SimulationEngine
from src.sourcing.greedy_sourcing import GreedyStrategy
from src.sourcing.nearest_warehouse import NearestAvailableStrategy
from src.sourcing.optimization_sourcing import OptimizationStrategy
from src.visualization.explain import explain_order
from src.visualization.maps import order_shipment_map


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("order_id", type=str)
    parser.add_argument("--seed", type=int, default=None)
    parser.add_argument("--map", type=str, default=None, help="output html map path")
    args = parser.parse_args()

    config = load_config()
    dataset = generate_dataset(config, seed=args.seed)
    order = next((o for o in dataset.orders if o.order_id == args.order_id), None)
    if order is None:
        print(f"order {args.order_id} not found"); sys.exit(1)
    customer = dataset.customer_by_id()[order.customer_id]

    distance_provider = HaversineDistanceProvider()
    warehouse_by_id = {w.warehouse_id: w for w in dataset.warehouses}
    results = {}
    assignments = {}
    for strategy in [
        NearestAvailableStrategy(),
        GreedyStrategy(),
        OptimizationStrategy(mode=config.get("optimization.mode", "weighted")),
    ]:
        engine = SimulationEngine(
            config, dataset.warehouses, dataset.customers, [order],
            dataset.inventory_state(), distance_provider,
        )
        run = engine.run(strategy)
        result = run.results[order.order_id]
        results[strategy.name] = result
        assignments[strategy.name] = result.assignments

    print(explain_order(order, customer, results))

    if args.map:
        maps_dir = args.map
        for name, a in assignments.items():
            order_shipment_map(
                order, customer, a, dataset.warehouses, warehouse_by_id,
                out_path=maps_dir.replace(".html", f"_{name}.html"),
            )
        print(f"maps written for {list(assignments.keys())}")


if __name__ == "__main__":
    main()

