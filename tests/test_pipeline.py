"""Pipeline + metrics + explainability tests."""

from __future__ import annotations

from src.data_generation.pipeline import generate_dataset
from src.domain.models import Customer
from src.metrics.calculator import compute_metrics
from src.sourcing.greedy_sourcing import GreedyStrategy
from src.visualization.explain import explain_order
from src.distance.haversine import HaversineDistanceProvider
from src.simulation.engine import SimulationEngine


class TestMetrics:
    def test_metrics_consistency(self, dataset, config):
        order = dataset.orders[0]
        customer = dataset.customer_by_id()[order.customer_id]
        engine = SimulationEngine(
            config, dataset.warehouses, dataset.customers, dataset.orders[:50],
            dataset.inventory_state(), HaversineDistanceProvider(),
        )
        run = engine.run(GreedyStrategy())
        metrics = compute_metrics("Greedy", list(run.results.values()))
        assert metrics.total_orders == 50
        assert metrics.fulfilled_orders + metrics.unfulfilled_order_count == 50
        assert metrics.split_orders + metrics.single_warehouse_orders == 50
        assert 0.0 <= metrics.split_rate <= 1.0
        assert metrics.average_cost_per_order >= 0
        assert metrics.average_warehouses_per_order >= 1 or metrics.unfulfilled_order_count == 50

    def test_explain_output_contains_basket_and_assignments(self, dataset, config):
        order = dataset.orders[0]
        customer = dataset.customer_by_id()[order.customer_id]
        engine = SimulationEngine(
            config, dataset.warehouses, dataset.customers, [order],
            dataset.inventory_state(), HaversineDistanceProvider(),
        )
        run = engine.run(GreedyStrategy())
        text = explain_order(order, customer, {"Greedy": run.results[order.order_id]})
        assert order.order_id in text
        assert "Greedy" in text
        assert any(sku in text for item in order.items for sku in [item.sku])


class TestDataset:
    def test_dataset_has_expected_counts(self, config):
        d = generate_dataset(config, seed=1)
        assert len(d.warehouses) == 26
        assert len(d.products) == 200
        assert len(d.customers) == 6000
        assert len(d.orders) == 5000
        assert len(d.inventory_records) > 1000
        assert all(w.latitude != 0 for w in d.warehouses)

    def test_all_orders_have_customer_and_items(self, config):
        d = generate_dataset(config, seed=1)
        for o in d.orders:
            assert o.customer_id in {c.customer_id for c in d.customers}
            assert len(o.items) >= 1

    def test_abc_segments_respected(self, config):
        d = generate_dataset(config, seed=1)
        counts = {"A": 0, "B": 0, "C": 0}
        for p in d.products:
            counts[p.abc_segment] += 1
        assert counts["A"] == 40  # 20% of 200
        assert counts["B"] == 60  # 30%
        assert counts["C"] == 100  # 50%
