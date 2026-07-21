from __future__ import annotations

import asyncio
import base64
import hashlib
import logging
import secrets
from contextlib import asynccontextmanager
from io import BytesIO
from uuid import uuid4

import httpx
import qrcode
import uvicorn
from fastapi import FastAPI, File, Header, HTTPException, Query, Request, UploadFile
from fastapi.responses import JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from PIL import Image, UnidentifiedImageError

from .commerce import (
    InstacartShoppingListClient,
    KrogerCatalogClient,
    StripeTestCheckout,
)
from .config import Settings, get_settings
from .controller import FridgeController
from .food_age import inventory_with_age
from .models import DemoTokenRequest, FirmwareEvent, OrderStatus, Telemetry, UserProfile
from .ordering import MockMerchant
from .spending import SpendingAnalyzer


def create_app(settings: Settings | None = None) -> FastAPI:
    configuration = settings or get_settings()
    controller = FridgeController(configuration)
    kroger = (
        KrogerCatalogClient(
            configuration.kroger_client_id,
            configuration.kroger_client_secret,
        )
        if configuration.kroger_client_id and configuration.kroger_client_secret
        else None
    )
    instacart = (
        InstacartShoppingListClient(
            configuration.instacart_api_key,
            configuration.instacart_environment,
        )
        if configuration.instacart_api_key
        else None
    )
    stripe: StripeTestCheckout | None = None
    stripe_configuration_error: str | None = None
    if configuration.stripe_secret_key:
        try:
            stripe = StripeTestCheckout(
                configuration.stripe_secret_key,
                configuration.stripe_success_url,
                configuration.stripe_cancel_url,
            )
        except ValueError:
            stripe_configuration_error = "only Stripe test-mode keys are accepted"

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        application.state.controller = controller
        await controller.start()
        try:
            yield
        finally:
            await controller.stop()

    api = FastAPI(
        title="Mr. Fridge",
        version="0.1.0",
        description="Event-driven fridge monitoring and policy-guarded restocking",
        lifespan=lifespan,
    )

    demo_read_paths = frozenset(
        {
            "/api/status",
            "/api/camera/state",
            "/api/camera/preview.jpg",
            "/api/recognition/state",
            "/api/inventory",
        }
    )

    def token_hash(token: str) -> str:
        return hashlib.sha256(token.encode("utf-8")).hexdigest()

    def unauthorized(detail: str, scheme: str) -> JSONResponse:
        return JSONResponse(
            status_code=401,
            content={"detail": detail},
            headers={"WWW-Authenticate": scheme},
        )

    @api.middleware("http")
    async def secure_api(request: Request, call_next):
        if request.url.path.startswith("/api/"):
            forwarded_scheme = request.headers.get("x-forwarded-proto", "")
            scheme = forwarded_scheme.split(",", 1)[0].strip() or request.url.scheme
            if configuration.require_https and scheme != "https":
                return JSONResponse(
                    status_code=426,
                    content={"detail": "HTTPS is required for this API"},
                    headers={"Upgrade": "TLS/1.2, HTTP/1.1"},
                )
            expected = configuration.access_token
            presented_owner = request.headers.get("x-mr-fridge-token")
            presented_demo = request.headers.get("x-mr-fridge-demo-token")
            owner_authenticated = (
                presented_demo is None
                if expected is None
                else presented_owner is not None
                and secrets.compare_digest(presented_owner, expected)
            )
            if owner_authenticated:
                request.state.auth_scope = "owner"
            else:
                demo_authenticated = bool(
                    presented_demo
                    and controller.db.demo_token_is_valid(token_hash(presented_demo))
                )
                if not demo_authenticated:
                    return unauthorized(
                        "invalid or expired Mr. Fridge access token",
                        "MrFridgeToken",
                    )
                if (
                    request.method not in {"GET", "HEAD", "OPTIONS"}
                    or request.url.path not in demo_read_paths
                ):
                    return unauthorized(
                        "demo access is read-only for live view and recognition results",
                        "MrFridgeToken",
                    )
                request.state.auth_scope = "demo"
        return await call_next(request)

    def verify_phone_camera_token(token: str | None) -> None:
        expected = configuration.phone_camera_token
        if expected and token != expected:
            raise HTTPException(status_code=401, detail="invalid phone camera token")

    async def read_limited(request: Request, limit: int) -> bytes:
        chunks: list[bytes] = []
        size = 0
        async for chunk in request.stream():
            size += len(chunk)
            if size > limit:
                raise HTTPException(
                    status_code=413, detail="camera payload is too large"
                )
            chunks.append(chunk)
        return b"".join(chunks)

    @api.get("/healthz")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @api.get("/api/status")
    async def status() -> dict:
        return controller.status()

    @api.get("/api/camera/state")
    async def camera_state() -> dict:
        return controller.camera_activity.state()

    @api.get("/api/recognition/state")
    async def recognition_state() -> dict:
        return controller.recognition_state()

    @api.post("/api/demo-tokens", status_code=201)
    async def create_demo_token(
        request: Request,
        options: DemoTokenRequest,
    ) -> dict:
        token = secrets.token_urlsafe(32)
        ttl_seconds = options.ttl_seconds or configuration.demo_token_ttl_seconds
        grant = controller.db.create_demo_token(token_hash(token), ttl_seconds)
        forwarded_scheme = request.headers.get("x-forwarded-proto", "")
        scheme = forwarded_scheme.split(",", 1)[0].strip() or request.url.scheme
        forwarded_host = request.headers.get("x-forwarded-host", "")
        host = forwarded_host.split(",", 1)[0].strip() or request.headers.get(
            "host", request.url.netloc
        )
        demo_url = f"{scheme}://{host}/#demo={token}"
        qr = qrcode.QRCode(
            error_correction=qrcode.constants.ERROR_CORRECT_M,
            box_size=8,
            border=4,
        )
        qr.add_data(demo_url)
        qr.make(fit=True)
        qr_image = qr.make_image(fill_color="#111827", back_color="white")
        qr_buffer = BytesIO()
        qr_image.save(qr_buffer, format="PNG")
        return {
            "id": grant["id"],
            "created_at": grant["created_at"].isoformat(),
            "expires_at": grant["expires_at"].isoformat(),
            "read_only": True,
            "allowed_reads": sorted(demo_read_paths),
            "demo_url": demo_url,
            "qr_data_uri": (
                "data:image/png;base64,"
                + base64.b64encode(qr_buffer.getvalue()).decode("ascii")
            ),
        }

    @api.get("/api/demo-tokens")
    async def list_demo_tokens() -> list[dict]:
        return controller.db.list_demo_tokens()

    @api.delete("/api/demo-tokens/{token_id}")
    async def revoke_demo_token(token_id: str) -> dict:
        if not controller.db.revoke_demo_token(token_id):
            raise HTTPException(
                status_code=404, detail="demo token not found or revoked"
            )
        return {"id": token_id, "revoked": True}

    @api.post("/api/camera/phone/heartbeat")
    async def camera_phone_heartbeat(
        x_camera_token: str | None = Header(default=None),
    ) -> dict:
        verify_phone_camera_token(x_camera_token)
        return controller.camera_activity.phone_heartbeat()

    @api.post("/api/camera/phone/preview")
    async def camera_phone_preview(
        request: Request,
        session_id: str = Query(min_length=1, max_length=64),
        x_camera_token: str | None = Header(default=None),
    ) -> dict:
        verify_phone_camera_token(x_camera_token)
        if request.headers.get("content-type", "").split(";", 1)[0] != "image/jpeg":
            raise HTTPException(status_code=415, detail="JPEG preview required")
        payload = await read_limited(request, 2 * 1024 * 1024)
        try:
            with Image.open(BytesIO(payload)) as frame:
                if frame.format != "JPEG" or frame.width * frame.height > 4_000_000:
                    raise ValueError
                frame.verify()
        except (UnidentifiedImageError, OSError, SyntaxError, ValueError) as exc:
            raise HTTPException(
                status_code=422, detail="invalid preview frame"
            ) from exc
        accepted = await controller.camera_activity.accept_phone_preview(
            session_id, payload
        )
        if not accepted:
            raise HTTPException(status_code=409, detail="camera session is not active")
        return {"accepted": True}

    @api.post("/api/camera/esp32/frame")
    async def camera_esp32_frame(
        request: Request,
        x_session_id: str = Header(min_length=1, max_length=64),
        x_sequence: int = Header(ge=0, le=10_000_000),
        x_camera_token: str | None = Header(default=None),
    ) -> dict:
        verify_phone_camera_token(x_camera_token)
        if request.headers.get("content-type", "").split(";", 1)[0] != "image/jpeg":
            raise HTTPException(status_code=415, detail="JPEG frame required")
        payload = await read_limited(request, 2 * 1024 * 1024)
        try:
            with Image.open(BytesIO(payload)) as frame:
                if frame.format != "JPEG" or frame.width * frame.height > 4_000_000:
                    raise ValueError
                width, height = frame.size
                frame.verify()
        except (UnidentifiedImageError, OSError, SyntaxError, ValueError) as exc:
            raise HTTPException(
                status_code=422, detail="invalid ESP32 camera frame"
            ) from exc
        path = await controller.camera_activity.store_esp32_frame(
            x_session_id,
            x_sequence,
            payload,
        )
        if path is None:
            raise HTTPException(status_code=409, detail="camera session is not active")
        return {
            "accepted": True,
            "sequence": x_sequence,
            "width": width,
            "height": height,
        }

    @api.post("/api/camera/phone/chunk")
    async def camera_phone_chunk(
        request: Request,
        session_id: str = Query(min_length=1, max_length=64),
        sequence: int = Query(ge=0, le=1_000_000),
        x_camera_token: str | None = Header(default=None),
    ) -> dict:
        verify_phone_camera_token(x_camera_token)
        content_type = request.headers.get("content-type", "").split(";", 1)[0]
        suffix = {
            "video/webm": ".webm",
            "video/mp4": ".mp4",
            "application/octet-stream": ".bin",
        }.get(content_type)
        if suffix is None:
            raise HTTPException(
                status_code=415, detail="WebM or MP4 video chunk required"
            )
        payload = await read_limited(request, 8 * 1024 * 1024)
        if not payload:
            raise HTTPException(status_code=422, detail="empty video chunk")
        path = await controller.camera_activity.store_phone_chunk(
            session_id, sequence, payload, suffix
        )
        if path is None:
            raise HTTPException(status_code=409, detail="camera session is not active")
        return {"accepted": True, "sequence": sequence}

    @api.get("/api/camera/preview.jpg")
    async def camera_preview() -> Response:
        if not controller.camera_activity.active:
            raise HTTPException(status_code=409, detail="camera is sleeping")
        preview = controller.camera_activity.latest_preview()
        if preview is None:
            raise HTTPException(status_code=404, detail="preview is not available yet")
        payload, captured_at = preview
        return Response(
            content=payload,
            media_type="image/jpeg",
            headers={
                "Cache-Control": "no-store, max-age=0",
                "X-Captured-At": captured_at.isoformat(),
            },
        )

    @api.get("/api/camera/recordings")
    async def camera_recordings() -> list[dict]:
        root = configuration.recording_directory
        if not root.exists():
            return []
        sessions: list[dict] = []
        for directory in sorted(root.iterdir(), reverse=True):
            if not directory.is_dir():
                continue
            files = [path for path in directory.rglob("*") if path.is_file()]
            sessions.append(
                {
                    "session_id": directory.name,
                    "files": len(files),
                    "bytes": sum(path.stat().st_size for path in files),
                }
            )
        return sessions[:50]

    @api.get("/api/ops/storage")
    async def storage_usage() -> dict:
        return await asyncio.to_thread(controller.storage.usage)

    @api.get("/api/telemetry/latest")
    async def latest_telemetry():
        return controller.db.latest_telemetry()

    @api.post("/api/telemetry")
    async def ingest_telemetry(telemetry: Telemetry) -> dict:
        assessment = await controller.process_telemetry(telemetry)
        return {"accepted": True, "air": assessment.model_dump(mode="json")}

    @api.post("/api/events")
    async def ingest_event(event: FirmwareEvent) -> dict:
        await controller.process_firmware_event(event)
        return {"accepted": True, "camera": controller.camera_activity.state()}

    @api.get("/api/events")
    async def events(limit: int = Query(default=50, ge=1, le=500)) -> list[dict]:
        return controller.db.list_events(limit)

    @api.get("/api/inventory")
    async def inventory():
        telemetry = controller.db.latest_telemetry()
        return inventory_with_age(
            controller.db.list_inventory(),
            temperature_c=telemetry.temperature_c if telemetry else None,
        )

    @api.get("/api/profile")
    async def get_profile() -> UserProfile:
        return controller.db.get_profile()

    @api.post("/api/spending/analyze")
    async def analyze_spending_statement(
        statement: UploadFile = File(...),
        consent_store_aggregates: bool = Query(default=False),
        consent_external_llm: bool = Query(default=False),
    ) -> dict:
        if not consent_store_aggregates:
            raise HTTPException(
                status_code=400,
                detail="explicit consent is required before statement analysis",
            )
        content_type = statement.content_type or ""
        if content_type not in {
            "text/csv",
            "application/csv",
            "application/vnd.ms-excel",
            "text/plain",
        } and not (statement.filename or "").lower().endswith(".csv"):
            raise HTTPException(status_code=415, detail="export the statement as CSV")
        payload = await statement.read(2 * 1024 * 1024 + 1)
        if len(payload) > 2 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="statement exceeds 2 MB")
        try:
            analysis = await SpendingAnalyzer(configuration).analyze(
                payload,
                consent_external_llm=consent_external_llm,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return controller.db.add_spending_analysis(analysis)

    @api.get("/api/spending/latest")
    async def latest_spending_analysis():
        return controller.db.latest_spending_analysis()

    @api.put("/api/profile")
    async def put_profile(profile: UserProfile) -> UserProfile:
        return controller.db.save_profile(profile)

    @api.get("/api/alerts")
    async def alerts():
        return controller.db.list_alerts()

    @api.post("/api/alerts/{alert_id}/ack")
    async def acknowledge_alert(alert_id: str):
        alert = controller.db.acknowledge_alert(alert_id)
        if not alert:
            raise HTTPException(status_code=404, detail="alert not found")
        return alert

    @api.get("/api/orders")
    async def orders():
        return controller.db.list_orders()

    @api.get("/api/grocery/providers")
    async def grocery_providers() -> dict:
        """Report capabilities without exposing provider credentials."""

        return {
            "mock": {
                "configured": True,
                "demo_only": True,
                "catalog": True,
                "checkout": "local simulation",
            },
            "kroger": {
                "configured": kroger is not None,
                "catalog": True,
                "locations": True,
                "consumer_checkout": False,
                "note": "Foods Co/Kroger search and prices; checkout is not exposed by the public API.",
            },
            "instacart": {
                "configured": instacart is not None,
                "shopping_list_handoff": True,
                "consumer_checkout": "user reviews and completes on Instacart",
                "environment": configuration.instacart_environment,
            },
            "stripe": {
                "configured": stripe is not None,
                "test_mode_only": True,
                "demo_merchant_checkout": stripe is not None,
                "grocery_store_checkout": False,
                "configuration_error": stripe_configuration_error,
            },
        }

    @api.get("/api/grocery/stores")
    async def grocery_stores(
        zip_code: str = Query(
            default="94103",
            min_length=5,
            max_length=10,
            pattern=r"^\d{5}(?:-\d{4})?$",
        ),
        radius_miles: int = Query(default=10, ge=1, le=100),
    ) -> dict:
        if kroger is None:
            raise HTTPException(
                status_code=503, detail="Kroger catalog is not configured"
            )
        try:
            locations = await kroger.locations(zip_code, radius_miles)
        except (httpx.HTTPError, RuntimeError) as exc:
            logging.getLogger(__name__).warning(
                "Kroger location lookup failed: %s", exc
            )
            raise HTTPException(
                status_code=502, detail="Kroger location lookup failed"
            ) from exc
        return {
            "provider": "kroger",
            "zip_code": zip_code,
            "locations": locations,
            "checkout_supported": False,
        }

    @api.get("/api/grocery/products")
    async def grocery_products(
        term: str = Query(default="", max_length=80),
        provider: str = Query(default="mock", pattern=r"^(mock|kroger)$"),
        location_id: str | None = Query(default=None, min_length=1, max_length=40),
    ) -> dict:
        normalized_term = " ".join(term.lower().split())
        if provider == "mock":
            items = MockMerchant.catalog_items()
            if normalized_term:
                items = [
                    item for item in items if normalized_term in item["name"].lower()
                ]
            return {
                "provider": "mock",
                "demo_only": True,
                "products": items,
                "checkout_supported": "local simulation",
            }
        if kroger is None:
            raise HTTPException(
                status_code=503, detail="Kroger catalog is not configured"
            )
        resolved_location_id = location_id or configuration.kroger_location_id
        if not resolved_location_id:
            raise HTTPException(
                status_code=422,
                detail="a Kroger location_id is required for live prices",
            )
        if len(normalized_term) < 2:
            raise HTTPException(
                status_code=422, detail="enter at least two search characters"
            )
        try:
            products = await kroger.products(normalized_term, resolved_location_id)
        except (httpx.HTTPError, RuntimeError) as exc:
            logging.getLogger(__name__).warning("Kroger product lookup failed: %s", exc)
            raise HTTPException(
                status_code=502, detail="Kroger product lookup failed"
            ) from exc
        return {
            "provider": "kroger",
            "location_id": resolved_location_id,
            "products": products,
            "checkout_supported": False,
        }

    @api.post("/api/orders/{order_id}/instacart-link")
    async def create_instacart_link(order_id: str) -> dict:
        if instacart is None:
            raise HTTPException(status_code=503, detail="Instacart is not configured")
        order = controller.db.get_order(order_id)
        if order is None:
            raise HTTPException(status_code=404, detail="order not found")
        if order.status != OrderStatus.PENDING_APPROVAL or not order.items:
            raise HTTPException(
                status_code=409,
                detail="only a non-empty order awaiting approval can be handed off",
            )
        if order.policy_flags:
            raise HTTPException(
                status_code=409, detail="resolve policy blocks before handoff"
            )
        try:
            url = await instacart.create_order_link(order, controller.db.get_profile())
        except (httpx.HTTPError, RuntimeError) as exc:
            logging.getLogger(__name__).warning(
                "Instacart link creation failed: %s", exc
            )
            raise HTTPException(
                status_code=502, detail="Instacart link creation failed"
            ) from exc
        controller.db.add_event(
            "shopping_list_handoff_created",
            {
                "order_id": order.id,
                "provider": "instacart",
                "purchase_completed": False,
            },
        )
        return {
            "provider": "instacart",
            "url": url,
            "purchase_completed": False,
            "requires_user_review_and_checkout": True,
        }

    @api.post("/api/orders/{order_id}/stripe-test-session")
    async def create_stripe_test_session(order_id: str) -> dict:
        if stripe is None:
            detail = (
                stripe_configuration_error or "Stripe test checkout is not configured"
            )
            raise HTTPException(status_code=503, detail=detail)
        order = controller.db.get_order(order_id)
        if order is None:
            raise HTTPException(status_code=404, detail="order not found")
        if (
            order.provider != "mock"
            or order.status != OrderStatus.PENDING_APPROVAL
            or not order.items
            or order.policy_flags
        ):
            raise HTTPException(
                status_code=409,
                detail="Stripe test checkout is limited to an unblocked pending demo order",
            )
        try:
            session = await stripe.create_session(order)
        except (httpx.HTTPError, RuntimeError) as exc:
            logging.getLogger(__name__).warning("Stripe test session failed: %s", exc)
            raise HTTPException(
                status_code=502, detail="Stripe test session creation failed"
            ) from exc
        controller.db.add_event(
            "stripe_test_session_created",
            {"order_id": order.id, "demo_only": True, "purchase_completed": False},
        )
        return session

    @api.post("/api/orders/{order_id}/approve")
    async def approve_order(order_id: str):
        try:
            return await controller.ordering.submit(
                order_id,
                controller.db.get_profile(),
                explicit_approval=True,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="order not found") from exc
        except (ValueError, PermissionError) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @api.post("/api/orders/{order_id}/cancel")
    async def cancel_order(order_id: str):
        try:
            return controller.ordering.cancel(order_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="order not found") from exc
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @api.post("/api/scan/live")
    async def trigger_live_scan() -> dict:
        if not controller.camera_activity.state()["active"]:
            raise HTTPException(status_code=409, detail="camera session is not active")
        result = await controller.capture_inventory("live_session")
        if result.get("status") == "no_frame":
            raise HTTPException(
                status_code=409,
                detail="no recent frame is available from the active camera session",
            )
        if result.get("status") in {"skipped", "queued"}:
            raise HTTPException(
                status_code=409,
                detail="another recognition request is already running",
            )
        if result.get("status") == "error":
            raise HTTPException(status_code=502, detail=result.get("reason"))
        return {**result, "source": "live_camera"}

    @api.post("/api/scan")
    async def trigger_scan() -> dict:
        result = await controller.capture_inventory("manual")
        if result.get("status") in {"skipped", "queued"}:
            raise HTTPException(
                status_code=409,
                detail="another recognition request is already running",
            )
        if result.get("status") == "error":
            raise HTTPException(status_code=502, detail=result.get("reason"))
        return result

    @api.post("/api/captures")
    async def upload_capture(image: UploadFile = File(...)) -> dict:
        content_type = image.content_type or ""
        if content_type not in {"image/jpeg", "image/png", "image/webp"}:
            raise HTTPException(status_code=415, detail="JPEG, PNG, or WebP required")
        payload = await image.read(12 * 1024 * 1024 + 1)
        if len(payload) > 12 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="image exceeds 12 MB")
        expected_format = {
            "image/jpeg": "JPEG",
            "image/png": "PNG",
            "image/webp": "WEBP",
        }[content_type]
        try:
            with Image.open(BytesIO(payload)) as probe:
                if probe.format != expected_format:
                    raise HTTPException(
                        status_code=422,
                        detail="image content does not match its media type",
                    )
                if probe.width * probe.height > 20_000_000:
                    raise HTTPException(
                        status_code=413, detail="image exceeds 20 megapixels"
                    )
                probe.verify()
        except HTTPException:
            raise
        except (UnidentifiedImageError, OSError, SyntaxError) as exc:
            raise HTTPException(status_code=422, detail="invalid image") from exc
        suffix = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}[
            content_type
        ]
        configuration.capture_directory.mkdir(parents=True, exist_ok=True)
        path = configuration.capture_directory / f"upload-{uuid4()}{suffix}"
        path.write_bytes(payload)
        result = await controller.process_uploaded_image(path)
        if result.get("status") == "error":
            raise HTTPException(status_code=502, detail=result.get("reason"))
        return result

    @api.post("/api/simulate/door-cycle")
    async def simulate_door_cycle(anomaly: bool = False) -> dict:
        if configuration.vision_backend != "mock":
            raise HTTPException(
                status_code=409,
                detail="simulated door cycles are enabled only with VISION_BACKEND=mock",
            )
        return await controller.simulate_door_cycle(anomaly=anomaly)

    @api.post("/api/simulate/door/open")
    async def simulate_door_open() -> dict:
        if (
            configuration.vision_backend != "mock"
            and not configuration.manual_test_sessions_enabled
        ):
            raise HTTPException(
                status_code=409, detail="manual test sessions are disabled"
            )
        await controller.process_firmware_event(
            FirmwareEvent(device_id="manual-test", event="door_opened")
        )
        state = controller.camera_activity.state()
        if (
            configuration.vision_backend == "mock"
            and state["active"]
            and not state["preview_available"]
            and state["session_id"]
        ):
            try:
                image_path = await controller.camera.capture()
                payload = await asyncio.to_thread(image_path.read_bytes)
                await controller.camera_activity.accept_demo_preview(
                    state["session_id"], payload
                )
            except Exception:
                logging.getLogger(__name__).exception(
                    "Could not generate the simulated live preview"
                )
        return controller.camera_activity.state()

    @api.post("/api/simulate/door/close")
    async def simulate_door_close() -> dict:
        if (
            configuration.vision_backend != "mock"
            and not configuration.manual_test_sessions_enabled
        ):
            raise HTTPException(
                status_code=409, detail="manual test sessions are disabled"
            )
        await controller.process_firmware_event(
            FirmwareEvent(device_id="manual-test", event="door_closed")
        )
        return controller.camera_activity.state()

    web_directory = configuration.web_directory
    if web_directory.exists():
        api.mount(
            "/", StaticFiles(directory=web_directory, html=True), name="dashboard"
        )
    else:

        @api.get("/")
        async def root_redirect():
            return RedirectResponse("/docs")

    return api


app = create_app()


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    settings = get_settings()
    uvicorn.run(
        "mr_fridge.api:app",
        host=settings.host,
        port=settings.port,
        reload=False,
        ssl_certfile=str(settings.ssl_certfile) if settings.ssl_certfile else None,
        ssl_keyfile=str(settings.ssl_keyfile) if settings.ssl_keyfile else None,
    )


if __name__ == "__main__":
    main()
