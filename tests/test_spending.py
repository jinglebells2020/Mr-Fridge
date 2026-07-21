from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from mr_fridge.api import create_app
from mr_fridge.config import Settings
from mr_fridge.spending import OpenRouterSpendingClassifier, SpendingAnalyzer


STATEMENT = b"""Date,Description,Amount
2026-06-01,SAFEWAY STORE 1234,-45.20
2026-06-03,Neighborhood Coffee,-6.50
2026-07-02,TRADER JOE'S 88,-32.30
2026-07-04,Payroll,2500.00
"""


def settings_for(tmp_path: Path) -> Settings:
    return Settings(
        database_path=tmp_path / "spending.db",
        capture_directory=tmp_path / "captures",
        recording_directory=tmp_path / "recordings",
        web_directory=tmp_path / "web",
        camera_backend="mock",
        video_backend="phone",
        vision_backend="mock",
        llm_backend="mock",
        serial_port=None,
    )


@pytest.mark.asyncio
async def test_statement_analysis_keeps_only_aggregates_and_known_grocers(
    tmp_path: Path,
) -> None:
    analysis = await SpendingAnalyzer(settings_for(tmp_path)).analyze(
        STATEMENT,
        consent_external_llm=False,
    )

    assert analysis["raw_statement_retained"] is False
    assert analysis["external_llm_used"] is False
    assert analysis["transactions_analyzed"] == 3
    assert analysis["grocery_transactions"] == 2
    assert analysis["grocery_spend"] == 77.5
    assert analysis["average_monthly_grocery_spend"] == 38.75
    assert analysis["merchant_totals"] == [
        {"merchant": "Safeway", "amount": 45.2},
        {"merchant": "Trader Joe's", "amount": 32.3},
    ]
    assert "SAFEWAY STORE" not in json.dumps(analysis)


@pytest.mark.asyncio
async def test_openrouter_statement_classifier_validates_complete_ids() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "classifications": [
                                        {
                                            "id": 7,
                                            "is_grocery": True,
                                            "merchant": "Local Market",
                                            "confidence": 0.8,
                                        }
                                    ]
                                }
                            )
                        }
                    }
                ]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        classifier = OpenRouterSpendingClassifier(
            "test-key", "openai/gpt-5.6-luna", client=client
        )
        result = await classifier.classify(
            [{"id": 7, "description": "Local Market [number]"}]
        )

    assert result[7].is_grocery is True


@pytest.mark.asyncio
async def test_statement_api_requires_consent_and_does_not_store_raw_file(
    tmp_path: Path,
) -> None:
    app = create_app(settings_for(tmp_path))
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            denied = await client.post(
                "/api/spending/analyze",
                files={"statement": ("statement.csv", STATEMENT, "text/csv")},
            )
            accepted = await client.post(
                "/api/spending/analyze",
                params={"consent_store_aggregates": "true"},
                files={"statement": ("statement.csv", STATEMENT, "text/csv")},
            )
            latest = await client.get("/api/spending/latest")

    assert denied.status_code == 400
    assert accepted.status_code == 200
    assert latest.json()["id"] == accepted.json()["id"]
    assert not list(tmp_path.rglob("statement.csv"))
