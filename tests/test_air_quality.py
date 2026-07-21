from __future__ import annotations

from mr_fridge.air_quality import AirQualityMonitor

from conftest import make_telemetry


def test_air_anomaly_requires_configured_persistence() -> None:
    monitor = AirQualityMonitor(threshold=0.5, persistence=3)
    anomaly = make_telemetry(readings=[200.0] * 6)

    first = monitor.evaluate(anomaly)
    second = monitor.evaluate(anomaly)
    third = monitor.evaluate(anomaly)

    assert first.state == "watch"
    assert second.state == "watch"
    assert not first.persistent and not second.persistent
    assert third.state == "high"
    assert third.persistent
    assert third.score == 1.0


def test_warmup_gate_resets_anomaly_persistence() -> None:
    monitor = AirQualityMonitor(threshold=0.5, persistence=3)
    anomaly = make_telemetry(readings=[200.0] * 6)
    monitor.evaluate(anomaly)
    monitor.evaluate(anomaly)

    gated = monitor.evaluate(make_telemetry(warmed_up=False))
    after_gate = [monitor.evaluate(anomaly) for _ in range(2)]

    assert gated.state == "warming_up"
    assert gated.score == 0
    assert gated.per_sensor == [0.0] * 6
    assert all(not assessment.persistent for assessment in after_gate)
    assert monitor.evaluate(anomaly).persistent


def test_open_door_gate_resets_anomaly_persistence() -> None:
    monitor = AirQualityMonitor(threshold=0.5, persistence=3)
    anomaly = make_telemetry(readings=[200.0] * 6)
    monitor.evaluate(anomaly)
    monitor.evaluate(anomaly)

    gated = monitor.evaluate(make_telemetry(readings=[200.0] * 6, door_open=True))
    after_gate = [monitor.evaluate(anomaly) for _ in range(2)]

    assert gated.state == "unknown"
    assert not gated.persistent
    assert gated.per_sensor == [0.0] * 6
    assert all(not assessment.persistent for assessment in after_gate)
    assert monitor.evaluate(anomaly).persistent


def test_quality_flag_gate_resets_anomaly_persistence() -> None:
    monitor = AirQualityMonitor(threshold=0.5, persistence=3)
    anomaly = make_telemetry(readings=[200.0] * 6)
    monitor.evaluate(anomaly)
    monitor.evaluate(anomaly)

    gated = monitor.evaluate(
        make_telemetry(readings=[200.0] * 6, quality_flags=["adc_saturated"])
    )
    after_gate = [monitor.evaluate(anomaly) for _ in range(2)]

    assert gated.state == "unknown"
    assert "adc_saturated" in gated.explanation
    assert all(not assessment.persistent for assessment in after_gate)
    assert monitor.evaluate(anomaly).persistent


def test_single_sensor_spike_does_not_raise_anomaly() -> None:
    monitor = AirQualityMonitor(threshold=0.5, persistence=1)

    assessment = monitor.evaluate(make_telemetry(readings=[300.0, 100, 100, 100, 100, 100]))

    assert assessment.state == "normal"
    assert not assessment.persistent
