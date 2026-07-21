from __future__ import annotations

import hashlib
import re
from datetime import datetime
from urllib.parse import urlparse

import httpx
import pytest
from fastapi.routing import APIRoute

from mr_fridge.api import create_app
from mr_fridge.config import Settings


def settings_for(tmp_path) -> Settings:
    return Settings(
        database_path=tmp_path / "demo-token.db",
        web_directory=tmp_path / "web",
        capture_directory=tmp_path / "captures",
        recording_directory=tmp_path / "recordings",
        camera_backend="mock",
        video_backend="phone",
        vision_backend="mock",
        llm_backend="mock",
        serial_port=None,
        access_token="owner-secret",
        demo_token_ttl_seconds=900,
    )


def owner_headers() -> dict[str, str]:
    return {"X-Mr-Fridge-Token": "owner-secret"}


def demo_token_from_url(url: str) -> str:
    fragment = urlparse(url).fragment
    assert fragment.startswith("demo=")
    return fragment.removeprefix("demo=")


@pytest.mark.asyncio
async def test_demo_token_is_short_lived_read_only_and_revocable(tmp_path) -> None:
    app = create_app(settings_for(tmp_path))

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="https://test"
        ) as client:
            minted = await client.post(
                "/api/demo-tokens",
                headers=owner_headers(),
                json={},
            )
            assert minted.status_code == 201
            grant = minted.json()
            token = demo_token_from_url(grant["demo_url"])
            demo_headers = {"X-Mr-Fridge-Demo-Token": token}

            created = datetime.fromisoformat(grant["created_at"])
            expires = datetime.fromisoformat(grant["expires_at"])
            assert 899 <= (expires - created).total_seconds() <= 901
            assert grant["read_only"] is True
            assert grant["qr_data_uri"].startswith("data:image/png;base64,")
            assert "owner-secret" not in minted.text

            for path in (
                "/api/status",
                "/api/camera/state",
                "/api/recognition/state",
                "/api/inventory",
            ):
                response = await client.get(path, headers=demo_headers)
                assert response.status_code == 200, path
            preview = await client.get("/api/camera/preview.jpg", headers=demo_headers)
            assert preview.status_code == 409

            for path in (
                "/api/profile",
                "/api/orders",
                "/api/alerts",
                "/api/events",
                "/api/demo-tokens",
                "/api/grocery/providers",
                "/api/ops/storage",
            ):
                response = await client.get(path, headers=demo_headers)
                assert response.status_code == 401, path

            listed = await client.get("/api/demo-tokens", headers=owner_headers())
            assert listed.status_code == 200
            assert token not in listed.text
            assert listed.json()[0]["active"] is True

            revoked = await client.delete(
                f"/api/demo-tokens/{grant['id']}",
                headers=owner_headers(),
            )
            assert revoked.status_code == 200
            assert revoked.json() == {"id": grant["id"], "revoked": True}
            after_revoke = await client.get("/api/status", headers=demo_headers)
            assert after_revoke.status_code == 401


@pytest.mark.asyncio
async def test_demo_token_gets_401_on_every_registered_write_endpoint(tmp_path) -> None:
    app = create_app(settings_for(tmp_path))

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="https://test"
        ) as client:
            minted = await client.post(
                "/api/demo-tokens",
                headers=owner_headers(),
                json={},
            )
            token = demo_token_from_url(minted.json()["demo_url"])
            demo_headers = {"X-Mr-Fridge-Demo-Token": token}

            write_routes: list[tuple[str, str]] = []
            for route in app.routes:
                if not isinstance(route, APIRoute) or not route.path.startswith(
                    "/api/"
                ):
                    continue
                path = re.sub(r"\{[^}]+\}", "test-id", route.path)
                for method in sorted(route.methods or set()):
                    if method in {"POST", "PUT", "PATCH", "DELETE"}:
                        write_routes.append((method, path))

            assert write_routes
            for method, path in write_routes:
                response = await client.request(
                    method,
                    path,
                    headers=demo_headers,
                    json={},
                )
                assert response.status_code == 401, (method, path, response.text)


@pytest.mark.asyncio
async def test_expired_demo_token_is_rejected(tmp_path) -> None:
    app = create_app(settings_for(tmp_path))
    raw_token = "expired-demo-token"

    async with app.router.lifespan_context(app):
        app.state.controller.db.create_demo_token(
            hashlib.sha256(raw_token.encode()).hexdigest(),
            ttl_seconds=-1,
        )
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="https://test"
        ) as client:
            response = await client.get(
                "/api/status",
                headers={"X-Mr-Fridge-Demo-Token": raw_token},
            )

    assert response.status_code == 401
