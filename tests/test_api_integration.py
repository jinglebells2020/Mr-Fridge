from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from mr_fridge.api import create_app
from mr_fridge.config import Settings


@pytest.mark.asyncio
async def test_simulated_door_cycle_captures_inventory_once(tmp_path: Path) -> None:
    settings = Settings(
        database_path=tmp_path / "integration.db",
        web_directory=tmp_path / "no-dashboard",
        capture_directory=tmp_path / "captures",
        capture_delay_seconds=0,
        camera_backend="mock",
        vision_backend="mock",
        llm_backend="mock",
        serial_port=None,
    )
    app = create_app(settings)

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            first_response = await client.post("/api/simulate/door-cycle")
            response = await client.post("/api/simulate/door-cycle")
            inventory_response = await client.get("/api/inventory")
            event_response = await client.get("/api/events")
            status_response = await client.get("/api/status")

    assert first_response.status_code == 200
    assert first_response.json()["capture"]["changes"] == []
    assert response.status_code == 200
    payload = response.json()
    assert payload["telemetry"]["door_open"] is False
    assert payload["capture"]["status"] == "processed"
    assert payload["capture"]["detection_count"] == 13
    assert Path(payload["capture"]["image_path"]).is_file()

    assert inventory_response.status_code == 200
    quantities = {item["label"]: item["quantity"] for item in inventory_response.json()}
    assert quantities == {"apple": 4, "egg": 6, "milk carton": 1, "yogurt": 2}

    event_kinds = [event["kind"] for event in event_response.json()]
    assert event_kinds.count("door_opened") == 2
    assert event_kinds.count("door_closed") == 2
    assert event_kinds.count("capture_processed") == 2

    status = status_response.json()
    assert status["door"] == "closed"
    assert status["camera_mode"] == "event-driven"
    assert status["inventory_items"] == 13


@pytest.mark.asyncio
async def test_optional_access_token_and_https_policy_protect_all_api_routes(
    tmp_path: Path,
) -> None:
    settings = Settings(
        database_path=tmp_path / "secure.db",
        web_directory=tmp_path / "web",
        capture_directory=tmp_path / "captures",
        recording_directory=tmp_path / "recordings",
        camera_backend="mock",
        video_backend="phone",
        vision_backend="mock",
        llm_backend="mock",
        serial_port=None,
        access_token="judge-demo-secret",
        require_https=True,
    )
    app = create_app(settings)

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            insecure = await client.get("/api/status")
            missing_token = await client.get(
                "/api/status", headers={"X-Forwarded-Proto": "https"}
            )
            authenticated = await client.get(
                "/api/status",
                headers={
                    "X-Forwarded-Proto": "https",
                    "X-Mr-Fridge-Token": "judge-demo-secret",
                },
            )
            public_health = await client.get("/healthz")

    assert insecure.status_code == 426
    assert missing_token.status_code == 401
    assert missing_token.headers["www-authenticate"] == "MrFridgeToken"
    assert authenticated.status_code == 200
    assert public_health.status_code == 200


@pytest.mark.asyncio
async def test_unconfigured_tokens_leave_the_complete_test_workflow_open(
    tmp_path: Path,
) -> None:
    settings = Settings(
        database_path=tmp_path / "open.db",
        web_directory=tmp_path / "web",
        capture_directory=tmp_path / "captures",
        recording_directory=tmp_path / "recordings",
        camera_backend="mock",
        video_backend="phone",
        vision_backend="mock",
        llm_backend="mock",
        serial_port=None,
        access_token=None,
        phone_camera_token=None,
    )
    app = create_app(settings)

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="https://test"
        ) as client:
            status = await client.get("/api/status")
            profile = await client.get("/api/profile")
            saved_profile = await client.put("/api/profile", json=profile.json())
            storage = await client.get("/api/ops/storage")
            judge_pass = await client.post("/api/demo-tokens", json={})
            opened = await client.post("/api/simulate/door/open")
            heartbeat = await client.post("/api/camera/phone/heartbeat", json={})
            recognition = await client.post("/api/scan/live")
            closed = await client.post("/api/simulate/door/close")

    assert status.status_code == 200
    assert profile.status_code == 200
    assert saved_profile.status_code == 200
    assert storage.status_code == 200
    assert judge_pass.status_code == 201
    assert opened.status_code == 200
    assert opened.json()["preview_available"] is True
    assert heartbeat.status_code == 200
    assert recognition.status_code == 200
    assert recognition.json()["vision_backend"] == "mock"
    assert closed.status_code == 200


def test_tls_certificate_and_key_must_be_configured_as_a_pair(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="ssl_certfile and ssl_keyfile"):
        Settings(ssl_certfile=tmp_path / "certificate.pem")
