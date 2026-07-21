from __future__ import annotations

import json

from mr_fridge.database import Database
from mr_fridge.models import InventoryItem, VisibleCondition, utc_now

from conftest import detections


def test_lower_count_requires_two_matching_observations(database: Database) -> None:
    assert database.apply_inventory_observation(detections(" Apple ", 3), 2) == []
    candidate = database.list_inventory()[0]
    assert candidate.quantity == 0
    assert candidate.pending_quantity == 3
    assert candidate.baseline_established is False
    assert candidate.status == "check"

    assert database.apply_inventory_observation(detections(" Apple ", 3), 2) == [
        {"label": "apple", "before": 0, "after": 3, "confidence": 0.9}
    ]
    assert database.list_inventory()[0].baseline_established is True

    first_lower = database.apply_inventory_observation(detections("apple", 1), 2)
    pending = database.list_inventory()[0]

    assert first_lower == []
    assert pending.quantity == 3
    assert pending.pending_quantity == 1
    assert pending.miss_count == 1
    assert pending.status == "check"

    second_lower = database.apply_inventory_observation(detections("apple", 1), 2)
    confirmed = database.list_inventory()[0]

    assert second_lower == [
        {"label": "apple", "before": 3, "after": 1, "confidence": 0.9}
    ]
    assert confirmed.quantity == 1
    assert confirmed.pending_quantity is None
    assert confirmed.miss_count == 2
    assert confirmed.status == "present"


def test_complete_absence_requires_two_observations(database: Database) -> None:
    database.apply_inventory_observation(detections("milk carton", 1), 2)
    database.apply_inventory_observation(detections("milk carton", 1), 2)

    assert database.apply_inventory_observation([], 2) == []
    pending = database.list_inventory()[0]
    assert pending.quantity == 1
    assert pending.pending_quantity == 0
    assert pending.status == "check"

    assert database.apply_inventory_observation([], 2) == [
        {"label": "milk carton", "before": 1, "after": 0, "confidence": 0.9}
    ]
    missing = database.list_inventory()[0]
    assert missing.quantity == 0
    assert missing.pending_quantity is None
    assert missing.status == "missing"

    assert database.apply_inventory_observation([], 2) == []
    still_missing = database.list_inventory()[0]
    assert still_missing.quantity == 0
    assert still_missing.pending_quantity is None
    assert still_missing.status == "missing"


def test_different_lower_candidate_restarts_confirmation(database: Database) -> None:
    database.apply_inventory_observation(detections("egg", 4), 2)
    database.apply_inventory_observation(detections("egg", 4), 2)
    database.apply_inventory_observation(detections("egg", 3), 2)

    changes = database.apply_inventory_observation(detections("egg", 2), 2)
    pending = database.list_inventory()[0]

    assert changes == []
    assert pending.quantity == 4
    assert pending.pending_quantity == 2
    assert pending.miss_count == 1


def test_unconfirmed_first_sighting_cannot_turn_into_missing_baseline(
    database: Database,
) -> None:
    database.apply_inventory_observation(detections("yogurt", 1), 2)

    assert database.apply_inventory_observation([], 2) == []
    candidate = database.list_inventory()[0]
    assert candidate.quantity == 0
    assert candidate.baseline_established is False
    assert candidate.status == "check"

    assert database.apply_inventory_observation([], 2) == []
    still_unconfirmed = database.list_inventory()[0]
    assert still_unconfirmed.baseline_established is False
    assert still_unconfirmed.status == "check"


def test_multi_frame_positive_consensus_establishes_inventory_immediately(
    database: Database,
) -> None:
    changes = database.apply_inventory_observation(
        detections("apple", 1),
        2,
        positive_observation_confirmed=True,
    )

    item = database.list_inventory()[0]
    assert changes == [{"label": "apple", "before": 0, "after": 1, "confidence": 0.9}]
    assert item.quantity == 1
    assert item.pending_quantity is None
    assert item.baseline_established is True
    assert item.status == "present"


def test_authoritative_snapshot_replaces_counts_and_is_never_additive(
    database: Database,
) -> None:
    initial = detections("apple", 2) + detections("milk carton", 1)
    database.apply_inventory_observation(initial, 2)
    database.apply_inventory_observation(initial, 2)

    first_replacement = database.apply_inventory_observation(
        detections("milk carton", 1),
        2,
    )
    pending = {item.label: item for item in database.list_inventory()}
    assert first_replacement == []
    assert pending["apple"].quantity == 2
    assert pending["apple"].pending_quantity == 0
    assert pending["milk carton"].quantity == 1

    second_replacement = database.apply_inventory_observation(
        detections("milk carton", 1),
        2,
    )
    replaced = {item.label: item for item in database.list_inventory()}
    assert second_replacement == [
        {"label": "apple", "before": 2, "after": 0, "confidence": 0.9}
    ]
    assert replaced["apple"].quantity == 0
    assert replaced["milk carton"].quantity == 1


def test_grouped_detection_quantity_is_defensively_clamped_to_one_box(
    database: Database,
) -> None:
    grouped = detections("egg", 1)[0].model_copy(update={"quantity": 6, "unit": "egg"})

    changes = database.apply_inventory_observation(
        [grouped],
        2,
        positive_observation_confirmed=True,
    )

    item = database.list_inventory()[0]
    assert changes == [{"label": "egg", "before": 0, "after": 1, "confidence": 0.9}]
    assert item.quantity == 1
    assert item.unit == "egg"


def test_first_seen_is_persisted_and_visible_condition_is_current_scan_evidence(
    database: Database,
) -> None:
    first = detections("banana", 1)[0].model_copy(
        update={"visible_condition": VisibleCondition(ripeness="unripe")}
    )
    database.apply_inventory_observation(
        [first], 2, positive_observation_confirmed=True
    )
    initial = database.list_inventory()[0]

    second = detections("banana", 1)[0].model_copy(
        update={"visible_condition": VisibleCondition(ripeness="ripe")}
    )
    database.apply_inventory_observation([second], 2)
    updated = database.list_inventory()[0]

    assert updated.first_seen_at == initial.first_seen_at
    assert updated.visible_condition.ripeness == "ripe"


def test_legacy_item_without_first_seen_is_not_backfilled(database: Database) -> None:
    legacy = InventoryItem(
        label="cheese",
        quantity=1,
        confidence=0.9,
        first_seen_at=None,
        last_seen_at=utc_now(),
        baseline_established=True,
        ever_confirmed_present=True,
    )
    with database._connect() as connection:
        connection.execute(
            "INSERT INTO inventory(label, payload) VALUES (?, ?)",
            ("cheese", legacy.model_dump_json()),
        )

    database.apply_inventory_observation(detections("cheese", 1), 2)

    assert database.list_inventory()[0].first_seen_at is None


def test_never_confirmed_and_confirmed_zero_are_distinct_states(
    database: Database,
) -> None:
    visible = detections("milk carton", 1)

    database.apply_inventory_observation(visible, 2)
    pending = database.list_inventory()[0]
    assert pending.ever_confirmed_present is False
    assert pending.observation_state == "pending_confirmation"

    database.apply_inventory_observation(visible, 2)
    present = database.list_inventory()[0]
    assert present.ever_confirmed_present is True
    assert present.observation_state == "confirmed_present"

    database.apply_inventory_observation([], 2)
    database.apply_inventory_observation([], 2)
    missing = database.list_inventory()[0]
    assert missing.ever_confirmed_present is True
    assert missing.quantity == 0
    assert missing.observation_state == "confirmed_zero"


def test_legacy_unconfirmed_inventory_is_not_migrated_as_reorderable(
    database: Database,
) -> None:
    legacy = InventoryItem(
        label="milk carton",
        quantity=0,
        confidence=0.8,
        last_seen_at=utc_now(),
        baseline_established=False,
        pending_quantity=1,
        status="check",
    ).model_dump(mode="json", exclude={"ever_confirmed_present", "observation_state"})
    with database._connect() as connection:
        connection.execute(
            "INSERT INTO inventory(label, payload) VALUES (?, ?)",
            ("milk carton", json.dumps(legacy, default=str)),
        )

    migrated = database.list_inventory()[0]

    assert migrated.ever_confirmed_present is False
    assert migrated.observation_state == "pending_confirmation"


def test_confidence_threshold_crossing_reopens_durable_planning_revision(
    database: Database,
) -> None:
    database.apply_inventory_observation(
        detections("apple", 1, confidence=0.5),
        2,
        planning_confidence_threshold=0.72,
    )
    database.apply_inventory_observation(
        detections("apple", 1, confidence=0.5),
        2,
        planning_confidence_threshold=0.72,
    )
    assert database.planning_revisions() == (1, 0)
    database.mark_planning_revision_complete(1)

    assert (
        database.apply_inventory_observation(
            detections("apple", 1, confidence=0.95),
            2,
            planning_confidence_threshold=0.72,
        )
        == []
    )
    assert database.planning_revisions() == (2, 1)
