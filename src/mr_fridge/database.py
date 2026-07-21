from __future__ import annotations

import json
import sqlite3
from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

from .models import (
    Alert,
    Detection,
    InventoryItem,
    OrderIntent,
    OrderStatus,
    PrintedDateEvidence,
    Telemetry,
    UserProfile,
    VisibleCondition,
    utc_now,
)


def _normalise_label(label: str) -> str:
    return " ".join(label.lower().strip().split())


def _category_for(label: str) -> str:
    name = label.lower()
    if any(word in name for word in ("milk", "yogurt", "cheese", "butter", "cream")):
        return "dairy"
    if any(word in name for word in ("egg", "meat", "fish", "chicken", "tofu")):
        return "protein"
    if any(
        word in name
        for word in (
            "apple",
            "orange",
            "banana",
            "tomato",
            "cucumber",
            "vegetable",
            "fruit",
            "lettuce",
        )
    ):
        return "produce"
    if any(word in name for word in ("juice", "sauce", "jar", "bottle")):
        return "pantry"
    return "other"


def _inventory_item_from_json(payload: str) -> InventoryItem:
    """Safely infer the new evidence guard for inventory written by older builds."""

    raw = json.loads(payload)
    if "ever_confirmed_present" not in raw:
        raw["ever_confirmed_present"] = bool(
            raw.get("baseline_established", True) and raw.get("quantity", 0) > 0
        )
    return InventoryItem.model_validate(raw)


def _merge_visible_conditions(values: list[VisibleCondition]) -> VisibleCondition:
    """Keep the strongest current-scan visual evidence for each condition."""

    if not values:
        return VisibleCondition()
    orders = {
        "ripeness": {"unknown": 0, "ripe": 1, "unripe": 2, "overripe": 3},
        "browning": {"unknown": 0, "none": 1, "mild": 2, "moderate": 3, "severe": 4},
        "wilting": {"unknown": 0, "none": 1, "mild": 2, "moderate": 3, "severe": 4},
        "visible_spoilage": {"unknown": 0, "none": 1, "possible": 2, "clear": 3},
    }
    merged: dict[str, Any] = {}
    for field, order in orders.items():
        merged[field] = max(
            (getattr(value, field) for value in values), key=order.__getitem__
        )
    notes = list(
        dict.fromkeys(
            value.notes.strip()
            for value in values
            if value.notes and value.notes.strip()
        )
    )
    merged["notes"] = "; ".join(notes)[:240] or None
    return VisibleCondition.model_validate(merged)


def _best_printed_date(
    values: list[PrintedDateEvidence],
) -> PrintedDateEvidence | None:
    """Prefer the most confident current-scan date, breaking ties conservatively."""

    return max(
        values,
        key=lambda value: (value.confidence, -value.date.toordinal()),
        default=None,
    )


class Database:
    """Small SQLite store suitable for a single Pi edge process."""

    def __init__(self, path: Path):
        self.path = path

    def _connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA foreign_keys=ON")
        return connection

    def initialize(self) -> None:
        with self._connect() as db:
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS telemetry (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    recorded_at TEXT NOT NULL,
                    payload TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_telemetry_recorded
                    ON telemetry(recorded_at DESC);

                CREATE TABLE IF NOT EXISTS inventory (
                    label TEXT PRIMARY KEY,
                    payload TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS alerts (
                    id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    acknowledged INTEGER NOT NULL DEFAULT 0,
                    payload TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_alerts_created
                    ON alerts(created_at DESC);

                CREATE TABLE IF NOT EXISTS orders (
                    id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    status TEXT NOT NULL,
                    payload TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_orders_created
                    ON orders(created_at DESC);

                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    payload TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_events_created
                    ON events(created_at DESC);

                CREATE TABLE IF NOT EXISTS captures (
                    id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    image_path TEXT NOT NULL,
                    payload TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS profile (
                    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
                    payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS planning_state (
                    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
                    revision INTEGER NOT NULL DEFAULT 0,
                    planned_revision INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS spending_analyses (
                    id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    payload TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS demo_tokens (
                    id TEXT PRIMARY KEY,
                    token_hash TEXT NOT NULL UNIQUE,
                    created_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    revoked_at TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_demo_tokens_expiry
                    ON demo_tokens(expires_at);
                """
            )
            db.execute(
                "INSERT OR IGNORE INTO planning_state(singleton, revision, planned_revision) "
                "VALUES (1, 0, 0)"
            )
            existing = db.execute(
                "SELECT 1 FROM profile WHERE singleton = 1"
            ).fetchone()
            if not existing:
                db.execute(
                    "INSERT INTO profile(singleton, payload) VALUES (1, ?)",
                    (UserProfile().model_dump_json(),),
                )

    def add_telemetry(self, telemetry: Telemetry) -> None:
        with self._connect() as db:
            db.execute(
                "INSERT INTO telemetry(recorded_at, payload) VALUES (?, ?)",
                (telemetry.recorded_at.isoformat(), telemetry.model_dump_json()),
            )
            # Keep roughly one week at a five-second interval without unbounded growth.
            db.execute(
                "DELETE FROM telemetry WHERE id NOT IN "
                "(SELECT id FROM telemetry ORDER BY id DESC LIMIT 120960)"
            )

    def create_demo_token(self, token_hash: str, ttl_seconds: int) -> dict[str, Any]:
        now = utc_now()
        grant = {
            "id": str(uuid4()),
            "created_at": now,
            "expires_at": now + timedelta(seconds=ttl_seconds),
            "revoked_at": None,
        }
        with self._connect() as db:
            db.execute(
                "INSERT INTO demo_tokens(id, token_hash, created_at, expires_at, revoked_at) "
                "VALUES (?, ?, ?, ?, NULL)",
                (
                    grant["id"],
                    token_hash,
                    grant["created_at"].isoformat(),
                    grant["expires_at"].isoformat(),
                ),
            )
        return grant

    def demo_token_is_valid(self, token_hash: str) -> bool:
        now = utc_now()
        with self._connect() as db:
            row = db.execute(
                "SELECT token_hash, expires_at, revoked_at FROM demo_tokens "
                "WHERE token_hash = ?",
                (token_hash,),
            ).fetchone()
        if row is None or row["revoked_at"] is not None:
            return False
        try:
            expires_at = datetime.fromisoformat(row["expires_at"])
        except ValueError:
            return False
        return expires_at > now

    def list_demo_tokens(self) -> list[dict[str, Any]]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT id, created_at, expires_at, revoked_at FROM demo_tokens "
                "ORDER BY created_at DESC LIMIT 50"
            ).fetchall()
        now = utc_now()
        return [
            {
                "id": row["id"],
                "created_at": row["created_at"],
                "expires_at": row["expires_at"],
                "revoked_at": row["revoked_at"],
                "active": (
                    row["revoked_at"] is None
                    and datetime.fromisoformat(row["expires_at"]) > now
                ),
            }
            for row in rows
        ]

    def revoke_demo_token(self, token_id: str) -> bool:
        with self._connect() as db:
            cursor = db.execute(
                "UPDATE demo_tokens SET revoked_at = ? "
                "WHERE id = ? AND revoked_at IS NULL",
                (utc_now().isoformat(), token_id),
            )
        return cursor.rowcount == 1

    def latest_telemetry(self) -> Telemetry | None:
        with self._connect() as db:
            row = db.execute(
                "SELECT payload FROM telemetry ORDER BY id DESC LIMIT 1"
            ).fetchone()
        return Telemetry.model_validate_json(row["payload"]) if row else None

    def add_event(self, kind: str, payload: dict[str, Any]) -> None:
        with self._connect() as db:
            db.execute(
                "INSERT INTO events(created_at, kind, payload) VALUES (?, ?, ?)",
                (utc_now().isoformat(), kind, json.dumps(payload, default=str)),
            )

    def list_events(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT id, created_at, kind, payload FROM events "
                "ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [
            {
                "id": row["id"],
                "created_at": row["created_at"],
                "kind": row["kind"],
                "payload": json.loads(row["payload"]),
            }
            for row in rows
        ]

    def apply_inventory_observation(
        self,
        detections: list[Detection],
        missing_confirmations: int,
        planning_confidence_threshold: float | None = None,
        *,
        positive_observation_confirmed: bool = False,
    ) -> list[dict[str, Any]]:
        """Apply an authoritative full-fridge snapshot with temporal confirmation.

        Observed quantities replace, rather than add to, durable inventory. A
        single image keeps a new positive count provisional; a fused multi-frame
        snapshot can confirm it immediately. Lower counts and complete absence
        require repeated full snapshots to limit damage from one occluded view.
        This is not a door-cycle delta and never blindly adds detections.
        """
        counts: Counter[str] = Counter()
        confidences: dict[str, list[float]] = defaultdict(list)
        units: dict[str, Counter[str]] = defaultdict(Counter)
        visible_conditions: dict[str, list[VisibleCondition]] = defaultdict(list)
        printed_dates: dict[str, list[PrintedDateEvidence]] = defaultdict(list)
        shelf_sources: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for detection in detections:
            # A physical instance only participates in reconciliation when it
            # has its own box. Quantity is deliberately ignored defensively in
            # case a legacy/internal caller bypasses model validation.
            if detection.box is None:
                continue
            label = _normalise_label(detection.label)
            counts[label] += 1
            confidences[label].append(detection.confidence)
            units[label][detection.unit] += 1
            visible_conditions[label].append(detection.visible_condition)
            if detection.printed_date is not None:
                printed_dates[label].append(detection.printed_date)
            if detection.shelf_life_source is not None:
                shelf_sources[label].append(detection.shelf_life_source)

        now = utc_now()
        changes: list[dict[str, Any]] = []
        planning_evidence_changed = False
        with self._connect() as db:
            rows = db.execute("SELECT label, payload FROM inventory").fetchall()
            current = {
                row["label"]: _inventory_item_from_json(row["payload"]) for row in rows
            }

            for label, quantity in counts.items():
                confidence = sum(confidences[label]) / len(confidences[label])
                previous = current.get(label)
                is_new_presence = previous is None or (
                    previous.baseline_established
                    and previous.quantity == 0
                    and quantity > 0
                )
                visible_condition = _merge_visible_conditions(visible_conditions[label])
                printed_date = _best_printed_date(printed_dates[label])
                if (
                    printed_date is None
                    and previous is not None
                    and not is_new_presence
                ):
                    printed_date = previous.printed_date
                unit = units[label].most_common(1)[0][0]
                shelf_life_source = (
                    shelf_sources[label][0]
                    if shelf_sources[label]
                    else previous.shelf_life_source
                    if previous
                    else None
                )
                if (
                    previous is not None
                    and previous.baseline_established
                    and planning_confidence_threshold is not None
                    and (previous.confidence >= planning_confidence_threshold)
                    != (confidence >= planning_confidence_threshold)
                ):
                    planning_evidence_changed = True
                confirmed_quantity = quantity
                pending_quantity: int | None = None
                miss_count = 0
                status = "present"
                baseline_established = True
                if (
                    previous is None
                    and missing_confirmations > 1
                    and not positive_observation_confirmed
                ):
                    # A single occluded first view must not establish shortage
                    # evidence. Require the same positive count twice before this
                    # label can participate in planning or ordering.
                    confirmed_quantity = 0
                    pending_quantity = quantity
                    miss_count = 1
                    status = "check"
                    baseline_established = False
                elif (
                    previous
                    and not previous.baseline_established
                    and positive_observation_confirmed
                ):
                    confirmed_quantity = quantity
                    pending_quantity = None
                    miss_count = missing_confirmations
                    status = "present"
                    baseline_established = True
                elif previous and not previous.baseline_established:
                    same_candidate = previous.pending_quantity == quantity
                    miss_count = previous.miss_count + 1 if same_candidate else 1
                    baseline_established = miss_count >= missing_confirmations
                    if baseline_established:
                        confirmed_quantity = quantity
                        pending_quantity = None
                        status = "present"
                    else:
                        confirmed_quantity = 0
                        pending_quantity = quantity
                        status = "check"
                elif previous and quantity < previous.quantity:
                    same_candidate = previous.pending_quantity == quantity
                    miss_count = previous.miss_count + 1 if same_candidate else 1
                    if miss_count < missing_confirmations:
                        confirmed_quantity = previous.quantity
                        pending_quantity = quantity
                        status = "check"
                item = InventoryItem(
                    label=label,
                    category=previous.category if previous else _category_for(label),
                    quantity=confirmed_quantity,
                    unit=unit,
                    confidence=confidence,
                    visible_condition=visible_condition,
                    printed_date=printed_date,
                    shelf_life_source=shelf_life_source,
                    first_seen_at=(now if is_new_presence else previous.first_seen_at),
                    last_seen_at=now,
                    miss_count=miss_count,
                    pending_quantity=pending_quantity,
                    baseline_established=baseline_established,
                    ever_confirmed_present=(
                        (previous.ever_confirmed_present if previous else False)
                        or (baseline_established and confirmed_quantity > 0)
                    ),
                    status=status,
                )
                db.execute(
                    "INSERT INTO inventory(label, payload) VALUES (?, ?) "
                    "ON CONFLICT(label) DO UPDATE SET payload = excluded.payload",
                    (label, item.model_dump_json()),
                )
                before = previous.quantity if previous else 0
                if before != confirmed_quantity:
                    changes.append(
                        {
                            "label": label,
                            "before": before,
                            "after": confirmed_quantity,
                            "confidence": confidence,
                        }
                    )

            for label, previous in current.items():
                if label in counts:
                    continue
                if not previous.baseline_established:
                    # Do not convert a one-frame first sighting into confirmed
                    # absence. A future repeated positive observation can still
                    # establish this label's baseline.
                    item = previous.model_copy(
                        update={
                            "miss_count": 0,
                            "pending_quantity": None,
                            "status": "check",
                        }
                    )
                    db.execute(
                        "UPDATE inventory SET payload = ? WHERE label = ?",
                        (item.model_dump_json(), label),
                    )
                    continue
                if previous.quantity == 0 and previous.status == "missing":
                    item = previous.model_copy(
                        update={
                            "miss_count": max(
                                previous.miss_count, missing_confirmations
                            ),
                            "pending_quantity": None,
                            "status": "missing",
                        }
                    )
                    db.execute(
                        "UPDATE inventory SET payload = ? WHERE label = ?",
                        (item.model_dump_json(), label),
                    )
                    continue
                same_candidate = previous.pending_quantity == 0
                miss_count = previous.miss_count + 1 if same_candidate else 1
                confirmed_missing = miss_count >= missing_confirmations
                quantity = 0 if confirmed_missing else previous.quantity
                item = previous.model_copy(
                    update={
                        "miss_count": miss_count,
                        "quantity": quantity,
                        "pending_quantity": None if confirmed_missing else 0,
                        "status": "missing" if confirmed_missing else "check",
                    }
                )
                db.execute(
                    "UPDATE inventory SET payload = ? WHERE label = ?",
                    (item.model_dump_json(), label),
                )
                if confirmed_missing and previous.quantity != 0:
                    changes.append(
                        {
                            "label": label,
                            "before": previous.quantity,
                            "after": 0,
                            "confidence": previous.confidence,
                        }
                    )

            if changes or planning_evidence_changed:
                db.execute(
                    "UPDATE planning_state SET revision = revision + 1 WHERE singleton = 1"
                )

        if changes:
            self.add_event("inventory_changed", {"changes": changes})
        elif planning_evidence_changed:
            self.add_event(
                "inventory_evidence_changed",
                {"reason": "confidence crossed the ordering threshold"},
            )
        return changes

    def list_inventory(self) -> list[InventoryItem]:
        with self._connect() as db:
            rows = db.execute("SELECT payload FROM inventory ORDER BY label").fetchall()
        return [_inventory_item_from_json(row["payload"]) for row in rows]

    def add_capture(
        self,
        capture_id: str,
        image_path: str,
        detections: list[Detection],
    ) -> None:
        payload = {"detections": [item.model_dump(mode="json") for item in detections]}
        with self._connect() as db:
            db.execute(
                "INSERT INTO captures(id, created_at, image_path, payload) VALUES (?, ?, ?, ?)",
                (capture_id, utc_now().isoformat(), image_path, json.dumps(payload)),
            )

    def get_profile(self) -> UserProfile:
        with self._connect() as db:
            row = db.execute(
                "SELECT payload FROM profile WHERE singleton = 1"
            ).fetchone()
        return UserProfile.model_validate_json(row["payload"]) if row else UserProfile()

    def save_profile(self, profile: UserProfile) -> UserProfile:
        with self._connect() as db:
            db.execute(
                "INSERT INTO profile(singleton, payload) VALUES (1, ?) "
                "ON CONFLICT(singleton) DO UPDATE SET payload = excluded.payload",
                (profile.model_dump_json(),),
            )
            db.execute(
                "UPDATE planning_state SET revision = revision + 1 WHERE singleton = 1"
            )
        self.add_event("profile_updated", profile.model_dump(mode="json"))
        return profile

    def planning_revisions(self) -> tuple[int, int]:
        with self._connect() as db:
            row = db.execute(
                "SELECT revision, planned_revision FROM planning_state WHERE singleton = 1"
            ).fetchone()
        if not row:
            return (0, 0)
        return (int(row["revision"]), int(row["planned_revision"]))

    def mark_planning_revision_complete(self, revision: int) -> None:
        with self._connect() as db:
            db.execute(
                "UPDATE planning_state "
                "SET planned_revision = MAX(planned_revision, ?) "
                "WHERE singleton = 1",
                (revision,),
            )

    def add_alert(self, alert: Alert) -> Alert:
        with self._connect() as db:
            db.execute(
                "INSERT INTO alerts(id, created_at, kind, acknowledged, payload) "
                "VALUES (?, ?, ?, ?, ?)",
                (
                    alert.id,
                    alert.created_at.isoformat(),
                    alert.kind,
                    int(alert.acknowledged),
                    alert.model_dump_json(),
                ),
            )
        return alert

    def list_alerts(self, limit: int = 100) -> list[Alert]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT payload FROM alerts ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [Alert.model_validate_json(row["payload"]) for row in rows]

    def has_recent_alert(self, kind: str, within: timedelta) -> bool:
        since = (datetime.now(UTC) - within).isoformat()
        with self._connect() as db:
            row = db.execute(
                "SELECT 1 FROM alerts WHERE kind = ? AND created_at >= ? LIMIT 1",
                (kind, since),
            ).fetchone()
        return bool(row)

    def acknowledge_alert(self, alert_id: str) -> Alert | None:
        with self._connect() as db:
            row = db.execute(
                "SELECT payload FROM alerts WHERE id = ?", (alert_id,)
            ).fetchone()
            if not row:
                return None
            alert = Alert.model_validate_json(row["payload"]).model_copy(
                update={"acknowledged": True}
            )
            db.execute(
                "UPDATE alerts SET acknowledged = 1, payload = ? WHERE id = ?",
                (alert.model_dump_json(), alert_id),
            )
        return alert

    def add_order(self, order: OrderIntent) -> OrderIntent:
        with self._connect() as db:
            db.execute(
                "INSERT INTO orders(id, created_at, status, payload) VALUES (?, ?, ?, ?)",
                (
                    order.id,
                    order.created_at.isoformat(),
                    order.status.value,
                    order.model_dump_json(),
                ),
            )
        return order

    def get_order(self, order_id: str) -> OrderIntent | None:
        with self._connect() as db:
            row = db.execute(
                "SELECT payload FROM orders WHERE id = ?", (order_id,)
            ).fetchone()
        return OrderIntent.model_validate_json(row["payload"]) if row else None

    def update_order(self, order: OrderIntent) -> OrderIntent:
        order = order.model_copy(update={"updated_at": utc_now()})
        with self._connect() as db:
            db.execute(
                "UPDATE orders SET status = ?, payload = ? WHERE id = ?",
                (order.status.value, order.model_dump_json(), order.id),
            )
        return order

    def list_orders(self, limit: int = 100) -> list[OrderIntent]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT payload FROM orders ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [OrderIntent.model_validate_json(row["payload"]) for row in rows]

    def submitted_order_total_since(self, since: datetime) -> float:
        return sum(
            order.estimated_total
            for order in self.list_orders(limit=1000)
            if order.status == OrderStatus.SUBMITTED and order.created_at >= since
        )

    def add_spending_analysis(self, analysis: dict[str, Any]) -> dict[str, Any]:
        with self._connect() as db:
            db.execute(
                "INSERT INTO spending_analyses(id, created_at, payload) VALUES (?, ?, ?)",
                (analysis["id"], analysis["created_at"], json.dumps(analysis)),
            )
        self.add_event(
            "spending_statement_analyzed",
            {
                "analysis_id": analysis["id"],
                "raw_statement_retained": False,
                "external_llm_used": analysis["external_llm_used"],
            },
        )
        return analysis

    def latest_spending_analysis(self) -> dict[str, Any] | None:
        with self._connect() as db:
            row = db.execute(
                "SELECT payload FROM spending_analyses ORDER BY created_at DESC LIMIT 1"
            ).fetchone()
        return json.loads(row["payload"]) if row else None

    def has_open_order_for(self, item_name: str, within: timedelta) -> bool:
        cutoff = datetime.now(UTC) - within
        for order in self.list_orders():
            if order.created_at < cutoff:
                continue
            if order.status not in (
                OrderStatus.PENDING_APPROVAL,
                OrderStatus.SUBMITTED,
            ):
                continue
            if any(
                _normalise_label(item.name) == _normalise_label(item_name)
                for item in order.items
            ):
                return True
        return False
