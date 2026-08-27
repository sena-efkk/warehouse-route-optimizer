"""Faz 0 - tekrar uretilebilirlik (determinizm) testleri.

Akademik bir calismada "ayni seed -> ayni sonuc" garanti edilmek ZORUNDA.
Bu testler iki ayri riski hedefler:

  D-1  Veri uretimi deterministik mi? (ayni seed -> ayni dataset)
  D-2  Sourcing deterministik mi? (ayni girdi -> ayni karar)
       Ozellikle CP-SAT: solver.parameters.num_search_workers = 4 ile
       coklu is parcacigi kullaniliyor. Esit-optimal cozumler arasinda
       farkli secim yapmasi mumkundur - bu testin isi tam olarak bunu
       ortaya cikarmak.
  D-3  Beraberlik durumunda karar kararli mi? (tie-break)
"""

from __future__ import annotations

from datetime import datetime

import pytest

from src.config.config import load_config
from src.data_generation.pipeline import generate_dataset
from src.distance.haversine import HaversineDistanceProvider
from src.domain.models import (
    Customer,
    InventoryRecord,
    Order,
    OrderItem,
    Product,
    Warehouse,
)
from src.simulation.comparison import run_comparison
from src.simulation.cost import CostModel
from src.simulation.inventory import InventoryState
from src.sourcing.base import SourcingContext
from src.sourcing.greedy_sourcing import GreedyStrategy
from src.sourcing.nearest_warehouse import NearestAvailableStrategy
from src.sourcing.optimization_sourcing import OptimizationStrategy

SMALL = {"orders": {"order_count": 40}, "products": {"product_count": 40}, "customers": {"customer_count": 120}}


@pytest.fixture(scope="module")
def small_config():
    return load_config().with_overrides(SMALL)


class TestVeriUretimiDeterminizmi:
    """D-1: ayni seed ayni dataset'i uretmeli."""

    def test_ayni_seed_ayni_siparisler(self, small_config):
        a = generate_dataset(small_config, seed=7)
        b = generate_dataset(small_config, seed=7)
        assert [o.order_id for o in a.orders] == [o.order_id for o in b.orders]
        assert [
            (o.order_id, i.sku, i.quantity) for o in a.orders for i in o.items
        ] == [
            (o.order_id, i.sku, i.quantity) for o in b.orders for i in o.items
        ]

    def test_ayni_seed_ayni_stok(self, small_config):
        a = generate_dataset(small_config, seed=7)
        b = generate_dataset(small_config, seed=7)
        assert a.inventory_state().snapshot() == b.inventory_state().snapshot()

    def test_farkli_seed_farkli_dataset(self, small_config):
        a = generate_dataset(small_config, seed=7)
        b = generate_dataset(small_config, seed=8)
        assert a.inventory_state().snapshot() != b.inventory_state().snapshot()


class TestSourcingDeterminizmi:
    """D-2: ayni dataset uzerinde iki kosu ayni metrikleri vermeli."""

    def test_kosu_tekrari_ayni_metrikleri_verir(self, small_config):
        dataset = generate_dataset(small_config, seed=7)
        provider = HaversineDistanceProvider()
        strategies = [
            NearestAvailableStrategy(),
            GreedyStrategy(),
            OptimizationStrategy(mode="weighted"),
        ]

        def kosu():
            return run_comparison(
                small_config,
                dataset.warehouses,
                dataset.customers,
                dataset.orders,
                dataset.inventory_state(),
                strategies,
                provider,
                products=dataset.products,
            )

        birinci, ikinci = kosu(), kosu()
        for name in birinci.metrics:
            assert birinci.metrics[name].as_dict() == ikinci.metrics[name].as_dict(), (
                f"{name}: ayni girdiyle iki kosu farkli metrik uretti"
            )

    def test_optimizer_ayni_atamayi_tekrar_uretir(self, small_config):
        """CP-SAT coklu is parcacigi riski: esit-optimal cozumler arasinda
        secim kosudan kosuya degismemeli."""
        dataset = generate_dataset(small_config, seed=7)
        provider = HaversineDistanceProvider()
        strategy = OptimizationStrategy(mode="weighted")
        customers = {c.customer_id: c for c in dataset.customers}
        products = {p.sku: p for p in dataset.products}

        def atamalar():
            inventory = dataset.inventory_state()
            out = []
            for order in sorted(dataset.orders, key=lambda o: o.created_at):
                ctx = SourcingContext(
                    warehouses=dataset.warehouses,
                    inventory=inventory,
                    distance_provider=provider,
                    cost_model=CostModel(small_config),
                    config=small_config,
                    products=products,
                    customer=customers[order.customer_id],
                )
                r = strategy.source(order, customers[order.customer_id], ctx)
                out.append(
                    (
                        order.order_id,
                        tuple(sorted(
                            (a.warehouse_id, i.sku, i.quantity)
                            for a in r.assignments for i in a.items
                        )),
                    )
                )
                for a in r.assignments:
                    for i in a.items:
                        inventory.consume(a.warehouse_id, i.sku, i.quantity)
            return out

        assert atamalar() == atamalar(), "optimizer ayni girdide farkli atama uretti"


class TestBeraberlikKararliligi:
    """D-3: tam beraberlik durumunda secim kararli olmali.

    md §17.1'in simulasyon tarafindaki karsiligi: Hybris'te kazananı HashMap
    iterasyonu (PK) belirliyor. Bizim tarafta bu belirsizlik OLMAMALI.
    """

    def _dunya(self):
        # uc depo musteriye ESIT mesafede ve ayni stokta
        warehouses = [
            Warehouse("WA", "A", 40.30, 29.00, "SATELLITE"),
            Warehouse("WB", "B", 40.10, 29.00, "SATELLITE"),
            Warehouse("WC", "C", 40.20, 29.10, "SATELLITE"),
        ]
        inventory = InventoryState(
            [InventoryRecord(w.warehouse_id, "SKU1", 5) for w in warehouses]
        )
        config = load_config()
        ctx = SourcingContext(
            warehouses=warehouses,
            inventory=inventory,
            distance_provider=HaversineDistanceProvider(),
            cost_model=CostModel(config),
            config=config,
            products={"SKU1": Product("SKU1", "TEKSTIL", "A", 0.9, 1.0, 1.0, 1.0, 100.0, 50.0)},
            customer=Customer("C1", 40.20, 29.00, "TEST"),
        )
        order = Order("O1", "C1", datetime(2025, 1, 1), [OrderItem("SKU1", 3)])
        return ctx, order

    @pytest.mark.parametrize(
        "strategy",
        [NearestAvailableStrategy(), GreedyStrategy(), OptimizationStrategy()],
        ids=["nearest", "greedy", "optimizer"],
    )
    def test_beraberlikte_ayni_depo_secilir(self, strategy):
        ctx, order = self._dunya()
        secimler = {
            tuple(sorted(a.warehouse_id for a in strategy.source(order, ctx.customer, ctx).assignments))
            for _ in range(5)
        }
        assert len(secimler) == 1, f"beraberlikte karar kararsiz: {secimler}"
