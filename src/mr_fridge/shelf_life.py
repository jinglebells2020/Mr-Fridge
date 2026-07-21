from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

from .models import Detection, PrintedDateEvidence, VisibleCondition


def normalize_food_name(value: str) -> str:
    """Normalize a model-provided name without forcing it into a closed vocabulary."""

    return " ".join(re.sub(r"[^a-z0-9]+", " ", value.casefold()).split())


@dataclass(frozen=True, slots=True)
class ShelfLifeEntry:
    canonical_name: str
    aliases: tuple[str, ...]
    minimum_days: int | None
    maximum_days: int | None
    clock_start: str
    source: dict[str, Any]


class ShelfLifeRegistry:
    def __init__(self, entries: dict[str, ShelfLifeEntry], dataset: dict[str, Any]):
        self.entries = entries
        self.dataset = dataset
        aliases: dict[str, str] = {}
        for canonical_name, entry in entries.items():
            aliases[normalize_food_name(canonical_name)] = canonical_name
            for alias in entry.aliases:
                aliases[normalize_food_name(alias)] = canonical_name
        self.aliases = aliases

    @classmethod
    def from_path(cls, path: Path) -> "ShelfLifeRegistry":
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            raw_entries = payload["entries"]
            dataset = payload["dataset"]
        except (OSError, KeyError, TypeError, json.JSONDecodeError) as exc:
            raise RuntimeError(f"invalid shelf-life dataset at {path}") from exc
        if not isinstance(raw_entries, dict) or not isinstance(dataset, dict):
            raise RuntimeError(f"invalid shelf-life dataset at {path}")

        entries: dict[str, ShelfLifeEntry] = {}
        for raw_canonical, raw_entry in raw_entries.items():
            if not isinstance(raw_canonical, str) or not isinstance(raw_entry, dict):
                raise RuntimeError(f"invalid shelf-life entry at {path}")
            canonical = normalize_food_name(raw_canonical)
            aliases = raw_entry.get("aliases", [])
            source = raw_entry.get("source")
            minimum = raw_entry.get("minimum_days")
            maximum = raw_entry.get("maximum_days")
            if (
                not canonical
                or not isinstance(aliases, list)
                or not all(
                    isinstance(item, str) and normalize_food_name(item)
                    for item in aliases
                )
                or not isinstance(source, dict)
                or (
                    minimum is not None
                    and (not isinstance(minimum, int) or minimum < 0)
                )
                or (
                    maximum is not None
                    and (not isinstance(maximum, int) or maximum < 0)
                )
                or (minimum is not None and maximum is not None and maximum < minimum)
            ):
                raise RuntimeError(f"invalid shelf-life entry for {raw_canonical!r}")
            entries[canonical] = ShelfLifeEntry(
                canonical_name=canonical,
                aliases=tuple(aliases),
                minimum_days=minimum,
                maximum_days=maximum,
                clock_start=str(raw_entry.get("clock_start") or "unknown"),
                source=dict(source),
            )
        return cls(entries, dict(dataset))

    def canonicalize(self, observed_name: str) -> str:
        normalized = normalize_food_name(observed_name)
        if not normalized:
            raise ValueError("food name is empty after normalization")
        return self.aliases.get(normalized, normalized)

    def entry_for(
        self, observed_name: str, canonical_name: str
    ) -> ShelfLifeEntry | None:
        observed_key = self.aliases.get(normalize_food_name(observed_name))
        if observed_key is not None:
            return self.entries.get(observed_key)
        return self.entries.get(normalize_food_name(canonical_name))

    def enrich(self, detection: Detection) -> Detection:
        """Normalize identity and attach FoodKeeper guidance without inventing age."""

        observed_name = detection.observed_name or detection.label
        canonical = self.canonicalize(observed_name)
        entry = self.entry_for(observed_name, canonical)
        source: dict[str, Any] | None = None
        if entry is not None:
            source = {
                **entry.source,
                "clock_start": entry.clock_start,
                "minimum_days": entry.minimum_days,
                "maximum_days": entry.maximum_days,
            }

        return detection.model_copy(
            update={
                "label": canonical,
                "observed_name": normalize_food_name(observed_name),
                "shelf_life_source": source,
            }
        )

    def assess_freshness(
        self,
        label: str,
        *,
        first_seen_at: datetime | None,
        visible_condition: VisibleCondition,
        printed_date: PrintedDateEvidence | None,
        now: datetime,
    ) -> dict[str, Any]:
        """Combine a persisted observation clock with visible, auditable evidence."""

        entry = self.entry_for(label, label)
        days_remaining: int | None = None
        age_days: int | None = None
        basis = "unknown"
        printed_override = False

        if (
            printed_date is not None
            and printed_date.kind in {"use_by", "best_before"}
            and printed_date.confidence >= 0.9
        ):
            days_remaining = (printed_date.date - now.date()).days
            basis = "legible_printed_date"
            printed_override = True
        elif (
            first_seen_at is not None
            and entry is not None
            and entry.maximum_days is not None
        ):
            age_days = max(0, (now.date() - first_seen_at.date()).days)
            days_remaining = entry.maximum_days - age_days
            basis = "first_seen_plus_foodkeeper"
        elif first_seen_at is not None:
            age_days = max(0, (now.date() - first_seen_at.date()).days)
            basis = "first_seen_no_numeric_guidance"

        age_risk = "unknown"
        if days_remaining is not None:
            maximum_days = entry.maximum_days if entry is not None else None
            review_window = max(1, round(maximum_days * 0.25)) if maximum_days else 1
            age_risk = (
                "high"
                if days_remaining <= 0
                else "medium"
                if days_remaining <= review_window
                else "low"
            )

        condition_risk = "unknown"
        if visible_condition.visible_spoilage == "clear":
            condition_risk = "high"
        elif (
            visible_condition.visible_spoilage == "possible"
            or visible_condition.ripeness == "overripe"
            or visible_condition.browning in {"moderate", "severe"}
            or visible_condition.wilting in {"moderate", "severe"}
        ):
            condition_risk = "medium"
        elif any(
            value != "unknown"
            for value in (
                visible_condition.ripeness,
                visible_condition.browning,
                visible_condition.wilting,
                visible_condition.visible_spoilage,
            )
        ):
            condition_risk = "low"

        order = {"unknown": 0, "low": 1, "medium": 2, "high": 3}
        risk = max((age_risk, condition_risk), key=order.__getitem__)
        return {
            "age_days": age_days,
            "estimated_days_remaining": days_remaining,
            "spoilage_risk": risk,
            "age_risk": age_risk,
            "visible_condition_risk": condition_risk,
            "basis": basis,
            "printed_date_override": printed_override,
        }


@lru_cache(maxsize=8)
def load_shelf_life_registry(path: str) -> ShelfLifeRegistry:
    return ShelfLifeRegistry.from_path(Path(path))
