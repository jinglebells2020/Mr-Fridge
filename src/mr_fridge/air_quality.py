from __future__ import annotations

import math

from .models import AirAssessment, Telemetry


class AirQualityMonitor:
    """Fuses relative MQ movement into an anomaly score.

    This deliberately does not estimate gas concentrations or food safety. MQ
    channels are cross-sensitive, so the useful MVP signal is persistent movement
    away from a device-specific clean-fridge baseline.
    """

    def __init__(self, threshold: float = 0.58, persistence: int = 3):
        self.threshold = threshold
        self.required_persistence = persistence
        self._smoothed_score: float | None = None
        self._high_windows = 0

    def evaluate(self, telemetry: Telemetry) -> AirAssessment:
        if not telemetry.warmed_up:
            self._high_windows = 0
            return AirAssessment(
                score=0,
                state="warming_up",
                per_sensor=[0.0] * 6,
                explanation="MQ heaters or clean-air calibration are still warming up.",
            )

        if telemetry.door_open:
            self._high_windows = 0
            return AirAssessment(
                score=self._smoothed_score or 0,
                state="unknown",
                per_sensor=[0.0] * 6,
                explanation="Door is open; room air makes this sample unsuitable for spoilage trending.",
            )

        if telemetry.quality_flags:
            self._high_windows = 0
            return AirAssessment(
                score=self._smoothed_score or 0,
                state="unknown",
                per_sensor=[0.0] * 6,
                explanation="Sensor quality gate is active: " + ", ".join(telemetry.quality_flags),
            )

        deviations: list[float] = []
        for reading, baseline in zip(telemetry.mq_filtered, telemetry.mq_baseline, strict=True):
            if baseline <= 1:
                deviations.append(0.0)
                continue
            # Log-distance handles upward/downward module wiring and prevents one
            # large raw channel from dominating merely because of ADC offset.
            distance = abs(math.log((reading + 1.0) / (baseline + 1.0)))
            deviations.append(min(1.0, distance / 0.35))

        ordered = sorted(deviations, reverse=True)
        # Require agreement: combine the three most changed sensors but penalise
        # a lone spike. Actual weights must be tuned with labelled fridge data.
        agreement = sum(ordered[:3]) / 3.0
        agreeing_channels = sum(value >= 0.45 for value in deviations)
        raw_score = agreement * min(1.0, agreeing_channels / 2.0)
        if self._smoothed_score is None:
            self._smoothed_score = raw_score
        else:
            self._smoothed_score = 0.35 * raw_score + 0.65 * self._smoothed_score

        if self._smoothed_score >= self.threshold:
            self._high_windows += 1
        else:
            self._high_windows = max(0, self._high_windows - 1)

        persistent = self._high_windows >= self.required_persistence
        if persistent:
            state = "high"
            explanation = (
                "Persistent multi-sensor air anomaly. Inspect the fridge; this is not a food-safety test."
            )
        elif self._smoothed_score >= self.threshold * 0.65:
            state = "watch"
            explanation = "Air pattern is drifting; waiting for persistent confirmation."
        else:
            state = "normal"
            explanation = "Air pattern is near the calibrated clean-fridge baseline."

        return AirAssessment(
            score=round(self._smoothed_score, 4),
            state=state,
            per_sensor=[round(value, 4) for value in deviations],
            persistent=persistent,
            explanation=explanation,
        )
