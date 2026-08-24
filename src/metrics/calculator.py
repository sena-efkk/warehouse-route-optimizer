"""Sprint 16 - KPI / metrics calculation from simulation results."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from src.domain.models import SourcingResult


@dataclass
class StrategyMetrics:
    strategy: str
    total_orders: int
    fulfilled_orders: int
    fulfillment_rate: float
    single_warehouse_orders: int
    split_orders: int
    split_rate: float
    average_warehouses_per_order: float
    max_warehouses_per_order: int
    average_distance_km: float
    total_distance_km: float
    average_cost_per_order: float
    total_estimated_cost: float
    unfulfilled_order_count: int
    unfulfilled_item_count: int
    average_split_order_cost: float
    average_nonsplit_order_cost: float
    split_cost_premium_pct: float
    # v4: SLA/stok riski/kargo paylarinin agregat gorunurlugu (daha once
    # yalnizca canli dashboard plan kartlarinda goruluyordu, CSV'de yoktu)
    average_scarcity_cost: float = 0.0
    average_sla_cost: float = 0.0
    average_holding_cost: float = 0.0
    average_kargo_cost: float = 0.0
    # v5: kritik stok korumasi olay sayilari
    critical_gate_orders: int = 0
    critical_fallback_orders: int = 0

    def as_dict(self) -> dict:
        return {
            "strategy": self.strategy,
            "total_orders": self.total_orders,
            "fulfilled_orders": self.fulfilled_orders,
            "fulfillment_rate": round(self.fulfillment_rate, 4),
            "single_warehouse_orders": self.single_warehouse_orders,
            "split_orders": self.split_orders,
            "split_rate": round(self.split_rate, 4),
            "average_warehouses_per_order": round(self.average_warehouses_per_order, 4),
            "max_warehouses_per_order": self.max_warehouses_per_order,
            "average_distance_km": round(self.average_distance_km, 3),
            "total_distance_km": round(self.total_distance_km, 3),
            "average_cost_per_order": round(self.average_cost_per_order, 2),
            "total_estimated_cost": round(self.total_estimated_cost, 2),
            "unfulfilled_order_count": self.unfulfilled_order_count,
            "unfulfilled_item_count": self.unfulfilled_item_count,
            "average_split_order_cost": round(self.average_split_order_cost, 2),
            "average_nonsplit_order_cost": round(self.average_nonsplit_order_cost, 2),
            "split_cost_premium_pct": round(self.split_cost_premium_pct, 2),
            "average_scarcity_cost": round(self.average_scarcity_cost, 2),
            "average_sla_cost": round(self.average_sla_cost, 2),
            "average_holding_cost": round(self.average_holding_cost, 2),
            "average_kargo_cost": round(self.average_kargo_cost, 2),
            "critical_gate_orders": self.critical_gate_orders,
            "critical_fallback_orders": self.critical_fallback_orders,
        }


def compute_metrics(strategy: str, results: list[SourcingResult]) -> StrategyMetrics:
    total = len(results)
    if total == 0:
        return StrategyMetrics(strategy, 0, 0, 0.0, 0, 0, 0.0, 0.0, 0, 0.0, 0.0, 0.0, 0.0, 0, 0, 0.0, 0.0, 0.0)

    fulfilled = [r for r in results if r.fulfilled]
    split = [r for r in results if r.split]
    nonsplit = [r for r in results if not r.split]
    unfulfilled_units = sum(i.quantity for r in results for i in r.unfulfilled_items)

    avg_split_cost = float(np.mean([r.estimated_cost for r in split])) if split else 0.0
    avg_nonsplit_cost = float(np.mean([r.estimated_cost for r in nonsplit])) if nonsplit else 0.0
    premium = (avg_split_cost - avg_nonsplit_cost) / avg_nonsplit_cost * 100 if avg_nonsplit_cost > 0 else 0.0

    return StrategyMetrics(
        strategy=strategy,
        total_orders=total,
        fulfilled_orders=len(fulfilled),
        fulfillment_rate=len(fulfilled) / total,
        single_warehouse_orders=len(nonsplit),
        split_orders=len(split),
        split_rate=len(split) / total,
        average_warehouses_per_order=float(np.mean([r.warehouse_count for r in results])),
        max_warehouses_per_order=max(r.warehouse_count for r in results),
        average_distance_km=float(np.mean([r.total_distance for r in results])),
        total_distance_km=float(np.sum([r.total_distance for r in results])),
        average_cost_per_order=float(np.mean([r.estimated_cost for r in results])),
        total_estimated_cost=float(np.sum([r.estimated_cost for r in results])),
        unfulfilled_order_count=sum(1 for r in results if not r.fulfilled),
        unfulfilled_item_count=unfulfilled_units,
        average_split_order_cost=avg_split_cost,
        average_nonsplit_order_cost=avg_nonsplit_cost,
        split_cost_premium_pct=premium,
        average_scarcity_cost=float(np.mean([r.total_scarcity_cost for r in results])),
        average_sla_cost=float(np.mean([r.total_sla_cost for r in results])),
        average_holding_cost=float(np.mean([r.total_holding_cost for r in results])),
        average_kargo_cost=float(np.mean([r.total_kargo_cost for r in results])),
        critical_gate_orders=sum(1 for r in results if r.critical_gate_applied),
        critical_fallback_orders=sum(1 for r in results if r.critical_fallback_used),
    )


def compare_metric(strategy_a: StrategyMetrics, strategy_b: StrategyMetrics, metric: str) -> float:
    """Relative improvement of B over A for a metric where lower is better."""
    va = getattr(strategy_a, metric)
    vb = getattr(strategy_b, metric)
    if va == 0:
        return 0.0
    return (va - vb) / va * 100.0
