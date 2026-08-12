"""Sprint 21 - order explainability: why each strategy chose differently."""

from __future__ import annotations

from src.domain.models import Customer, Order, SourcingResult


def format_assignment_line(assignment) -> str:
    items = ", ".join(f"{i.sku} x{i.quantity}" for i in assignment.items)
    return (
        f"{assignment.warehouse_id} -> {items} "
        f"({assignment.distance_km:.1f} km, cost {assignment.estimated_cost:.1f})"
    )


def explain_order(
    order: Order,
    customer: Customer,
    results: dict[str, SourcingResult],
) -> str:
    lines: list[str] = []
    lines.append("=" * 78)
    lines.append(f"ORDER {order.order_id} | customer {customer.customer_id} ({customer.region})")
    basket = ", ".join(f"{i.sku} x{i.quantity}" for i in order.items)
    lines.append(f"Basket: {basket}")
    lines.append("=" * 78)

    for strategy, result in results.items():
        lines.append(f"\n[{strategy}]")
        if not result.assignments:
            lines.append("  (no shipment assigned)")
        for a in result.assignments:
            lines.append(f"  {format_assignment_line(a)}")
        if result.unfulfilled_items:
            lines.append("  UNFULFILLED: " + ", ".join(f"{i.sku} x{i.quantity}" for i in result.unfulfilled_items))
        lines.append(
            f"  -> {result.warehouse_count} warehouse(s), {result.total_distance:.1f} km, "
            f"cost {result.estimated_cost:.1f}, fulfilled={result.fulfilled}"
        )
    lines.append("=" * 78)
    return "\n".join(lines)
