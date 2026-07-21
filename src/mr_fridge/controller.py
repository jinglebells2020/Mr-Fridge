from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta
from pathlib import Path
from uuid import uuid4

from .air_quality import AirQualityMonitor
from .camera import Camera, build_camera
from .camera_activity import CameraActivityManager
from .config import Settings
from .database import Database
from .models import (
    AirAssessment,
    Alert,
    AlertSeverity,
    FirmwareEvent,
    OrderStatus,
    Telemetry,
    utc_now,
)
from .ordering import MockMerchant, OrderingService
from .planner import Planner, build_planner, restrict_plan_to_confirmed_history
from .recognition import FrameDetections, detection_counts, fuse_frame_detections
from .serial_protocol import ProtocolError, parse_firmware_line
from .storage import StorageRetention
from .vision import VisionClient, build_vision_client, vision_runtime_status

logger = logging.getLogger(__name__)


class FridgeController:
    def __init__(
        self,
        settings: Settings,
        db: Database | None = None,
        camera: Camera | None = None,
        vision: VisionClient | None = None,
        planner: Planner | None = None,
        camera_activity: CameraActivityManager | None = None,
    ):
        self.settings = settings
        self.db = db or Database(settings.database_path)
        self.camera = camera or build_camera(settings)
        self.vision = vision or build_vision_client(settings)
        self.planner = planner or build_planner(settings)
        self.camera_activity = camera_activity or CameraActivityManager(settings)
        self.storage = getattr(
            self.camera_activity, "storage", StorageRetention.from_settings(settings)
        )
        self.air_monitor = AirQualityMonitor(
            threshold=settings.air_alert_threshold,
            persistence=settings.air_alert_persistence,
        )
        self.ordering = OrderingService(
            self.db,
            MockMerchant(),
            min_confidence=settings.order_min_confidence,
        )
        self.latest_air = AirAssessment(
            score=0,
            state="unknown",
            per_sensor=[0.0] * 6,
            explanation="Waiting for sensor telemetry.",
        )
        self._last_door_open: bool | None = None
        self._last_door_update_at: datetime | None = None
        self._last_door_source: str | None = None
        self._capture_lock = asyncio.Lock()
        self._pending_capture_reason: str | None = None
        self._serial_task: asyncio.Task | None = None
        self._serial_connected = False
        self._action_tasks: set[asyncio.Task] = set()
        self._stopping = False
        self._recognition_run: dict = {
            "status": "idle",
            "started_at": None,
            "completed_at": None,
            "trigger": None,
            "result": None,
            "error": None,
        }

    def recognition_state(self) -> dict:
        return {
            "configuration": vision_runtime_status(self.settings),
            "run": dict(self._recognition_run),
        }

    def _start_recognition_run(self, trigger: str) -> None:
        self._recognition_run = {
            "status": "running",
            "started_at": utc_now().isoformat(),
            "completed_at": None,
            "trigger": trigger,
            "result": None,
            "error": None,
        }

    def _finish_recognition_run(
        self,
        status: str,
        *,
        result: dict | None = None,
        error: str | None = None,
    ) -> None:
        self._recognition_run = {
            **self._recognition_run,
            "status": status,
            "completed_at": utc_now().isoformat(),
            "result": result,
            "error": error,
        }

    async def start(self) -> None:
        self.db.initialize()
        await asyncio.to_thread(self.storage.enforce)
        latest = self.db.latest_telemetry()
        if latest:
            self._last_door_open = latest.door_open
            self._last_door_update_at = latest.recorded_at
            self._last_door_source = "telemetry"
            self.latest_air = self.air_monitor.evaluate(latest)
        if self.settings.serial_port:
            self._serial_task = asyncio.create_task(
                self._serial_loop(), name="arduino-serial"
            )

    async def stop(self) -> None:
        self._stopping = True
        await self.camera_activity.shutdown()
        tasks = [task for task in [self._serial_task, *self._action_tasks] if task]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    def _schedule(self, coroutine, name: str) -> None:
        task = asyncio.create_task(coroutine, name=name)
        self._action_tasks.add(task)
        task.add_done_callback(self._action_tasks.discard)

    async def _serial_loop(self) -> None:
        import serial

        while not self._stopping:
            try:
                with serial.Serial(
                    self.settings.serial_port,
                    self.settings.serial_baud,
                    timeout=1,
                ) as port:
                    self._serial_connected = True
                    self.db.add_event(
                        "serial_connected", {"port": self.settings.serial_port}
                    )
                    while not self._stopping:
                        line = await asyncio.to_thread(port.readline)
                        if not line:
                            continue
                        try:
                            frame = parse_firmware_line(line)
                        except ProtocolError as exc:
                            self.db.add_event(
                                "serial_frame_rejected", {"error": str(exc)}
                            )
                            continue
                        if isinstance(frame, Telemetry):
                            await self.process_telemetry(frame)
                        else:
                            await self.process_firmware_event(frame)
                self._serial_connected = False
            except asyncio.CancelledError:
                self._serial_connected = False
                raise
            except Exception as exc:
                self._serial_connected = False
                logger.warning("Legacy sensor-node serial connection failed: %s", exc)
                if not self.db.has_recent_alert("hardware", timedelta(minutes=10)):
                    self.db.add_alert(
                        Alert(
                            kind="hardware",
                            severity=AlertSeverity.WARNING,
                            title="Legacy sensor-node connection unavailable",
                            message=f"Could not read {self.settings.serial_port}: {exc}",
                        )
                    )
                await asyncio.sleep(5)

    async def process_telemetry(
        self,
        telemetry: Telemetry,
        *,
        trigger_capture: bool = True,
    ) -> AirAssessment:
        self.db.add_telemetry(telemetry)
        self.latest_air = self.air_monitor.evaluate(telemetry)

        if self.latest_air.persistent and not self.db.has_recent_alert(
            "air_quality", timedelta(hours=2)
        ):
            self.db.add_alert(
                Alert(
                    kind="air_quality",
                    severity=AlertSeverity.WARNING,
                    title="Persistent air anomaly",
                    message=(
                        "Several MQ channels moved away from the clean-fridge baseline. "
                        "Inspect items and temperature; the sensors cannot determine food safety."
                    ),
                    evidence=self.latest_air.model_dump(mode="json"),
                )
            )

        previous = self._last_door_open
        self._last_door_open = telemetry.door_open
        if previous is None:
            self._last_door_update_at = telemetry.recorded_at
            self._last_door_source = "telemetry"
        if previous is not None and previous != telemetry.door_open:
            event_name = "door_opened" if telemetry.door_open else "door_closed"
            event = FirmwareEvent(
                device_id=telemetry.device_id,
                seq=telemetry.seq,
                uptime_ms=telemetry.uptime_ms,
                recorded_at=telemetry.recorded_at,
                event=event_name,
            )
            await self.process_firmware_event(event, trigger_capture=trigger_capture)
        return self.latest_air

    async def process_firmware_event(
        self,
        event: FirmwareEvent,
        *,
        trigger_capture: bool = True,
    ) -> None:
        if event.event in {"boot", "heartbeat"} and event.door_open is not None:
            self._last_door_open = event.door_open
            self._last_door_update_at = event.recorded_at
            self._last_door_source = "firmware_heartbeat"
        if event.event == "door_opened":
            self._last_door_open = True
        elif event.event == "door_closed":
            self._last_door_open = False
        if event.event in {"door_opened", "door_closed"}:
            self._last_door_update_at = event.recorded_at
            self._last_door_source = "firmware_event"
        if event.event == "door_opened":
            was_active = self.camera_activity.active
            state = await self.camera_activity.start(event.event)
            if not was_active and state["active"]:
                self.db.add_event(
                    "recording_started",
                    {
                        "trigger": event.event,
                        "session_id": state["session_id"],
                        "source": state["source"],
                    },
                )
        elif event.event == "door_closed" and self.camera_activity.active:
            state = await self.camera_activity.stop("door_closed")
            self.db.add_event(
                "recording_stopped",
                {
                    "trigger": event.event,
                    "session_id": state["session_id"],
                    "reason": state["stop_reason"],
                },
            )
        self.db.add_event(event.event, event.model_dump(mode="json"))
        if trigger_capture and event.event == self.settings.capture_on:
            self._schedule(self.capture_inventory(event.event), name="event-capture")

    async def capture_inventory(self, reason: str = "manual") -> dict:
        if self._capture_lock.locked():
            if reason == self.settings.capture_on:
                self._pending_capture_reason = reason
                self.db.add_event("capture_queued", {"reason": reason})
                return {"status": "queued", "reason": "capture already in progress"}
            return {"status": "skipped", "reason": "capture already in progress"}
        async with self._capture_lock:
            result = await self._capture_inventory_once(reason)
            # Coalesce any physical capture events that arrived during camera,
            # vision, or planner work. Keep draining while holding the lock so a
            # later door-close observation is never silently dropped.
            while self._pending_capture_reason is not None:
                queued_reason = self._pending_capture_reason
                self._pending_capture_reason = None
                queued_result = await self._capture_inventory_once(queued_reason)
                result["queued_capture"] = queued_result
            return result

    async def _capture_inventory_once(self, reason: str) -> dict:
        self._start_recognition_run(reason)
        if self.settings.capture_delay_seconds:
            await asyncio.sleep(self.settings.capture_delay_seconds)
        if reason == "door_closed" and self._last_door_open is True:
            self.db.add_event("capture_cancelled", {"reason": "door reopened"})
            result = {"status": "cancelled", "reason": "door reopened"}
            self._finish_recognition_run("cancelled", result=result)
            return result
        try:
            recognition_frames = await self.camera_activity.recognition_frames()
            if hasattr(self.camera_activity, "retain_scan_frames"):
                recognition_frames = await self.camera_activity.retain_scan_frames(
                    recognition_frames
                )
            frame_results: list[FrameDetections] = []
            frame_errors: list[dict[str, str]] = []

            async def detect_frame(frame):
                try:
                    return (
                        FrameDetections(
                            frame=frame,
                            detections=await self.vision.detect(
                                frame.path, self.settings.labels
                            ),
                        ),
                        None,
                    )
                except Exception as exc:
                    logger.warning(
                        "Recognition failed for %s frame %s: %s",
                        frame.source,
                        frame.path,
                        exc,
                    )
                    return None, {"source": frame.source, "error": str(exc)}

            # Independent frame inference is I/O-bound. Running the selected
            # views concurrently keeps a three-frame consensus near the
            # latency of one provider request instead of three serial calls.
            outcomes = await asyncio.gather(
                *(detect_frame(frame) for frame in recognition_frames)
            )
            for frame_result, frame_error in outcomes:
                if frame_result is not None:
                    frame_results.append(frame_result)
                if frame_error is not None:
                    frame_errors.append(frame_error)

            if frame_results:
                detections = fuse_frame_detections(
                    frame_results,
                    consensus_ratio=self.settings.recognition_consensus_ratio,
                )
                image_path = frame_results[-1].frame.path
                sources = sorted({result.frame.source for result in frame_results})
                recognition_mode = (
                    "multi_frame_consensus"
                    if len(frame_results) > 1
                    else "single_session_frame"
                )
                per_frame_counts = [
                    {
                        "source": result.frame.source,
                        "counts": detection_counts(result.detections),
                    }
                    for result in frame_results
                ]
            else:
                if recognition_frames and frame_errors:
                    raise RuntimeError(
                        "recognition failed for every selected camera frame"
                    )
                image_path = await self.camera_activity.scan_image()
                if image_path is None and reason == "live_session":
                    result = {
                        "status": "no_frame",
                        "reason": "no recent phone or ESP32 frame is available",
                    }
                    self._finish_recognition_run("waiting_for_frame", result=result)
                    return result
                if image_path is None:
                    image_path = await self.camera.capture()
                detections = await self.vision.detect(image_path, self.settings.labels)
                sources = ["fallback_camera"]
                recognition_mode = "single_fallback_frame"
                per_frame_counts = [
                    {
                        "source": "fallback_camera",
                        "counts": detection_counts(detections),
                    }
                ]
            changes = self.db.apply_inventory_observation(
                detections,
                missing_confirmations=self.settings.inventory_missing_confirmations,
                planning_confidence_threshold=self.settings.order_min_confidence,
                positive_observation_confirmed=len(frame_results) > 1,
            )
            capture_id = str(uuid4())
            self.db.add_capture(capture_id, str(image_path), detections)
            self.db.add_event(
                "capture_processed",
                {
                    "capture_id": capture_id,
                    "reason": reason,
                    "detections": len(detections),
                    "changes": changes,
                    "recognition_mode": recognition_mode,
                    "frames_analyzed": len(frame_results) or 1,
                    "camera_sources": sources,
                    "per_frame_counts": per_frame_counts,
                    "frame_errors": frame_errors,
                },
            )
        except Exception as exc:
            logger.exception("Inventory capture failed")
            self.db.add_alert(
                Alert(
                    kind="system",
                    severity=AlertSeverity.WARNING,
                    title="Inventory scan failed",
                    message=str(exc),
                )
            )
            result = {"status": "error", "reason": str(exc)}
            self._finish_recognition_run("failed", result=result, error=str(exc))
            return result

        order = None
        planning_error = None
        try:
            # Plan after every successful observation, not only a changed count.
            # This makes a transient planner/API failure retryable on the next
            # scan even though inventory was already committed.
            order = await self._plan_after_inventory_observation()
        except Exception as exc:
            planning_error = str(exc)
            logger.exception("Restock planning failed")
            self.db.add_event(
                "planning_failed", {"capture_id": capture_id, "error": planning_error}
            )
            self.db.add_alert(
                Alert(
                    kind="system",
                    severity=AlertSeverity.WARNING,
                    title="Restock planning failed",
                    message=(
                        "The inventory scan was saved, but restock planning failed. "
                        "It will be retried after the next scan."
                    ),
                    evidence={"capture_id": capture_id, "error": planning_error},
                )
            )
        result = {
            "status": "processed",
            "capture_id": capture_id,
            "image_path": str(image_path),
            "detection_count": len(detections),
            "detections": [item.model_dump(mode="json") for item in detections],
            "vision_backend": self.settings.vision_backend,
            "recognition_mode": recognition_mode,
            "frames_analyzed": len(frame_results) or 1,
            "camera_sources": sources,
            "per_frame_counts": per_frame_counts,
            "frame_errors": frame_errors,
            "changes": changes,
            "order": order.model_dump(mode="json") if order else None,
            "planning_error": planning_error,
        }
        self._finish_recognition_run("completed", result=result)
        return result

    async def process_uploaded_image(self, image_path: Path) -> dict:
        async with self._capture_lock:
            self._start_recognition_run("uploaded_image")
            try:
                detections = await self.vision.detect(image_path, self.settings.labels)
                changes = self.db.apply_inventory_observation(
                    detections,
                    missing_confirmations=self.settings.inventory_missing_confirmations,
                    planning_confidence_threshold=self.settings.order_min_confidence,
                )
                capture_id = str(uuid4())
                self.db.add_capture(capture_id, str(image_path), detections)
                per_frame_counts = [
                    {"source": "uploaded_image", "counts": detection_counts(detections)}
                ]
                self.db.add_event(
                    "capture_processed",
                    {
                        "capture_id": capture_id,
                        "reason": "uploaded_image",
                        "detections": len(detections),
                        "changes": changes,
                        "recognition_mode": "single_uploaded_image",
                        "frames_analyzed": 1,
                        "camera_sources": ["uploaded_image"],
                        "per_frame_counts": per_frame_counts,
                        "frame_errors": [],
                    },
                )
            except Exception as exc:
                result = {"status": "error", "reason": str(exc)}
                self._finish_recognition_run("failed", result=result, error=str(exc))
            else:
                order = None
                planning_error = None
                try:
                    order = await self._plan_after_inventory_observation()
                except Exception as exc:
                    planning_error = str(exc)
                    logger.exception("Restock planning failed after uploaded image")
                    self.db.add_event(
                        "planning_failed",
                        {"capture_id": capture_id, "error": planning_error},
                    )
                    self.db.add_alert(
                        Alert(
                            kind="system",
                            severity=AlertSeverity.WARNING,
                            title="Restock planning failed",
                            message=(
                                "The inventory scan was saved, but restock planning failed. "
                                "It will be retried after the next scan."
                            ),
                            evidence={
                                "capture_id": capture_id,
                                "error": planning_error,
                            },
                        )
                    )
                result = {
                    "status": "processed",
                    "capture_id": capture_id,
                    "detection_count": len(detections),
                    "detections": [
                        item.model_dump(mode="json") for item in detections
                    ],
                    "vision_backend": self.settings.vision_backend,
                    "recognition_mode": "single_uploaded_image",
                    "frames_analyzed": 1,
                    "camera_sources": ["uploaded_image"],
                    "per_frame_counts": per_frame_counts,
                    "frame_errors": [],
                    "changes": changes,
                    "order": order.model_dump(mode="json") if order else None,
                    "planning_error": planning_error,
                }
                self._finish_recognition_run("completed", result=result)
        if self._pending_capture_reason is not None:
            queued_reason = self._pending_capture_reason
            self._pending_capture_reason = None
            self._schedule(
                self.capture_inventory(queued_reason), name="queued-event-capture"
            )
        return result

    async def _plan_after_inventory_observation(self):
        revision, planned_revision = self.db.planning_revisions()
        if revision <= planned_revision:
            return None
        inventory = self.db.list_inventory()
        if not inventory:
            self.db.mark_planning_revision_complete(revision)
            return None
        profile = self.db.get_profile()
        plan = await self.planner.propose(inventory, profile, self.db.list_alerts())
        plan = restrict_plan_to_confirmed_history(plan, inventory)
        order = await self.ordering.create_from_plan(plan, profile)
        self.db.mark_planning_revision_complete(revision)
        if order:
            if order.status == OrderStatus.SUBMITTED:
                title = "Mock grocery order submitted"
                message = "The configured policy auto-submitted a mock-provider order."
            elif order.status == OrderStatus.PENDING_APPROVAL:
                title = "Restock cart ready"
                message = "Review the proposed grocery cart before checkout."
            else:
                title = "Restock cart blocked"
                message = "The policy engine blocked a proposal; review its flags."
            self.db.add_alert(
                Alert(
                    kind="order",
                    severity=(
                        AlertSeverity.WARNING
                        if order.status == OrderStatus.BLOCKED
                        else AlertSeverity.INFO
                    ),
                    title=title,
                    message=message,
                    evidence={"order_id": order.id, "policy_flags": order.policy_flags},
                )
            )
        return order

    async def simulate_door_cycle(self, anomaly: bool = False) -> dict:
        latest = self.db.latest_telemetry()
        baseline = (
            latest.mq_baseline if latest else [420.0, 380.0, 455.0, 510.0, 405.0, 470.0]
        )
        sequence = (latest.seq + 1) if latest else 1
        factor = 1.35 if anomaly else 1.02
        readings = [round(value * factor, 2) for value in baseline]
        common = {
            "device_id": "simulator",
            "uptime_ms": sequence * 5000,
            "mq_raw": [round(value) for value in readings],
            "mq_filtered": readings,
            "mq_baseline": baseline,
            "warmed_up": True,
        }
        if self._last_door_open is None:
            await self.process_telemetry(
                Telemetry(seq=sequence, door_open=False, **common),
                trigger_capture=False,
            )
            sequence += 1
        await self.process_telemetry(
            Telemetry(seq=sequence, door_open=True, **common),
            trigger_capture=False,
        )
        await self.process_telemetry(
            Telemetry(seq=sequence + 1, door_open=False, **common),
            trigger_capture=False,
        )
        capture = await self.capture_inventory("door_closed")
        return {
            "telemetry": self.db.latest_telemetry().model_dump(mode="json"),
            "capture": capture,
        }

    def status(self) -> dict:
        telemetry = self.db.latest_telemetry()
        inventory = self.db.list_inventory()
        alerts = self.db.list_alerts()
        orders = self.db.list_orders()
        return {
            "status": "ok",
            "timestamp": utc_now().isoformat(),
            "door": (
                "unknown"
                if self._last_door_open is None
                else ("open" if self._last_door_open else "closed")
            ),
            "door_changed_at": (
                self._last_door_update_at.isoformat()
                if self._last_door_update_at is not None
                else None
            ),
            "door_source": self._last_door_source,
            "camera_mode": "event-driven",
            "camera": self.camera_activity.state(),
            "capture_on": self.settings.capture_on,
            "serial_connected": self._serial_connected,
            "vision_backend": self.settings.vision_backend,
            "llm_backend": self.settings.llm_backend,
            "merchant_backend": self.settings.merchant_backend,
            "recognition": self.recognition_state(),
            "manual_test_sessions_enabled": self.settings.manual_test_sessions_enabled,
            "air_quality_enabled": self.settings.air_quality_enabled,
            "air_quality_installed": self.settings.air_quality_enabled
            and telemetry is not None,
            "air": self.latest_air.model_dump(mode="json"),
            "inventory_items": sum(item.quantity for item in inventory),
            "unacknowledged_alerts": sum(not alert.acknowledged for alert in alerts),
            "pending_orders": sum(
                order.status == OrderStatus.PENDING_APPROVAL for order in orders
            ),
        }
