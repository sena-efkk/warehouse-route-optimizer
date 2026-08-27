"""Faz 0 - her sourcing stratejisinin uymak ZORUNDA oldugu sozlesme.

Bu testler tek tek stratejilerin davranisini degil, HEPSININ paylastigi
degismezleri kontrol eder. Yeni bir strateji eklendiginde (ornek: HybrisV2)
listeye eklenir ve ayni degismezler otomatik uygulanir.

Kontrol edilen degismezler:
  K1  strateji ctx.inventory'yi MUTATE ETMEZ (tuketimi engine uygular)
  K2  hicbir atama depodaki ATP'yi asamaz (stok negatife dusemez)
  K3  KORUNUM: atanan + karsilanamayan = talep  (birim duzeyinde)
  K4  fulfilled bayragi unfulfilled_items ile tutarli
  K5  ayni depo iki kez sevkiyat almaz (sevkiyat = depo basina tek)
  K6  raporlanan estimated_cost, bilesenlerin toplamiyla tutarli
  K7  atanan miktarlar pozitif (0 adetlik sevkiyat satiri uretilmez)

K3 ozellikle onemli: bugun HICBIR test bunu kontrol etmiyordu ve miktar
bazli bolme yapan bir stratejide en olasi hata sinifi tam budur.
"""

from __future__ import annotations

from datetime import datetime

import pytest

from src.config.config import load_config
from src.distance.haversine import HaversineDistanceProvider
from src.domain.models import (
    Customer,
    InventoryRecord,
    Order,
    OrderItem,
    Product,
    Warehouse,
)
from src.simulation.cost import CostModel
from src.simulation.inventory import InventoryState
from src.sourcing.base import SourcingContext
from src.sourcing.greedy_sourcing import GreedyStrategy
from src.sourcing.nearest_warehouse import NearestAvailableStrategy
from src.sourcing.optimization_sourcing import OptimizationStrategy


def _strategies():
    return [
        NearestAvailableStrategy(),
        GreedyStrategy(),
        OptimizationStrategy(mode="weighted"),
        OptimizationStrategy(mode="warehouse_count_first"),
    ]


def _ids():
    return ["nearest", "greedy", "optimizer-weighted", "optimizer-count-first"]


# --------------------------------------------------------------------------
# test dunyalari: her biri farkli bir stok topolojisi zorlar
# --------------------------------------------------------------------------

def _world(name: str) -> dict:
    warehouses = [
        Warehouse("W1", "Hub", 40.20, 29.10, "HUB"),
        Warehouse("W2", "Sat A", 40.25, 29.15, "SATELLITE"),
        Warehouse("W3", "Sat B", 40.60, 29.50, "SATELLITE"),
    ]
    products = {
        "SKU1": Product("SKU1", "TEKSTIL", "A", 0.9, 1.0, 1.0, 1.0, 100.0, 50.0),
        "SKU2": Product("SKU2", "EV", "B", 0.5, 2.0, 2.0, 1.0, 200.0, 90.0),
        "SKU3": Product("SKU3", "SPOR", "C", 0.2, 0.5, 0.5, 1.0, 60.0, 25.0),
    }
    customer = Customer("C1", 40.19, 29.05, "TEST")

    if name == "tek_depo_hepsini_karsilar":
        records = [
            InventoryRecord("W1", "SKU1", 10),
            InventoryRecord("W1", "SKU2", 10),
            InventoryRecord("W2", "SKU1", 1),
        ]
        items = [("SKU1", 2), ("SKU2", 3)]
    elif name == "bolme_zorunlu":
        records = [
            InventoryRecord("W1", "SKU1", 5),
            InventoryRecord("W2", "SKU2", 5),
            InventoryRecord("W3", "SKU3", 5),
        ]
        items = [("SKU1", 2), ("SKU2", 2), ("SKU3", 2)]
    elif name == "kismi_karsilama":
        # talep 8, tum agda toplam 5 -> 3 birim karsilanamaz
        records = [
            InventoryRecord("W1", "SKU1", 3),
            InventoryRecord("W2", "SKU1", 2),
        ]
        items = [("SKU1", 8)]
    elif name == "hic_stok_yok":
        records = [InventoryRecord("W1", "SKU2", 5)]
        items = [("SKU1", 2)]
    elif name == "tam_beraberlik":
        # uc depo da birebir ayni stogu tutuyor -> tie-break devrede
        records = [
            InventoryRecord("W1", "SKU1", 4),
            InventoryRecord("W2", "SKU1", 4),
            InventoryRecord("W3", "SKU1", 4),
        ]
        items = [("SKU1", 4)]
    else:
        raise AssertionError(f"bilinmeyen dunya: {name}")

    config = load_config()
    inventory = InventoryState(records)
    ctx = SourcingContext(
        warehouses=warehouses,
        inventory=inventory,
        distance_provider=HaversineDistanceProvider(),
        cost_model=CostModel(config),
        config=config,
        products=products,
        customer=customer,
    )
    order = Order("O1", "C1", datetime(2025, 1, 1), [OrderItem(s, q) for s, q in items])
    return {"ctx": ctx, "order": order, "customer": customer, "inventory": inventory}


WORLDS = [
    "tek_depo_hepsini_karsilar",
    "bolme_zorunlu",
    "kismi_karsilama",
    "hic_stok_yok",
    "tam_beraberlik",
]


@pytest.mark.parametrize("strategy", _strategies(), ids=_ids())
@pytest.mark.parametrize("world_name", WORLDS)
class TestSourcingContract:
    def test_k1_envanteri_mutate_etmez(self, strategy, world_name):
        w = _world(world_name)
        before = w["inventory"].snapshot()
        strategy.source(w["order"], w["customer"], w["ctx"])
        assert w["inventory"].snapshot() == before, (
            "strateji ctx.inventory'yi degistirdi; tuketimi SimulationEngine uygular"
        )

    def test_k2_atama_atp_asmaz(self, strategy, world_name):
        w = _world(world_name)
        result = strategy.source(w["order"], w["customer"], w["ctx"])
        for a in result.assignments:
            for item in a.items:
                atp = w["inventory"].atp(a.warehouse_id, item.sku)
                assert item.quantity <= atp, (
                    f"{a.warehouse_id}/{item.sku}: {item.quantity} atandi ama ATP {atp}"
                )

    def test_k3_korunum_atanan_arti_karsilanamayan_esittir_talep(self, strategy, world_name):
        w = _world(world_name)
        result = strategy.source(w["order"], w["customer"], w["ctx"])
        atanan = sum(i.quantity for a in result.assignments for i in a.items)
        karsilanamayan = sum(i.quantity for i in result.unfulfilled_items)
        assert atanan + karsilanamayan == w["order"].total_units, (
            f"korunum bozuldu: {atanan} + {karsilanamayan} != {w['order'].total_units}"
        )

    def test_k4_fulfilled_bayragi_tutarli(self, strategy, world_name):
        w = _world(world_name)
        result = strategy.source(w["order"], w["customer"], w["ctx"])
        assert result.fulfilled == (not result.unfulfilled_items)

    def test_k5_depo_basina_tek_sevkiyat(self, strategy, world_name):
        w = _world(world_name)
        result = strategy.source(w["order"], w["customer"], w["ctx"])
        ids = [a.warehouse_id for a in result.assignments]
        assert len(ids) == len(set(ids)), f"ayni depo iki sevkiyat aldi: {ids}"

    def test_k7_sifir_adetlik_atama_yok(self, strategy, world_name):
        w = _world(world_name)
        result = strategy.source(w["order"], w["customer"], w["ctx"])
        for a in result.assignments:
            assert a.items, f"{a.warehouse_id}: bos sevkiyat uretildi"
            for item in a.items:
                assert item.quantity > 0, f"{a.warehouse_id}/{item.sku}: 0 adetlik satir"


@pytest.mark.parametrize("strategy", _strategies(), ids=_ids())
def test_k6_raporlanan_maliyet_bilesenlerin_toplami(strategy):
    """estimated_cost = sevkiyat maliyetleri + split cezasi + karsilanamama cezasi."""
    w = _world("bolme_zorunlu")
    ctx = w["ctx"]
    result = strategy.source(w["order"], w["customer"], ctx)

    beklenen = sum(a.estimated_cost for a in result.assignments)
    beklenen += ctx.cost_model.split_cost(len(result.assignments))
    if result.unfulfilled_items:
        beklenen += ctx.cost_model.unfulfilled_penalty(result.unfulfilled_items)

    assert result.estimated_cost == pytest.approx(round(beklenen, 2), abs=0.02)


def test_d1_regresyon_plan_ve_sonuc_maliyeti_ayni_split_cezasini_kullanir():
    """D1 REGRESYONU - capraz modul tutarliligi.

    Ayni 3 depolu dagitim icin:
      - plan_generator.FulfillmentPlan.total_cost
      - CostModel.order_logistics_cost (SourcingResult.estimated_cost'un kaynagi)
    ayni split cezasini uygulamak zorunda.

    Hata oncesi durum: order_logistics_cost cezayi BIR kez, plan_generator
    (n-1) kez ekliyordu -> 3 sevkiyatta 15 birim sapma. Optimizer 30'u minimize
    ederken tablo 15 raporluyordu.
    """
    from src.sourcing.base import build_assignment
    from src.sourcing.plan_generator import _plan_from_assignments

    w = _world("bolme_zorunlu")
    ctx, order, customer = w["ctx"], w["order"], w["customer"]

    # her satiri farkli bir depoya sabitle -> tam 3 sevkiyat
    allocations = {
        "W1": [OrderItem("SKU1", 2)],
        "W2": [OrderItem("SKU2", 2)],
        "W3": [OrderItem("SKU3", 2)],
    }

    plan = _plan_from_assignments(order, customer, ctx, allocations, "COMBINATION")
    assert plan.shipments == 3

    assignments = [
        build_assignment(ctx, customer, wid, items, order)
        for wid, items in allocations.items()
    ]
    sonuc_maliyeti = ctx.cost_model.order_logistics_cost(assignments)

    assert plan.split_cost == pytest.approx(ctx.cost_model.split_penalty * 2), (
        "plan_generator split cezasini (n-1) kez uygulamali"
    )
    assert sonuc_maliyeti == pytest.approx(plan.total_cost, abs=0.05), (
        f"capraz modul sapmasi: plan={plan.total_cost} vs sonuc={sonuc_maliyeti}"
    )


def test_split_cost_tek_kaynak():
    """split_cost tum cagiranlar icin ayni formulu vermeli: penalty x (n-1)."""
    cost = CostModel(load_config())
    p = cost.split_penalty
    assert cost.split_cost(0) == 0.0
    assert cost.split_cost(1) == 0.0
    assert cost.split_cost(2) == pytest.approx(p)
    assert cost.split_cost(3) == pytest.approx(2 * p)
    assert cost.split_cost(5) == pytest.approx(4 * p)
