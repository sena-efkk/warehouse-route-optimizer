# Özdilek Warehouse Sourcing & Order Splitting Simulation (v4)

Academic / business-presentation logistics simulation for Özdilek's 26-warehouse network.
**This project does NOT contain real Özdilek sales or inventory data.** All demand,
stock and cost values are explicitly labeled synthetic simulation assumptions.

## v4 additions (Navlungo-style carrier engine: desi + rules + token)

- **Desi engine** (`src/shipping/tariffs.py`): cargo-standard formula
  `(en*boy*yükseklik)/3000`, `max(desi, ağırlık)` rounded up; rule engine picks the
  cheapest eligible carrier per category (`kargo_tarifeleri.json`, config-driven).
  Carriers can declare a `max_desi` cap so oversized shipments are excluded from
  standard/express carriers even when the category would otherwise match.
- **Shipment-level (basket) desi** (`hesapla_sevkiyat_desi`): desi is summed across
  *every line and its quantity* in a shipment, not just one unit of the heaviest
  line — a 10-unit line is no longer priced as if it were a single unit.
- **CarrierService** (`src/shipping/carrier_service.py`): maps catalog categories to
  tariff categories, applies a configurable synthetic tariff multiplier, attaches a
  `CarrierAssignment` (firma, desi, maliyet, SLA gün, kaynak) to every shipment via
  `assign_for_shipment(items)`. When no carrier matches the category/size, a
  configurable `shipping.fallback_tariff` standard cost applies instead of silently
  costing the shipment at 0 (previous behavior contradicted its own docstring).
- **Navlungo token layer** (`src/shipping/token.py`): real `oauth/token` POST via
  `NAVLUNGO_USERNAME/PASSWORD/BASE_URL` env vars; without credentials it returns an
  explicitly labeled `SIMULATION_TOKEN_...` — live vs simulation never mixed.
- **Products carry dimensions** (cm) so desi is computed at order time — the
  "Özdilek doesn't store desi" problem is solved dynamically.
- **Dashboard v4**: carrier shown per shipment in plan cards (basket-level desi),
  desi on the stock map, carrier-distribution panel in the executive summary,
  carrier line in route economy, synthetic tariff-multiplier slider in What-If.
- **Cost-component visibility**: `order_results.csv` / `strategy_metrics.csv` now
  expose per-order and per-strategy scarcity, SLA, holding and cargo cost
  aggregates (previously only visible live in dashboard plan cards).

> Note: the tariff matrix values are synthetic assumptions. In the standalone demo
> (`scripts/kargo_demo.py`) they are printed as TL (carrier market convention); inside
> the simulation engine they are treated as simulation units so that all cost
> components stay in one consistent currency. `kaynak` values are `SIMULATION_TARIFF`
> (local synthetic tariff matched) or `STANDARD_FALLBACK` (no carrier matched, standard
> fallback cost applied); `REAL_TARIFF` is reserved for a future live Navlungo tariff
> feed and is never emitted by the current code.

## v3 additions (inventory-aware ranking + real road routing + explainable plans)

- **FULL/PARTIAL/NONE classification** (`src/inventory/availability.py`): per-item
  quantity-level ATP checks, post-order remaining stock, safety-stock shortage.
- **CandidateSelector** (`src/sourcing/candidate_selector.py`): inventory relevance
  filter → SKU coverage → Haversine pre-filter (never shown on maps) → limited
  candidate set; FULL warehouses are never filtered out.
- **Fulfillment plan generator** (`src/sourcing/plan_generator.py`): single-warehouse
  plans from FULL candidates + bounded pair/triple combinations; ranked strictly by
  total fulfillment cost (route + split + scarcity + SLA) — no hard-coded priorities.
- **OpenRouteService provider** (`src/routing/openrouteservice_route.py`): real road
  distance/duration/geometry from the OSM road network; `OPENROUTESERVICE_API_KEY`
  from the environment only; `NO_HIGHWAY_NO_TOLL` is the default route profile;
  toll amounts are never faked (UNKNOWN unless the provider reports them).
- **No straight-line routes**: the map draws road polylines only; without a routing
  key it shows a "GERÇEK ROTA VERİSİ MEVCUT DEĞİL" notice and no lines.
- **Plan explainer** (`src/explainability/plan_explainer.py`): "why #1 and not #2?"
  metric table + narrative, "NEDEN #1?" reason-code bullets per plan, counterfactual
  comparisons built from real computed values.
- **Dashboard v3**: fulfillment-plan ranking panel (🥇🥈🥉), FULL/PARTIAL/NONE table
  with post-order stock, numbered top-3 map markers, "🚗 Hızlı/Ücretli Rotaları Göster"
  button, custom order preview (stock never consumed), route economy executive summary.
- **.env.example**: API key placeholders (keys are never committed).

## v2 additions (inventory intelligence + route economics + explainability)

- **Inventory model**: on_hand / reserved / safety_stock / Available-To-Promise (ATP),
  unit inventory cost (`src/inventory/`). Placement is ABC-driven and seeded.
- **Granular cost engine**: dispatch + distance + driver/time + picking + packaging
  + toll + split + inventory holding + stock scarcity + SLA + unfulfilled
  (`src/simulation/cost.py`).
- **Inventory-aware optimizer**: soft safety-stock constraint with ABC-weighted
  scarcity penalty — the optimizer may prefer a farther warehouse to protect a
  critical stock level.
- **DecisionExplainer**: reason codes, Turkish "why" bullets, cost breakdown and
  counterfactual ("what if the nearest solution were applied?") per order
  (`src/explainability/`).
- **Route profiles**: FASTEST / NO_TOLL / NO_HIGHWAY with Google RouteModifiers
  mapping, toll estimation (UNKNOWN_TOLL_COST fallback), profile-aware route cache.
- **Executive analytics**: total savings, split impact, savings distribution,
  contribution uplift, biggest inventory opportunity (`src/analytics/executive.py`).
- **Dashboard v2**: 8 Turkish tabs — Executive Summary, Order Sourcing (options
  table + reasons + counterfactual), Stock Map (SKU search, nearest ≠ cheapest),
  Analytics (waterfall chart), Split Analysis, Route Economics, What-If, FAQ.

---

## 1. Problem Statement

Two problems are solved jointly:

1. **Warehouse Assignment** — given a customer location, warehouse coordinates and
   per-warehouse SKU stock, pick the best warehouse to fulfil an order.
2. **Order Splitting / Multi-Warehouse Sourcing** — when a basket cannot be fully
   fulfilled from one warehouse, decide *which combination* of warehouses minimizes
   operational cost. Splitting into more shipments is rarely free: every shipment
   has a fixed cost, and each split adds handling and coordination effort.

**Research question:** if we replace a naive "nearest available warehouse" rule with an
optimizer that jointly accounts for stock, distance and splitting cost, how does
logistics performance change?

---

## 2. Architecture

```
ozdilek-logistics-simulation/
├── config/simulation.yaml        # ALL parameters (no magic numbers in code)
├── data/
│   ├── raw/warehouses.csv        # 26 real geocoded warehouse coordinates
│   ├── generated/                # synthetic products/customers/orders/inventory
│   └── outputs/                  # metrics, exports, charts, maps, route cache
├── src/
│   ├── domain/models.py          # pure dataclasses (no pandas/optimizer deps)
│   ├── data_generation/          # synthetic data + CSV loaders (real-data hooks)
│   ├── distance/                 # IDistanceProvider abstraction + Haversine
│   ├── routing/                  # RouteProvider, Google Routes, cache, cost matrix
│   ├── sourcing/                 # NearestAvailable / Greedy / Optimization strategies
│   ├── simulation/               # engine, inventory, restock, cost, scenarios, MC
│   ├── metrics/                  # KPIs + CSV exports
│   └── visualization/            # matplotlib charts, folium maps, explainability
├── scripts/                      # generate_data / run_simulation / compare_strategies
├── dashboard/app.py              # Streamlit interactive logistics dashboard
└── tests/                        # unit + validation tests
```

Separation principles kept intentionally:
**Data Generation ≠ Optimization ≠ Simulation ≠ Visualization.**
Domain models never import pandas, OR-Tools or Google APIs.

---

## 3. Synthetic Data Methodology

All generators are deterministic (seeded) and configurable via `simulation.yaml`.

| Component | Method | Config keys |
| --- | --- | --- |
| Products (200 SKU) | ABC segmentation (20/30/50), Zipf popularity inside segments | `products.*` |
| Co-purchase rules | Source SKU biased to segment A, targets popularity-weighted | `copurchase.*` |
| Customers | Region clusters (Bursa/İstanbul/…), Gaussian spread around centers | `customers.regions` |
| Orders (5,000) | Small-basket-biased sizes, popularity-weighted SKU pick, rules applied, qty mostly 1 | `orders.*` |
| Inventory | HUBs carry wide assortments, SATELLITEs carry fast movers; Poisson levels; per-segment stockout probability | `inventory.*` |

Stockouts (A:5% / B:15% / C:35% by default) deliberately create the fragmentation
that makes order splitting observable.

---

## 4. Assumptions

Everything below is a **simulation assumption**, not a claim about Özdilek:

- Synthetic customer distribution approximates urban population density.
- Synthetic inventory follows popularity-biased Poisson, not a real policy.
- Cost coefficients (fixed shipment, per-km, split penalty, handling) are not
  real Özdilek carrier tariffs.
- Co-purchase probabilities are invented; no Market Basket Analysis exists yet.
- Warehouse coordinates are real (geocoded from public addresses via Nominatim);
  some are district-level precision (`geocode_source` column in warehouses.csv).

---

## 5. Algorithms

All strategies share the `SourcingStrategy` interface and **never mutate inventory**
(the engine applies consumption afterwards).

- **NearestAvailableStrategy (baseline 1):** each line goes to the nearest warehouse
  with enough stock; intentionally naive, produces many shipments.
- **GreedyStrategy (baseline 2):** repeatedly pick the warehouse covering the most
  remaining units (quantity-aware), tie-break by distance.
- **OptimizationStrategy (OR-Tools CP-SAT):** exact MILP per order. Objective (v2):

```
min  Σ_w y[w]·(dispatch + packaging + km·c_km + minutes·c_min + toll + sla)
   + Σ_{w,l} z[w,l]·(handling + picking)
   + Σ_{w,l} breach[w,l]·scarcity_weight·abc_multiplier   (soft safety stock)
   + Σ_{w,l} x[w,l]·holding_unit
   + split_penalty·max(0, Σ y[w] − 1) + unfulfilled_weight·Σ s[l]
```

## 6. Mathematical Model

```
y[w]     : 1 if warehouse w used
x[w,l]   : units of line l shipped from w
z[w,l]   : 1 if line l uses warehouse w
s[l]     : unfulfilled units of line l

min  Σ_w y[w]*(fixed + km·c_km + min·c_min) + Σ_{w,l} z[w,l]·handling
     + split_penalty·max(0, Σ y[w] − 1) + unfulfilled_weight·Σ s[l]

s.t.  Σ_w x[w,l] + s[l] = demand[l]
      x[w,l] ≤ stock[w,l]
      x[w,l] ≤ demand[l]·z[w,l]
      z[w,l] ≤ y[w]
      Σ_w y[w] ≤ max_warehouses_per_order
```

Two optimization modes:
- **weighted** — single objective as above (fulfilment is a hard priority via a
  large `optimization.unfulfilled_penalty_weight`).
- **warehouse_count_first** — true lexicographic two-phase solve: minimize
  unfulfilled→warehouse count, then fix that count and minimize logistics cost.

## 7. Simulation Flow

```
initial inventory snapshot
  → orders in chronological order
    → strategy.source(order, customer)
    → inventory consumption applied
    → optional restock at interval
each strategy gets a FRESH copy of the initial inventory (isolation)
```

## 8. Metrics

fulfillment_rate, split_rate, avg/max warehouses per order, avg/total distance,
avg/total cost, unfulfilled orders/items, split-vs-non-split cost premium.

## 9. Scenario Analysis

| Scenario | Idea |
| --- | --- |
| A_healthy_inventory | low stockouts → most orders single-warehouse |
| B_inventory_fragmentation | SKUs scattered across warehouses → splits rise |
| C_high_stockout | more shortages |
| D_strong_copurchase | stronger association rules |
| E_split_is_expensive | high split penalty → optimizer consolidates |
| F_distance_is_expensive | high per-km cost → optimizer splits more if closer |

## 10. Routing Modes

- **SIMULATION_FAST** (default): Haversine only; used for large Monte Carlo runs.
- **REAL_ROUTE**: candidate filtering + real road routing via OpenRouteService
  (free, OSM road network) or Google Routes; SQLite cache keyed by
  profile+mode+vehicle; safe `HAVERSINE_FALLBACK` that never fakes road geometry.
  Default profile: `NO_HIGHWAY_NO_TOLL` (free, avoids highways).
  API keys only from the environment (`OPENROUTESERVICE_API_KEY`,
  `GOOGLE_MAPS_API_KEY`), never in code — see `.env.example`.

## 11. Running the Project

```bash
pip install -r requirements.txt

# generate synthetic data (writes data/generated/*.csv)
python scripts/generate_data.py --seed 42

# main run: 3 strategies, exports, charts, maps, order explanations
python scripts/run_simulation.py --seed 42 --orders 5000 --explain-orders 1,2,3

# scenarios + Monte Carlo
python scripts/compare_strategies.py --monte-carlo

# explain one order / build its maps
python scripts/explain_order.py ORD00042

# interactive dashboard
streamlit run dashboard/app.py
```

## 12. Tests

```bash
python -m pytest tests -q
```

Covers: domain validation, Haversine accuracy, inventory consumption, sourcing
behaviour, strategy isolation, reproducibility, optimizer validation (split-penalty
trade-off scenario) and routing fallback/cache. Google-API integration tests are
kept out of the unit suite; everything works without an API key.

## 13. Limitations

- Haversine is great-circle distance, not road distance.
- Synthetic demand/inventory/costs are not Özdilek's real data.
- No delivery SLA, no carrier/desi tariffs, no warehouse handling capacity caps.
- Co-purchase rates are invented (no real Market Basket Analysis yet).
- District-level geocoding precision for some warehouses.

## 14. Replacing Synthetic Data with Real Data

| Synthetic | Real-data replacement |
| --- | --- |
| `order_generator.generate_orders` | `HistoricalOrderLoader` (same CSV schema `orders.csv`/`order_items.csv`) |
| `inventory_generator.generate_inventory` | `WarehouseInventoryLoader` (same `inventory.csv` schema) |
| `copurchase.generate_copurchase_rules` | `MarketBasketAnalysis`/association rules (`copurchase_rules.csv` loader exists) |
| `HaversineDistanceProvider` | `GoogleRoutesProvider` (already implemented) |

The simulation engine and sourcing strategies stay unchanged.

## 15. Disclaimer

This is a simulation for methodology demonstration. Results must not be presented
as actual Özdilek logistics performance.
# warehouse-route-optimizer
