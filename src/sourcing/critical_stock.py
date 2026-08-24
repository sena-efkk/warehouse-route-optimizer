"""v5 - critical stock protection policy.

SKU bazinda ATP < threshold (depo tipine gore) -> depo o SKU icin KRITIK.
Kritik depolar radius_km (yine tip bazli) disindaki musterilere o SKU'yu
gonderemez; aday siralamasinda da ranking_demotion_km kadar geri itilir.

Tum alternatifler kapali oldugunda (gate + yeterli stok yoksa) fallback
devreye girer: optimizer kritik depoyu kullanabilir ama birim basina
fallback_penalty_weight ceza oder. Boylece fulfillment hicbir zaman stok
korumasina feda edilmez (kritik karar sadece SKU+mesafe, mutlak yasak degil).
"""

from __future__ import annotations

from src.domain.models import Warehouse
from src.simulation.inventory import InventoryState


class CriticalStockPolicy:
    """Stateless policy object built from the simulation config."""

    def __init__(self, config):
        self.enabled = bool(config.get("critical_stock.enabled", True))
        self.thresholds = config.section("critical_stock.threshold_units")
        self.radii = config.section("critical_stock.radius_km")
        self.demotion_km = float(config.get("critical_stock.ranking_demotion_km", 100))
        self.fallback_weight = float(config.get("critical_stock.fallback_penalty_weight", 5e4))

    # ---- thresholds -------------------------------------------------------
    def threshold(self, warehouse_type: str) -> int:
        return int(self.thresholds.get(warehouse_type, 20))

    def radius_km(self, warehouse_type: str) -> float:
        return float(self.radii.get(warehouse_type, 50))

    # ---- rules ------------------------------------------------------------
    def is_critical(self, inventory: InventoryState, warehouse_id: str, sku: str, warehouse_type: str) -> bool:
        """True if the warehouse holds stock for sku but below its type threshold."""
        if not self.enabled:
            return False
        atp = inventory.atp(warehouse_id, sku)
        return 0 < atp < self.threshold(warehouse_type)

    def gated(self, inventory: InventoryState, warehouse: Warehouse, sku: str, distance_km: float) -> bool:
        """True if the warehouse is critical for sku AND the customer is outside its radius."""
        if not self.enabled:
            return False
        if not self.is_critical(inventory, warehouse.warehouse_id, sku, warehouse.type):
            return False
        return distance_km > self.radius_km(warehouse.type)

    def demotion(self, inventory: InventoryState, warehouse: Warehouse, skus: list[str], distance_km: float) -> float:
        """Virtual distance penalty applied to the candidate ordering.

        Only applied when the customer is OUTSIDE the warehouse radius AND at
        least one requested SKU is critical. Local orders (inside radius) are
        the very demand critical warehouses should keep serving, so they get
        no demotion.
        """
        if not self.enabled:
            return 0.0
        if distance_km <= self.radius_km(warehouse.type):
            return 0.0
        critical = any(self.is_critical(inventory, warehouse.warehouse_id, sku, warehouse.type) for sku in skus)
        return self.demotion_km if critical else 0.0
