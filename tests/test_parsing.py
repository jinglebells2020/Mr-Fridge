from __future__ import annotations

import json

import pytest

from mr_fridge.models import FirmwareEvent, Telemetry
from mr_fridge.serial_protocol import ProtocolError, parse_firmware_line
from mr_fridge.vision import (
    LocateAnythingParseError,
    parse_detection_response,
    parse_locateanything_answer,
)


def test_locateanything_parser_normalises_labels_and_coordinates() -> None:
    answer = (
        "<ref>  milk   carton </ref>"
        "<box><100><200><500><800></box>"
        "<box><600><100><900><400></box>"
        "<ref>apple</ref><box><0><0><1000><1000></box>"
    )

    parsed = parse_locateanything_answer(answer, default_confidence=0.91)

    assert [item.label for item in parsed] == ["milk carton", "milk carton", "apple"]
    assert parsed[0].confidence == 0.91
    assert parsed[0].box.model_dump() == {"x1": 0.1, "y1": 0.2, "x2": 0.5, "y2": 0.8}
    assert parsed[2].box.model_dump() == {"x1": 0.0, "y1": 0.0, "x2": 1.0, "y2": 1.0}


@pytest.mark.parametrize(
    "answer",
    [
        "<box><10><10><20><20></box>",
        "<ref>egg</ref><box><500><100><400><300></box>",
        "<ref>egg</ref><box><10><10><1001><100></box>",
        "prefix <ref>egg</ref><box><10><20><30><40></box>",
        "<ref>egg</ref><box><10><20><30><40></box> suffix",
        "<ref>egg</ref>",
        "<ref>egg</ref><box>none</box><box><10><20><30><40></box>",
    ],
)
def test_locateanything_parser_rejects_structurally_invalid_answers(answer: str) -> None:
    with pytest.raises(LocateAnythingParseError):
        parse_locateanything_answer(answer)


def test_locateanything_parser_recognises_explicit_no_object_answer() -> None:
    assert parse_locateanything_answer("  <box>none</box>\n") == []


def test_locateanything_parser_accepts_worker_terminal_token() -> None:
    answer = "<ref>milk carton</ref><box>None</box><|im_end|>"

    assert parse_locateanything_answer(answer, expected_labels=["milk carton"]) == []


@pytest.mark.parametrize(
    "answer",
    [
        "<|im_end|><ref>milk carton</ref><box>None</box>",
        "<ref>milk carton</ref><|im_end|><box>None</box>",
        "<ref>milk carton</ref><box>None</box><|im_end|>trailing",
        "<ref>milk carton</ref><box>None</box><|im_end|><|im_end|>",
    ],
)
def test_locateanything_parser_rejects_misplaced_terminal_token(answer: str) -> None:
    with pytest.raises(LocateAnythingParseError, match="unexpected text"):
        parse_locateanything_answer(answer, expected_labels=["milk carton"])


def test_locateanything_parser_accepts_per_label_none_answers() -> None:
    answer = (
        "<ref>milk carton</ref><box>None</box>"
        "<ref>egg</ref><box>NONE</box>"
    )

    assert parse_locateanything_answer(answer) == []


def test_locateanything_parser_accepts_mixed_none_and_numeric_boxes() -> None:
    answer = (
        "<ref>milk carton</ref><box>None</box>"
        "<ref>egg</ref><box><10><20><30><40></box>"
        "<ref>apple</ref><box>none</box>"
    )

    parsed = parse_locateanything_answer(answer)

    assert [item.label for item in parsed] == ["egg"]
    assert parsed[0].box.model_dump() == {"x1": 0.01, "y1": 0.02, "x2": 0.03, "y2": 0.04}


def test_locateanything_parser_validates_complete_expected_label_coverage() -> None:
    answer = "<ref> Milk   Carton </ref><box>None</box><ref>egg</ref><box>none</box>"

    assert parse_locateanything_answer(
        answer,
        expected_labels=["milk carton", "egg"],
    ) == []


def test_locateanything_parser_rejects_omitted_expected_label() -> None:
    answer = "<ref>milk carton</ref><box>none</box>"

    with pytest.raises(LocateAnythingParseError, match="omitted requested labels: egg"):
        parse_locateanything_answer(answer, expected_labels=["milk carton", "egg"])


@pytest.mark.parametrize(
    "invalid_block, message",
    [
        ("<ref>apple</ref><box><900><100><100><400></box>", "invalid geometry"),
        ("<ref>apple</ref><box><10><20><1001><400></box>", "out of range"),
        ("<ref>apple</ref><box><oops><20><30><40></box>", "unexpected text"),
        (
            "<ref>apple</ref><box>none</box><box><10><20><30><40></box>",
            "orphan box",
        ),
    ],
)
def test_locateanything_parser_rejects_bad_block_alongside_valid_box(
    invalid_block: str,
    message: str,
) -> None:
    answer = "<ref>egg</ref><box><10><20><30><40></box>" + invalid_block

    with pytest.raises(LocateAnythingParseError, match=message):
        parse_locateanything_answer(answer, expected_labels=["egg", "apple"])


@pytest.mark.parametrize(
    "answer",
    [
        "",
        "No matching objects were found.",
        "<ref>milk carton</ref><box><900><100><100><400></box>",
        "<box>none</box> trailing output",
    ],
)
def test_locateanything_parser_rejects_output_without_valid_detections(answer: str) -> None:
    with pytest.raises(LocateAnythingParseError):
        parse_locateanything_answer(answer)


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"detections": []},
        {"complete": True, "labels": ["milk carton"]},
        {"complete": True, "labels": ["egg"], "detections": []},
        {"complete": False, "labels": ["milk carton"], "detections": []},
    ],
)
def test_edge_rejects_incomplete_gpu_response(payload: object) -> None:
    with pytest.raises(RuntimeError, match="incomplete response"):
        parse_detection_response(payload, ["milk carton"])


def test_edge_accepts_explicit_complete_empty_gpu_response() -> None:
    assert (
        parse_detection_response(
            {"complete": True, "labels": ["milk carton"], "detections": []},
            ["milk carton"],
        )
        == []
    )


def telemetry_frame() -> dict:
    return {
        "v": 1,
        "type": "telemetry",
        "device_id": "arduino-test",
        "seq": 9,
        "uptime_ms": 45_000,
        "door_open": False,
        "mq_raw": [100, 101, 102, 103, 104, 105],
        "mq_filtered": [100.0, 101.0, 102.0, 103.0, 104.0, 105.0],
        "mq_baseline": [99.0, 100.0, 101.0, 102.0, 103.0, 104.0],
        "warmed_up": True,
    }


def test_firmware_parser_accepts_utf8_bytes_telemetry() -> None:
    frame = parse_firmware_line((json.dumps(telemetry_frame()) + "\r\n").encode())

    assert isinstance(frame, Telemetry)
    assert frame.device_id == "arduino-test"
    assert frame.seq == 9
    assert len(frame.mq_filtered) == 6


def test_firmware_parser_accepts_event_frame() -> None:
    frame = parse_firmware_line(
        json.dumps(
            {
                "type": "event",
                "device_id": "arduino-test",
                "seq": 10,
                "uptime_ms": 45_100,
                "event": "door_closed",
            }
        )
    )

    assert isinstance(frame, FirmwareEvent)
    assert frame.event == "door_closed"


@pytest.mark.parametrize(
    "line, message",
    [
        (b"\xff", "invalid firmware JSON"),
        ("not-json", "invalid firmware JSON"),
        ("[]", "firmware JSON must be an object"),
        ("null", "firmware JSON must be an object"),
        ("42", "firmware JSON must be an object"),
        ('{"type":"unknown"}', "unsupported firmware frame type"),
        (json.dumps({"type": "event", "event": "knock"}), "invalid event frame"),
        (json.dumps({**telemetry_frame(), "mq_raw": [1, 2]}), "invalid telemetry frame"),
        (json.dumps({**telemetry_frame(), "v": 2}), "invalid telemetry frame"),
    ],
)
def test_firmware_parser_rejects_bad_frames(line: bytes | str, message: str) -> None:
    with pytest.raises(ProtocolError, match=message):
        parse_firmware_line(line)


@pytest.mark.parametrize(
    "field,value",
    [
        ("seq", -1),
        ("uptime_ms", -1),
        ("mq_raw", [-1, 1, 1, 1, 1, 1]),
        ("mq_filtered", [float("nan"), 1, 1, 1, 1, 1]),
        ("mq_baseline", [1024, 1, 1, 1, 1, 1]),
    ],
)
def test_firmware_parser_rejects_invalid_adc_domain_values(
    field: str, value: object
) -> None:
    frame = telemetry_frame()
    frame[field] = value

    with pytest.raises(ProtocolError, match="invalid telemetry frame"):
        parse_firmware_line(json.dumps(frame))
