"""Sprint 2-7 orchestrator - build the synthetic dataset and write CSVs.

Usage:
    python scripts/generate_data.py [--seed 42] [--config config/simulation.yaml]
"""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import argparse

from src.config.config import load_config
from src.data_generation.pipeline import generate_dataset, write_dataset_to_csv


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate synthetic dataset")
    parser.add_argument("--seed", type=int, default=None, help="random seed (default: config)")
    parser.add_argument("--config", type=str, default=None, help="path to simulation.yaml")
    args = parser.parse_args()

    config = load_config(args.config)
    dataset = generate_dataset(config, seed=args.seed)
    write_dataset_to_csv(dataset)

    print(f"warehouses : {len(dataset.warehouses)}")
    print(f"products   : {len(dataset.products)}")
    print(f"customers  : {len(dataset.customers)}")
    print(f"orders     : {len(dataset.orders)}")
    print(f"inventory  : {len(dataset.inventory_records)} records")
    print(f"copurchase : {len(dataset.copurchase_rules)} rules")


if __name__ == "__main__":
    main()

