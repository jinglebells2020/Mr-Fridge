from __future__ import annotations

import json
from typing import Any

from pydantic import ValidationError

from .models import FirmwareEvent, Telemetry


class ProtocolError(ValueError):
    pass


def parse_firmware_line(line: bytes | str) -> Telemetry | FirmwareEvent:
    try:
        text = line.decode("utf-8") if isinstance(line, bytes) else line
        decoded: Any = json.loads(text.strip())
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ProtocolError(f"invalid firmware JSON: {exc}") from exc
    if not isinstance(decoded, dict):
        raise ProtocolError("firmware JSON must be an object")
    payload: dict[str, Any] = decoded

    try:
        if payload.get("type") == "telemetry":
            return Telemetry.model_validate(payload)
        if payload.get("type") == "event":
            return FirmwareEvent.model_validate(payload)
    except ValidationError as exc:
        raise ProtocolError(f"invalid {payload.get('type', 'unknown')} frame: {exc}") from exc
    raise ProtocolError("unsupported firmware frame type")
