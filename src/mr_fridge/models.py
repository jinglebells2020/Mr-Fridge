from __future__ import annotations

import math
from datetime import date, datetime, timezone

try:  # Python 3.11+
    from datetime import UTC
except ImportError:  # pragma: no cover - compatibility for GPU inference hosts
    UTC = timezone.utc

try:  # Python 3.11+
    from enum import StrEnum
except ImportError:  # pragma: no cover - compatibility for GPU inference hosts
    from enum import Enum

    class StrEnum(str, Enum):
        pass


from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field, computed_field, field_validator, model_validator


def utc_now() -> datetime:
    return datetime.now(UTC)


class Telemetry(BaseModel):
    v: Literal[1] = 1
    type: Literal["telemetry"] = "telemetry"
    device_id: str = "arduino-fridge-1"
    seq: int = Field(default=0, ge=0)
    uptime_ms: int = Field(default=0, ge=0)
    recorded_at: datetime = Field(default_factory=utc_now)
    door_open: bool
    mq_raw: list[int]
    mq_filtered: list[float]
    mq_baseline: list[float]
    warmed_up: bool = False
    temperature_c: float | None = Field(default=None, ge=-50, le=100)
    humidity_pct: float | None = Field(default=None, ge=0, le=100)
    quality_flags: list[str] = Field(default_factory=list)

    @field_validator("mq_raw", "mq_filtered", "mq_baseline")
    @classmethod
    def exactly_six_sensors(cls, value: list[Any]) -> list[Any]:
        if len(value) != 6:
            raise ValueError("exactly six MQ sensor readings are required")
        if any(
            isinstance(reading, bool)
            or not math.isfinite(float(reading))
            or float(reading) < 0
            or float(reading) > 1023
            for reading in value
        ):
            raise ValueError(
                "MQ readings must be finite ADC-domain values from 0 to 1023"
            )
        return value


class FirmwareEvent(BaseModel):
    v: Literal[1] = 1
    type: Literal["event"] = "event"
    device_id: str = "arduino-fridge-1"
    seq: int = Field(default=0, ge=0)
    uptime_ms: int = Field(default=0, ge=0)
    recorded_at: datetime = Field(default_factory=utc_now)
    event: Literal[
        "door_opened",
        "door_closed",
        "calibrated",
        "boot",
        "heartbeat",
    ]
    door_open: bool | None = None
    wake_reason: str | None = None
    camera_sensor: str | None = None


class BoundingBox(BaseModel):
    x1: float = Field(ge=0, le=1)
    y1: float = Field(ge=0, le=1)
    x2: float = Field(ge=0, le=1)
    y2: float = Field(ge=0, le=1)


class VisibleCondition(BaseModel):
    """Facts that a camera can actually support from visible pixels."""

    ripeness: Literal["unknown", "unripe", "ripe", "overripe"] = "unknown"
    browning: Literal["unknown", "none", "mild", "moderate", "severe"] = "unknown"
    wilting: Literal["unknown", "none", "mild", "moderate", "severe"] = "unknown"
    visible_spoilage: Literal["unknown", "none", "possible", "clear"] = "unknown"
    notes: str | None = Field(default=None, max_length=240)


class PrintedDateEvidence(BaseModel):
    """Exact package text, only when it is genuinely legible in the frame."""

    text: str = Field(min_length=1, max_length=80)
    date: date
    kind: Literal["use_by", "best_before", "sell_by", "packed_on", "other"]
    confidence: float = Field(ge=0, le=1)


class Detection(BaseModel):
    label: str
    observed_name: str | None = None
    # One detection is one separately localized physical instance. Grouped
    # counts are intentionally rejected because a single box cannot prove how
    # many objects it contains and bypasses box-level de-duplication.
    quantity: Literal[1] = 1
    unit: str = "item"
    confidence: float = Field(default=1.0, ge=0, le=1)
    box: BoundingBox | None = None
    visible_condition: VisibleCondition = Field(default_factory=VisibleCondition)
    printed_date: PrintedDateEvidence | None = None
    shelf_life_source: dict[str, Any] | None = None


class InventoryItem(BaseModel):
    label: str
    category: str = "other"
    quantity: int = Field(ge=0)
    unit: str = "item"
    confidence: float = Field(ge=0, le=1)
    visible_condition: VisibleCondition = Field(default_factory=VisibleCondition)
    printed_date: PrintedDateEvidence | None = None
    shelf_life_source: dict[str, Any] | None = None
    first_seen_at: datetime | None = None
    last_seen_at: datetime
    miss_count: int = Field(default=0, ge=0)
    pending_quantity: int | None = Field(default=None, ge=0)
    baseline_established: bool = True
    ever_confirmed_present: bool = True
    status: Literal["present", "low", "missing", "check"] = "present"

    @computed_field
    @property
    def observation_state(
        self,
    ) -> Literal[
        "never_confirmed",
        "pending_confirmation",
        "confirmed_present",
        "confirmed_zero",
    ]:
        if not self.ever_confirmed_present:
            return (
                "pending_confirmation"
                if self.pending_quantity is not None
                else "never_confirmed"
            )
        if self.baseline_established and self.quantity == 0:
            return "confirmed_zero"
        return "confirmed_present"


class AlertSeverity(StrEnum):
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


class Alert(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid4()))
    kind: Literal["air_quality", "inventory", "hardware", "order", "system"]
    severity: AlertSeverity
    title: str
    message: str
    evidence: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utc_now)
    acknowledged: bool = False


class Goal(BaseModel):
    name: str
    target: str = ""


class Staple(BaseModel):
    name: str
    target_quantity: int = Field(default=1, ge=0, le=24)
    unit: str = "item"
    category: str = "other"


class UserProfile(BaseModel):
    display_name: str = "Fridge owner"
    diets: list[str] = Field(default_factory=list)
    allergens: list[str] = Field(default_factory=list)
    allergen_status: Literal["unknown", "none", "provided"] = "unknown"
    dislikes: list[str] = Field(default_factory=list)
    goals: list[Goal] = Field(default_factory=list)
    staples: list[Staple] = Field(
        default_factory=lambda: [
            Staple(name="milk carton", category="dairy"),
            Staple(name="egg", target_quantity=6, unit="egg", category="protein"),
            Staple(name="apple", target_quantity=4, unit="fruit", category="produce"),
        ]
    )
    allowed_categories: list[str] = Field(
        default_factory=lambda: ["dairy", "protein", "produce", "pantry", "other"]
    )
    currency: str = "USD"
    max_order_total: float = Field(default=40.0, gt=0)
    max_item_price: float = Field(default=15.0, gt=0)
    monthly_grocery_budget: float = Field(default=600.0, gt=0)
    price_outlier_ratio: float = Field(default=1.25, ge=1.05, le=3)
    location_postal_code: str = "94103"
    preferred_stores: list[str] = Field(default_factory=list)
    substitution_policy: Literal[
        "no_substitutions", "ask_every_time", "allow_preapproved"
    ] = "ask_every_time"
    onboarding_completed: bool = False
    auto_order_enabled: bool = False
    require_confirmation: bool = True

    @field_validator("staples")
    @classmethod
    def unique_staples(cls, value: list[Staple]) -> list[Staple]:
        names = [" ".join(item.name.lower().split()) for item in value]
        if len(names) != len(set(names)):
            raise ValueError("staple names must be unique")
        return value

    @model_validator(mode="after")
    def autonomous_ordering_requires_explicit_allergen_answer(self) -> "UserProfile":
        if self.allergen_status == "none" and self.allergens:
            raise ValueError("allergen_status=none conflicts with configured allergens")
        if self.allergen_status == "provided" and not self.allergens:
            raise ValueError("allergen_status=provided requires at least one allergen")
        if self.auto_order_enabled and self.allergen_status == "unknown":
            raise ValueError(
                "answer the allergen question before enabling autonomous ordering"
            )
        return self


class DemoTokenRequest(BaseModel):
    ttl_seconds: int | None = Field(default=None, ge=60, le=3600)


class RestockItem(BaseModel):
    name: str
    category: str = "other"
    quantity: int = Field(ge=1, le=24)
    unit: str = "item"
    reason: str
    confidence: float = Field(ge=0, le=1)


class RestockPlan(BaseModel):
    summary: str
    items: list[RestockItem] = Field(default_factory=list, max_length=20)


class QuotedItem(RestockItem):
    unit_price: float = Field(ge=0)
    sku: str
    dietary_tags: list[str] = Field(default_factory=list)
    allergens: list[str] = Field(default_factory=list)
    metadata_complete: bool = False
    market_median_price: float | None = Field(default=None, ge=0)
    market_price_source: str | None = None


class OrderStatus(StrEnum):
    PENDING_APPROVAL = "pending_approval"
    SUBMITTED = "submitted"
    BLOCKED = "blocked"
    CANCELLED = "cancelled"


class OrderIntent(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid4()))
    status: OrderStatus
    items: list[QuotedItem]
    estimated_total: float = Field(ge=0)
    currency: str
    summary: str
    policy_flags: list[str] = Field(default_factory=list)
    approval_reasons: list[str] = Field(default_factory=list)
    provider: str = "mock"
    external_id: str | None = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class AirAssessment(BaseModel):
    score: float = Field(ge=0, le=1)
    state: Literal["warming_up", "unknown", "normal", "watch", "high"]
    per_sensor: list[float]
    persistent: bool = False
    explanation: str
