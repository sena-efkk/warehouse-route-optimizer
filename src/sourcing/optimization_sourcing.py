"""Sprint 11-12 - mathematical optimization sourcing (OR-Tools CP-SAT).

Decision variables (per order):
    y[w]     : 1 if warehouse w is used
    x[w,l]   : units of line l shipped from warehouse w
    z[w,l]   : 1 if line l is (partially) shipped from warehouse w
    s[l]     : unfulfilled units of line l

Constraints:
    sum_w x[w,l] + s[l] == demand[l]      (demand coverage)
    x[w,l] <= stock[w,l]                  (inventory bound)
    x[w,l] <= demand[l] * z[w,l]          (line usage indicator)
    z[w,l] <= y[w]                        (no shipments from unused warehouse)
    sum_w y[w] <= max_warehouses_per_order

Objective (weighted mode):
    min  sum_w y[w]*(fixed_cost + km*w_km + minutes*w_min + carrier_ship_fee)
       + sum_{w,l} z[w,l]*handling_cost
       + sum_{w,l} x[w,l]*(holding_cost + carrier_desi_rate*unit_desi[l])
       + split_penalty * max(0, sum_w y[w] - 1)
       + sum_l s[l] * unfulfilled_penalty_per_unit

The carrier term is LINEARIZED: tariff(desi) = (base - per_desi) + per_desi*desi,
so a shipment pays the fixed part and every unit pays the marginal desi rate.
See the inline note at carrier_ship_fee for the approximation's limit.

Mode "warehouse_count_first" is a true two-phase lexicographic solve:
    1) minimize unfulfilled then warehouse count
    2) fix that warehouse count, minimize logistics cost

All coefficients are simulation parameters from simulation.yaml.
"""

from __future__ import annotations

from src.domain.models import Customer, Order, OrderItem, ShipmentAssignment, SourcingResult
from src.sourcing.base import SourcingContext, SourcingStrategy
from src.sourcing.critical_stock import CriticalStockPolicy


class OptimizationStrategy(SourcingStrategy):
    name = "Optimizer"

    def __init__(self, mode: str | None = None):
        self.mode = mode  # None -> config value

    def source(self, order: Order, customer: Customer, ctx: SourcingContext) -> SourcingResult:
        from ortools.sat.python import cp_model  # imported lazily; hard dependency

        cost = ctx.cost_model
        require_full_line = bool(ctx.config.get("sourcing.require_full_line", True))
        max_warehouses = int(ctx.config.get("sourcing.max_warehouses_per_order", 5))
        mode = self.mode or ctx.config.get("optimization.mode", "weighted")
        policy = CriticalStockPolicy(ctx.config)

        needed_skus = {i.sku for i in order.items}
        candidates = [
            w
            for w in ctx.warehouses
            if any(ctx.inventory.get(w.warehouse_id, sku) > 0 for sku in needed_skus)
        ]

        lines = list(order.items)
        line_demand = [i.quantity for i in lines]
        stock = {
            (w.warehouse_id, idx): ctx.inventory.get(w.warehouse_id, item.sku)
            for w in candidates
            for idx, item in enumerate(lines)
        }
        # headroom above safety stock: consuming beyond this triggers the
        # soft scarcity penalty (ABC-weighted)
        headroom = {
            (w.warehouse_id, idx): max(0, ctx.inventory.get(w.warehouse_id, item.sku) - ctx.inventory.safety_stock(w.warehouse_id, item.sku))
            for w in candidates
            for idx, item in enumerate(lines)
        }
        distance = {w.warehouse_id: ctx.distance_km(w.warehouse_id, customer) for w in candidates}
        duration = {w.warehouse_id: ctx.duration_minutes(w.warehouse_id) for w in candidates}
        toll = {w.warehouse_id: (ctx.toll_cost(w.warehouse_id) if ctx.toll_cost(w.warehouse_id) is not None else cost.toll_default) for w in candidates}
        sla = {
            w.warehouse_id: cost.sla_penalty(duration[w.warehouse_id], order.service_level)
            for w in candidates
        }
        holding_unit = {
            (w.warehouse_id, idx): ctx.inventory.unit_inventory_cost(w.warehouse_id, item.sku) * cost.inventory_holding_per_unit
            for w in candidates
            for idx, item in enumerate(lines)
        }
        # v5: kritik stok mesafe kapisi - kritik (esik alti) depo, tipine gore
        # radius_km disindaki musteriler icin o SKU satirinda devre disidir.
        # Bir satirin hic acik alternatifi yoksa kapı o satır icin gevser
        # (fallback) ve kritik depo kullanimi yuksek soft ceza oder.
        gate = {
            (w.warehouse_id, idx): policy.gated(
                ctx.inventory, w, item.sku, distance[w.warehouse_id]
            )
            for w in candidates
            for idx, item in enumerate(lines)
        }
        open_line = [
            any(
                not gate[(w.warehouse_id, idx)]
                and stock[(w.warehouse_id, idx)] >= item.quantity
                for w in candidates
            )
            for idx, item in enumerate(lines)
        ]
        fallback_weight = int(round(policy.fallback_weight))
        # v6: kargo ucretinin DOGRUSALLASTIRILMASI.
        #
        # Tarife yapisi:  maliyet(desi) = taban + ek*(desi-1) = (taban-ek) + ek*desi
        # Bir siparisin toplam desisi, sevkiyatlara nasil bolunurse bolunsun sabittir
        # (tum sepet yine gonderilir). Dolayisiyla ek*toplam_desi terimi optimizasyon
        # acisindan SABITTIR ve karari etkilemez; split kararini etkileyen tek bilesen
        # sevkiyat basina odenen (taban-ek) sabit payidir.
        #
        # Eski davranis `tum_sepet_ucreti * sevkiyat_sayisi` idi: 2 sevkiyatli cozumu
        # "2 x tum sepetin kargosu" olarak fiyatlandiriyordu. Gercek maliyet iki
        # parcanin kargosunun toplamidir ve cok daha azdir -> optimizer split'e karsi
        # sistematik onyargiliydi ve amac fonksiyonu build_assignment'in raporladigi
        # maliyetle tutmuyordu.
        #
        # YAKLASIM SINIRI: firmanin max_desi kapasitesi asildiginda bolmenin daha
        # ucuz/uygun firmalara erisim saglamasi bu dogrusal modelde gorunmez.
        carrier_ship_fee = 0.0   # sevkiyat basina sabit pay  (taban - ek)
        carrier_desi_rate = 0.0  # desi basina marjinal ucret (ek)
        if ctx.config.get("shipping.enabled", False) and ctx.products:
            kalemler = [(ctx.products[i.sku], i.quantity) for i in lines if ctx.products.get(i.sku) is not None]
            if kalemler:
                from src.shipping.carrier_service import CarrierService

                svc = CarrierService(ctx.config)
                secim = svc.assign_for_shipment(kalemler)
                if secim is not None:
                    kategori = svc.map_category(
                        max(kalemler, key=lambda pair: pair[0].unit_weight * pair[1])[0].category
                    )
                    # secilen firmanin tarife katsayilarini iki noktadan geri cikar
                    c1 = svc.assign_by_desi(kategori, 1) if kategori else None
                    c2 = svc.assign_by_desi(kategori, 2) if kategori else None
                    if c1 is not None and c2 is not None:
                        carrier_desi_rate = max(0.0, c2.toplam_maliyet - c1.toplam_maliyet)
                        carrier_ship_fee = max(0.0, c1.toplam_maliyet - carrier_desi_rate)
                    else:
                        carrier_ship_fee = float(secim.toplam_maliyet)
        # satir basina birim desi (dogrusal kargo terimi icin)
        unit_desi = {
            li: (ctx.products[item.sku].desi if ctx.products.get(item.sku) is not None else 0)
            for li, item in enumerate(lines)
        }

        model = cp_model.CpModel()
        y = {w.warehouse_id: model.NewBoolVar(f"y_{w.warehouse_id}") for w in candidates}
        x: dict[tuple[str, int], cp_model.IntVar] = {}
        z: dict[tuple[str, int], cp_model.IntVar] = {}
        breach: dict[tuple[str, int], cp_model.IntVar] = {}
        s = [model.NewIntVar(0, line_demand[li], f"s_{li}") for li in range(len(lines))]

        for li, item in enumerate(lines):
            for w in candidates:
                cap = min(item.quantity, stock[(w.warehouse_id, li)])
                x[(w.warehouse_id, li)] = model.NewIntVar(0, cap, f"x_{w.warehouse_id}_{li}")
                z[(w.warehouse_id, li)] = model.NewBoolVar(f"z_{w.warehouse_id}_{li}")
                model.Add(x[(w.warehouse_id, li)] <= item.quantity * z[(w.warehouse_id, li)])
                model.Add(z[(w.warehouse_id, li)] <= y[w.warehouse_id])
                if require_full_line:
                    model.Add(x[(w.warehouse_id, li)] == item.quantity * z[(w.warehouse_id, li)])
                # soft safety-stock breach variable
                breach[(w.warehouse_id, li)] = model.NewIntVar(0, item.quantity, f"b_{w.warehouse_id}_{li}")
                model.Add(breach[(w.warehouse_id, li)] >= x[(w.warehouse_id, li)] - headroom[(w.warehouse_id, li)])
            model.Add(sum(x[(w.warehouse_id, li)] for w in candidates) + s[li] == item.quantity)

        model.Add(sum(y.values()) <= max_warehouses)

        # v5: hard mesafe kapisi (yalnizca acik alternatifi olan satirlarda)
        for li, item in enumerate(lines):
            if open_line[li]:
                for w in candidates:
                    if gate[(w.warehouse_id, li)]:
                        model.Add(x[(w.warehouse_id, li)] == 0)

        # Fulfilment is a hard priority for sourcing: the penalty weight is a
        # solver priority (config optimization.unfulfilled_penalty_weight), not
        # the economic unfulfilled cost used in the reported estimates.
        unfulfilled_weight = float(ctx.config.get("optimization.unfulfilled_penalty_weight", 1e6))
        logistics_cost = sum(
            y[w.warehouse_id]
            * (
                cost.shipment_cost(0, 0, None, toll[w.warehouse_id])
                + distance[w.warehouse_id] * cost.cost_per_km
                + (duration[w.warehouse_id] or 0.0) * (cost.cost_per_minute + cost.driver_cost_per_minute)
                + sla[w.warehouse_id]
            )
            for w in candidates
        )
        logistics_cost += sum(
            z[(w.warehouse_id, li)] * (cost.handling_cost_per_line + cost.picking_cost_per_line)
            for li in range(len(lines)) for w in candidates
        )
        logistics_cost += sum(
            breach[(w.warehouse_id, li)]
            * cost.scarcity_penalty_weight
            * cost.scarcity_abc_multipliers.get(ctx.abc_segment(lines[li].sku), 1.0)
            for li in range(len(lines)) for w in candidates
        )
        logistics_cost += sum(
            x[(w.warehouse_id, li)] * holding_unit[(w.warehouse_id, li)]
            for li in range(len(lines)) for w in candidates
        )
        # v5: fallback cezasi - acik alternatifi olmayan satirlarda kritik
        # depodan karsilama birim basina ceza oder (fulfillment yine korunur)
        logistics_cost += sum(
            x[(w.warehouse_id, li)] * fallback_weight
            for li in range(len(lines))
            if not open_line[li]
            for w in candidates
            if gate[(w.warehouse_id, li)]
        )
        # v6: kargo = sevkiyat basina sabit pay + desi basina marjinal ucret
        # (ikinci terim toplam desi sabit oldugu icin karari etkilemez, ama amac
        #  fonksiyonunu raporlanan maliyetle ayni olcege getirir)
        logistics_cost += carrier_ship_fee * sum(y.values())
        if carrier_desi_rate:
            logistics_cost += carrier_desi_rate * sum(
                unit_desi[li] * x[(w.warehouse_id, li)]
                for li in range(len(lines))
                for w in candidates
            )
        split_terms = model.NewIntVar(0, max_warehouses, "split_terms")
        model.Add(split_terms >= sum(y.values()) - 1)
        logistics_cost += cost.split_penalty * split_terms
        logistics_cost += unfulfilled_weight * sum(s)

        solver = cp_model.CpSolver()
        solver.parameters.max_time_in_seconds = float(ctx.config.get("optimization.max_solve_seconds", 5))
        solver.parameters.num_search_workers = 4

        if mode == "warehouse_count_first":
            warehouse_count = model.NewIntVar(0, max_warehouses, "warehouse_count")
            model.Add(warehouse_count == sum(y.values()))
            model.Minimize(unfulfilled_weight * sum(s) + warehouse_count)
            status1 = solver.Solve(model)
            if status1 not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
                raise RuntimeError(f"CP-SAT phase 1 failed with status {status1}")
            opt_count = solver.Value(warehouse_count)
            model.Add(sum(y.values()) == opt_count)
            model.Minimize(logistics_cost)
            status2 = solver.Solve(model)
            if status2 not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
                raise RuntimeError(f"CP-SAT phase 2 failed with status {status2}")
        else:
            model.Minimize(logistics_cost)
            status = solver.Solve(model)
            if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
                raise RuntimeError(f"CP-SAT failed with status {status}")

        return self._build_result(order, lines, candidates, x, s, solver, ctx, customer, gate, open_line)

    def _build_result(self, order, lines, candidates, x, s, solver, ctx, customer, gate=None, open_line=None):
        from src.sourcing.base import build_assignment

        assignments: dict[str, list[OrderItem]] = {}
        for li, item in enumerate(lines):
            shipped_to: dict[str, int] = {}
            for w in candidates:
                qty = solver.Value(x[(w.warehouse_id, li)])
                if qty > 0:
                    shipped_to[w.warehouse_id] = qty
            for wid, qty in shipped_to.items():
                assignments.setdefault(wid, []).append(OrderItem(item.sku, qty))
        unfulfilled = [
            OrderItem(item.sku, solver.Value(s[li])) for li, item in enumerate(lines) if solver.Value(s[li]) > 0
        ]

        result_assignments = [
            build_assignment(ctx, customer, wid, items, order)
            for wid, items in assignments.items()
        ]

        total_cost = ctx.cost_model.order_logistics_cost(result_assignments)
        if unfulfilled:
            total_cost += ctx.cost_model.unfulfilled_penalty(unfulfilled)

        # v5: kritik stok olaylari (dashboard/metrics bilgilendirmesi icin)
        events: list[str] = []
        if gate and open_line is not None:
            gate_applied = any(
                gate[(w.warehouse_id, li)] and open_line[li]
                for w in candidates for li in range(len(lines))
            )
            fallback_used = any(
                not open_line[li] and solver.Value(s[li]) == 0
                for li in range(len(lines))
            )
            if gate_applied:
                events.append("GATE_APPLIED")
            if fallback_used:
                events.append("FALLBACK_USED")

        return SourcingResult(
            order_id=order.order_id,
            assignments=result_assignments,
            estimated_cost=round(total_cost, 2),
            fulfilled=not unfulfilled,
            unfulfilled_items=unfulfilled,
            strategy=self.name,
            critical_events=events,
        )
