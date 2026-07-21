from __future__ import annotations

import json
from datetime import UTC, date, datetime
from pathlib import Path

from mr_fridge.models import Detection, PrintedDateEvidence, VisibleCondition
from mr_fridge.shelf_life import ShelfLifeRegistry


DATASET = Path("data/shelf_life.json")


def test_foodkeeper_entries_have_record_level_sources() -> None:
    payload = json.loads(DATASET.read_text(encoding="utf-8"))
    expected = {
        "milk carton",
        "egg",
        "yogurt",
        "cheese",
        "butter",
        "apple",
        "orange",
        "banana",
        "tomato",
        "cucumber",
        "leafy vegetables",
        "leftover container",
        "juice bottle",
    }

    assert expected.issubset(payload["entries"])
    for entry in payload["entries"].values():
        assert entry["source"]["dataset"] == "USDA FSIS FoodKeeper"
        assert entry["source"]["record_id"] > 0
        assert entry["source"]["url"].endswith("/foodkeeper.json")


def test_registry_normalizes_synonym_and_first_seen_computes_risk() -> None:
    registry = ShelfLifeRegistry.from_path(DATASET)
    detection = registry.enrich(
        Detection(
            label="Raspberries",
            observed_name="Raspberries",
        )
    )
    freshness = registry.assess_freshness(
        detection.label,
        first_seen_at=datetime(2026, 7, 18, tzinfo=UTC),
        visible_condition=detection.visible_condition,
        printed_date=None,
        now=datetime(2026, 7, 21, tzinfo=UTC),
    )

    assert detection.label == "berries"
    assert freshness["estimated_days_remaining"] == 0
    assert freshness["spoilage_risk"] == "high"
    assert detection.shelf_life_source["record_id"] == 481


def test_package_date_guidance_never_invents_numeric_milk_lifetime() -> None:
    registry = ShelfLifeRegistry.from_path(DATASET)
    detection = registry.enrich(
        Detection(
            label="milk bag",
            observed_name="milk bag",
        )
    )
    freshness = registry.assess_freshness(
        detection.label,
        first_seen_at=datetime(2026, 7, 20, tzinfo=UTC),
        visible_condition=VisibleCondition(),
        printed_date=None,
        now=datetime(2026, 7, 21, tzinfo=UTC),
    )

    assert detection.label == "milk carton"
    assert freshness["estimated_days_remaining"] is None
    assert freshness["spoilage_risk"] == "unknown"
    assert detection.shelf_life_source["raw_guidance"] == "Package use-by date"


def test_legible_use_by_date_can_override_first_seen_clock() -> None:
    registry = ShelfLifeRegistry.from_path(DATASET)
    freshness = registry.assess_freshness(
        "milk carton",
        first_seen_at=None,
        visible_condition=VisibleCondition(visible_spoilage="none"),
        printed_date=PrintedDateEvidence(
            text="USE BY JUL 24 2026",
            date=date(2026, 7, 24),
            kind="use_by",
            confidence=0.96,
        ),
        now=datetime(2026, 7, 21, tzinfo=UTC),
    )

    assert freshness["printed_date_override"] is True
    assert freshness["estimated_days_remaining"] == 3
