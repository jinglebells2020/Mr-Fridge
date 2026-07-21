from __future__ import annotations

from datetime import datetime

from .models import InventoryItem, utc_now
from .shelf_life import load_shelf_life_registry


def estimate_item_age(
    item: InventoryItem,
    *,
    now: datetime | None = None,
    temperature_c: float | None = None,
) -> dict:
    """Combine the persisted first observation with FoodKeeper and visible facts."""

    reference = now or utc_now()
    first_seen = item.first_seen_at
    observed_days = (
        max(0, (reference.date() - first_seen.date()).days)
        if first_seen is not None
        else None
    )
    registry = load_shelf_life_registry("data/shelf_life.json")
    entry = registry.entry_for(item.label, item.label)
    freshness = registry.assess_freshness(
        item.label,
        first_seen_at=first_seen,
        visible_condition=item.visible_condition,
        printed_date=item.printed_date,
        now=reference,
    )
    temperature_state = (
        "unknown"
        if temperature_c is None
        else "within_assumption"
        if temperature_c <= 4
        else "above_assumption"
    )

    if first_seen is None and not freshness["printed_date_override"]:
        status = "freshness_unknown"
    elif temperature_state == "above_assumption":
        status = "temperature_review"
    elif freshness["spoilage_risk"] == "high":
        status = "past_typical_window"
    elif freshness["spoilage_risk"] == "medium":
        status = "review_soon"
    elif freshness["spoilage_risk"] == "low":
        status = "within_typical_window"
    elif entry is None:
        status = "guidance_unavailable"
    else:
        status = "date_estimate_unavailable"

    source = item.shelf_life_source
    if source is None and entry is not None:
        source = {
            **entry.source,
            "clock_start": entry.clock_start,
            "minimum_days": entry.minimum_days,
            "maximum_days": entry.maximum_days,
        }
    return {
        "observed_days": observed_days,
        "observed_since": first_seen.isoformat() if first_seen is not None else None,
        "age_basis": freshness["basis"],
        "actual_age_known": False,
        "freshness_known": (
            first_seen is not None or freshness["printed_date_override"]
        ),
        "confidence": "medium" if freshness["basis"] != "unknown" else "unknown",
        "status": status,
        "temperature_state": temperature_state,
        "temperature_assumption_max_c": 4,
        "estimated_days_remaining": freshness["estimated_days_remaining"],
        "spoilage_risk": freshness["spoilage_risk"],
        "visible_condition_risk": freshness["visible_condition_risk"],
        "visible_condition": item.visible_condition.model_dump(mode="json"),
        "printed_date": (
            item.printed_date.model_dump(mode="json")
            if item.printed_date is not None
            else None
        ),
        "printed_date_override": freshness["printed_date_override"],
        "message": (
            "Freshness unknown — this item predates first-seen tracking."
            if first_seen is None and not freshness["printed_date_override"]
            else (
                f"Printed {item.printed_date.kind.replace('_', ' ')} date "
                f"{item.printed_date.date.isoformat()} is legible in the frame."
                if freshness["printed_date_override"] and item.printed_date is not None
                else f"First seen in this fridge {observed_days} day"
                f"{'s' if observed_days != 1 else ''} ago; the shelf-life window is "
                "typical guidance, not a food-safety guarantee."
            )
        ),
        "typical_refrigerated_window_days": (
            {"min": entry.minimum_days, "max": entry.maximum_days}
            if entry is not None
            else None
        ),
        "guidance_clock_start": entry.clock_start if entry is not None else None,
        "source": source,
    }


def inventory_with_age(
    inventory: list[InventoryItem],
    *,
    temperature_c: float | None,
) -> list[dict]:
    return [
        {
            **item.model_dump(mode="json"),
            "age": estimate_item_age(item, temperature_c=temperature_c),
        }
        for item in inventory
    ]
