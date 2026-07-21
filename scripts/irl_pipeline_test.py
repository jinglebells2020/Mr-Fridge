#!/usr/bin/env python3
"""Preflight and summarize a supervised real-fridge pipeline trial."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass


DEFAULT_URL = "https://mr-fridge-production.up.railway.app"
TEST_ITEMS = ("milk carton", "apple", "yogurt")


def _railway_token() -> str | None:
    if not shutil.which("railway"):
        return None
    try:
        values = json.loads(
            subprocess.check_output(
                ["railway", "variables", "--json"],
                text=True,
                stderr=subprocess.DEVNULL,
            )
        )
    except (subprocess.CalledProcessError, json.JSONDecodeError):
        return None
    return values.get("MR_FRIDGE_ACCESS_TOKEN")


class HubClient:
    def __init__(self, base_url: str, token: str):
        self.base_url = base_url.rstrip("/")
        self.headers = {"X-Mr-Fridge-Token": token, "Accept": "application/json"}

    def get(self, path: str):
        request = urllib.request.Request(self.base_url + path, headers=self.headers)
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                return json.load(response)
        except urllib.error.HTTPError as exc:
            raise RuntimeError(f"{path} returned HTTP {exc.code}") from exc


@dataclass(frozen=True)
class Check:
    passed: bool
    label: str
    detail: str
    blocking: bool = True


def evaluate_preflight(status: dict, camera: dict, profile: dict) -> list[Check]:
    recognition = camera.get("recognition") or {}
    vision = ((status.get("recognition") or {}).get("configuration") or {})
    producer = "phone" if camera.get("phone_connected") else "esp32" if camera.get("esp32_connected") else None
    return [
        Check(status.get("status") == "ok", "Hub", "API is online"),
        Check(
            status.get("vision_backend") != "mock" and vision.get("ready") is not False,
            "Vision",
            (
                f"backend={status.get('vision_backend', 'unknown')}, "
                f"model={vision.get('model', 'unknown')}, ready={vision.get('ready', 'unknown')}; "
                "a configured real-image backend is required"
            ),
        ),
        Check(
            bool(status.get("manual_test_sessions_enabled")),
            "Manual session",
            "authenticated IRL test controls are enabled",
        ),
        Check(
            status.get("merchant_backend") == "mock",
            "Checkout safety",
            f"merchant={status.get('merchant_backend', 'unknown')}; the trial must not spend money",
        ),
        Check(
            producer is not None,
            "Camera producer",
            f"connected source={producer or 'none'}; arm the phone or connect the ESP32",
        ),
        Check(
            profile.get("require_confirmation") is not False,
            "Ordering approval",
            "orders require review during this test",
            blocking=False,
        ),
        Check(
            int(recognition.get("target_frames") or 0) >= 3,
            "Frame consensus",
            f"target={recognition.get('target_frames', 0)} frames",
        ),
    ]


def print_checks(checks: list[Check]) -> int:
    for check in checks:
        marker = "PASS" if check.passed else "BLOCK" if check.blocking else "WARN"
        print(f"[{marker}] {check.label}: {check.detail}")
    blockers = [check for check in checks if check.blocking and not check.passed]
    print()
    print("IRL PRE-FLIGHT: " + ("READY" if not blockers else "BLOCKED"))
    return 0 if not blockers else 2


def print_guide() -> None:
    print("MR. FRIDGE — IRL PIPELINE TEST")
    print("Test items: one milk carton, one red apple, one yogurt cup.")
    print()
    print("1. Empty the test shelf, arm the phone camera, and open Test fridge.")
    print("2. Wait for 3/3 samples; recognize twice to establish an empty baseline.")
    print("3. Place all three items separately in view; keep hands out and wait 4 seconds.")
    print("4. Recognize. Expect milk carton=1, apple=1, yogurt=1.")
    print("5. Remove the apple, wait 4 seconds, and recognize twice.")
    print("6. Expect apple=0/missing after the confirmation scan; milk and yogurt stay at 1.")
    print("7. Close Test fridge and run this script with the report command.")
    print("8. Verify any grocery proposal is mock/approval-only; never approve a real checkout.")


def print_report(client: HubClient) -> None:
    status = client.get("/api/status")
    camera = client.get("/api/camera/state")
    inventory = client.get("/api/inventory")
    orders = client.get("/api/orders")
    events = client.get("/api/events?limit=100")
    captures = [event for event in events if event.get("kind") == "capture_processed"]
    latest = captures[0].get("payload", {}) if captures else {}
    quantities = {item.get("label"): item.get("quantity") for item in inventory}
    print("MR. FRIDGE — IRL RESULT")
    print(f"Vision backend: {status.get('vision_backend')}")
    print(f"Latest source(s): {', '.join(latest.get('camera_sources') or []) or 'none'}")
    print(f"Recognition mode: {latest.get('recognition_mode', 'none')}")
    print(f"Frames analyzed: {latest.get('frames_analyzed', 0)}")
    print("Test inventory: " + ", ".join(f"{label}={quantities.get(label, 0)}" for label in TEST_ITEMS))
    print(f"Recorded changes: {json.dumps(latest.get('changes') or [], separators=(',', ':'))}")
    print(f"Order records: {len(orders)} (merchant={status.get('merchant_backend')})")
    print(f"Camera session: {'active' if camera.get('active') else 'closed'}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("guide", "preflight", "report"))
    parser.add_argument("--url", default=DEFAULT_URL)
    args = parser.parse_args()
    if args.command == "guide":
        print_guide()
        return 0
    token = os.getenv("MR_FRIDGE_ACCESS_TOKEN") or _railway_token()
    if not token:
        print("No access token found. Set MR_FRIDGE_ACCESS_TOKEN or link the Railway CLI.", file=sys.stderr)
        return 2
    client = HubClient(args.url, token)
    if args.command == "report":
        print_report(client)
        return 0
    checks = evaluate_preflight(
        client.get("/api/status"),
        client.get("/api/camera/state"),
        client.get("/api/profile"),
    )
    return print_checks(checks)


if __name__ == "__main__":
    raise SystemExit(main())
