from __future__ import annotations

from datetime import timedelta

from mr_fridge.food_age import estimate_item_age
from mr_fridge.models import InventoryItem, utc_now


def item(label: str, days_seen: int) -> InventoryItem:
    first_seen = utc_now() - timedelta(days=days_seen, minutes=5)
    return InventoryItem(
        label=label,
        quantity=1,
        confidence=0.95,
        first_seen_at=first_seen,
        last_seen_at=utc_now(),
    )


def test_age_is_lower_bound_not_invented_true_age() -> None:
    estimate = estimate_item_age(item("yogurt", 3), temperature_c=3.5)

    assert estimate["observed_days"] == 3
    assert estimate["actual_age_known"] is False
    assert estimate["age_basis"] == "first_seen_plus_foodkeeper"
    assert estimate["confidence"] == "medium"
    assert estimate["typical_refrigerated_window_days"] == {"min": 7, "max": 14}
    assert "not a food-safety guarantee" in estimate["message"]


def test_temperature_above_guidance_forces_review() -> None:
    estimate = estimate_item_age(item("milk carton", 1), temperature_c=6)

    assert estimate["status"] == "temperature_review"
    assert estimate["temperature_state"] == "above_assumption"


def test_observed_duration_past_maximum_is_clearly_labeled() -> None:
    stale = item("leftover container", 5)
    estimate = estimate_item_age(stale, temperature_c=3)

    assert estimate["status"] == "past_typical_window"
    assert estimate["source"]["record_id"] == 173
    assert estimate["estimated_days_remaining"] == -1


def test_legacy_item_without_first_seen_has_unknown_freshness() -> None:
    legacy = item("yogurt", 1).model_copy(update={"first_seen_at": None})

    estimate = estimate_item_age(legacy, temperature_c=3)

    assert estimate["status"] == "freshness_unknown"
    assert estimate["freshness_known"] is False
    assert estimate["estimated_days_remaining"] is None
    assert "predates first-seen tracking" in estimate["message"]
