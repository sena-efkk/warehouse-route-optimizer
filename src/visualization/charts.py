"""Sprint 20 - static charts (matplotlib, no display backend required)."""

from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from src.metrics.calculator import StrategyMetrics


def _style_ax(ax, title: str, ylabel: str) -> None:
    ax.set_title(title, fontsize=12)
    ax.set_ylabel(ylabel, fontsize=10)
    ax.grid(axis="y", alpha=0.3)


def plot_metric_comparison(
    metrics_by_strategy: dict[str, StrategyMetrics],
    outdir: str | Path,
) -> list[Path]:
    """Bar charts for the core KPIs across strategies."""
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    names = list(metrics_by_strategy.keys())
    x = np.arange(len(names))
    width = 0.55
    written: list[Path] = []

    definitions = [
        ("split_rate", "Split Rate by Strategy", "% of orders split", 1.0, "{:.1%}"),
        ("average_cost_per_order", "Average Cost per Order", "cost units", 1.0, "{:.1f}"),
        ("average_warehouses_per_order", "Avg Warehouses per Order", "count", 1.0, "{:.2f}"),
        ("average_distance_km", "Avg Distance per Order", "km", 1.0, "{:.1f}"),
        ("fulfillment_rate", "Fulfillment Rate by Strategy", "rate", 1.0, "{:.1%}"),
        ("total_estimated_cost", "Total Estimated Cost", "cost units", 1e-6, "{:.0f}"),
    ]

    for attr, title, ylabel, scale, fmt in definitions:
        fig, ax = plt.subplots(figsize=(7, 4))
        values = [getattr(metrics_by_strategy[n], attr) * scale for n in names]
        bars = ax.bar(x, values, width, color=["#4C72B0", "#DD8452", "#55A868"])
        ax.set_xticks(x)
        ax.set_xticklabels(names)
        for bar, v in zip(bars, values):
            ax.text(bar.get_x() + bar.get_width() / 2, bar.get_height(), fmt.format(v),
                    ha="center", va="bottom", fontsize=9)
        _style_ax(ax, title, ylabel)
        fig.tight_layout()
        out = outdir / f"chart_{attr}.png"
        fig.savefig(out, dpi=130)
        plt.close(fig)
        written.append(out)
    return written


def plot_scenario_comparison(
    scenario_results: dict[str, dict[str, StrategyMetrics]],
    outdir: str | Path,
) -> Path:
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    scenarios = list(scenario_results.keys())
    strategies = list(next(iter(scenario_results.values())).keys())
    palette = ["#4C72B0", "#DD8452", "#55A868"]
    fig, axes = plt.subplots(2, 3, figsize=(16, 9))
    titles = [
        ("split_rate", "Split Rate", "{:.1%}"),
        ("average_cost_per_order", "Avg Cost/Order", "{:.1f}"),
        ("average_warehouses_per_order", "Avg Warehouses/Order", "{:.2f}"),
        ("average_distance_km", "Avg Distance (km)", "{:.1f}"),
        ("fulfillment_rate", "Fulfillment Rate", "{:.1%}"),
        ("total_estimated_cost", "Total Cost", "{:.0f}"),
    ]
    x = np.arange(len(scenarios))
    for ax, (attr, title, fmt) in zip(axes.flat, titles):
        for i, strat in enumerate(strategies):
            values = [getattr(scenario_results[s][strat], attr) for s in scenarios]
            ax.bar(x + i * 0.25, values, 0.25, label=strat, color=palette[i])
        ax.set_xticks(x + 0.25)
        ax.set_xticklabels(scenarios, rotation=20, ha="right", fontsize=8)
        ax.set_title(title, fontsize=10)
        ax.grid(axis="y", alpha=0.3)
    axes.flat[0].legend(fontsize=8)
    fig.tight_layout()
    out = outdir / "chart_scenario_comparison.png"
    fig.savefig(out, dpi=130)
    plt.close(fig)
    return out


def plot_monte_carlo(summary, outdir: str | Path) -> Path:
    """Mean + std bars per strategy for key metrics (error bars)."""
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    strategies = list(summary.data.keys())
    palette = ["#4C72B0", "#DD8452", "#55A868"]
    fig, axes = plt.subplots(2, 3, figsize=(16, 9))
    target = ["fulfillment_rate", "split_rate", "average_warehouses_per_order", "average_distance_km", "average_cost_per_order", "total_estimated_cost"]
    x = np.arange(len(strategies))
    for ax, metric in zip(axes.flat, target):
        means = [summary.data[s][metric][0] for s in strategies]
        stds = [summary.data[s][metric][1] for s in strategies]
        ax.bar(x, means, 0.5, yerr=stds, capsize=6, color=palette)
        ax.set_xticks(x)
        ax.set_xticklabels(strategies, fontsize=8)
        ax.set_title(metric, fontsize=10)
        ax.grid(axis="y", alpha=0.3)
    fig.tight_layout()
    out = outdir / "chart_monte_carlo.png"
    fig.savefig(out, dpi=130)
    plt.close(fig)
    return out
