"""Sprint 22 - CSV exports for Power BI / Tableau / notebooks."""

from __future__ import annotations

import csv
from pathlib import Path

from src.domain.models import SourcingResult


def write_order_results(results: dict[str, list[SourcingResult]], path: str | Path) -> None:
    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.writer(fh)
        writer.writerow(
            [
                "order_id",
                "strategy",
                "warehouse_count",
                "total_distance_km",
                "estimated_cost",
                "fulfilled",
                "unfulfilled_units",
                "scarcity_cost",
                "sla_cost",
                "holding_cost",
                "kargo_cost",
                "critical_gate_applied",
                "critical_fallback_used",
            ]
        )
        for strategy, results_list in results.items():
            for r in results_list:
                writer.writerow(
                    [
                        r.order_id,
                        strategy,
                        r.warehouse_count,
                        round(r.total_distance, 3),
                        r.estimated_cost,
                        int(r.fulfilled),
                        sum(i.quantity for i in r.unfulfilled_items),
                        r.total_scarcity_cost,
                        r.total_sla_cost,
                        r.total_holding_cost,
                        r.total_kargo_cost,
                        int(r.critical_gate_applied),
                        int(r.critical_fallback_used),
                    ]
                )


def write_shipment_assignments(results: dict[str, list[SourcingResult]], path: str | Path) -> None:
    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.writer(fh)
        writer.writerow(
            [
                "order_id",
                "strategy",
                "warehouse_id",
                "sku",
                "quantity",
                "distance_km",
                "estimated_cost",
                "atana_kargo",
                "hesaplanan_desi",
                "kargo_maliyeti",
                "teslimat_taahhudu",
                "kargo_kaynak",
            ]
        )
        for strategy, results_list in results.items():
            for r in results_list:
                for a in r.assignments:
                    for item in a.items:
                        writer.writerow(
                            [
                                r.order_id,
                                strategy,
                                a.warehouse_id,
                                item.sku,
                                item.quantity,
                                round(a.distance_km, 3),
                                round(a.estimated_cost, 2),
                                a.atana_kargo,
                                a.hesaplanan_desi,
                                round(a.kargo_maliyeti, 2),
                                a.teslimat_taahhudu,
                                a.kargo_kaynak,
                            ]
                        )


def write_metrics_table(metrics_by_strategy: dict, path: str | Path) -> None:
    import pandas as pd

    rows = [m.as_dict() for m in metrics_by_strategy.values()]
    pd.DataFrame(rows).to_csv(path, index=False, encoding="utf-8-sig")


def write_scenario_comparison(scenario_results: dict[str, dict[str, object]], path: str | Path) -> None:
    import pandas as pd

    rows = []
    for scenario, metrics_by_strategy in scenario_results.items():
        for strategy, metrics in metrics_by_strategy.items():
            row = {"scenario": scenario, **metrics.as_dict()}
            rows.append(row)
    pd.DataFrame(rows).to_csv(path, index=False, encoding="utf-8-sig")


def write_monte_carlo_summary(summary, path: str | Path) -> None:
    import pandas as pd

    pd.DataFrame(summary.to_records()).to_csv(path, index=False, encoding="utf-8-sig")
