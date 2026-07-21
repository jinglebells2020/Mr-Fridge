from __future__ import annotations

import csv
import json
import re
from collections import defaultdict
from datetime import datetime
from io import StringIO
from typing import Any
from uuid import uuid4

import httpx
from pydantic import BaseModel, Field

from .config import Settings
from .models import utc_now


GROCERY_MERCHANTS = {
    "safeway": "Safeway",
    "whole foods": "Whole Foods Market",
    "trader joe": "Trader Joe's",
    "foods co": "Foods Co",
    "instacart": "Instacart",
    "grocery outlet": "Grocery Outlet",
    "sprouts": "Sprouts Farmers Market",
    "rainbow grocery": "Rainbow Grocery",
    "bi rite": "Bi-Rite Market",
    "mollie stone": "Mollie Stone's Markets",
    "lucky supermarket": "Lucky Supermarkets",
    "nob hill foods": "Nob Hill Foods",
    "costco": "Costco",
}


class TransactionClassification(BaseModel):
    id: int = Field(ge=0)
    is_grocery: bool
    merchant: str
    confidence: float = Field(ge=0, le=1)


class TransactionClassificationBatch(BaseModel):
    classifications: list[TransactionClassification]


def _normalized_header(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", value.lower()).strip("_")


def _find_value(row: dict[str, str], names: tuple[str, ...]) -> str:
    for name in names:
        value = row.get(name, "").strip()
        if value:
            return value
    return ""


def _parse_money(value: str) -> float | None:
    text = value.strip().replace("$", "").replace(",", "")
    if not text:
        return None
    if text.startswith("(") and text.endswith(")"):
        text = f"-{text[1:-1]}"
    try:
        return float(text)
    except ValueError:
        return None


def _parse_date(value: str) -> datetime | None:
    text = value.strip()
    for pattern in (None, "%m/%d/%Y", "%m/%d/%y", "%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.fromisoformat(text) if pattern is None else datetime.strptime(text, pattern)
        except ValueError:
            continue
    return None


def _redact_description(value: str) -> str:
    value = re.sub(r"[\w.+-]+@[\w.-]+", "[email]", value)
    value = re.sub(r"\b\d{3,}\b", "[number]", value)
    return " ".join(value.split())[:160]


def _known_grocery_merchant(description: str) -> str | None:
    normalized = re.sub(r"[^a-z0-9]+", " ", description.lower())
    return next(
        (display for token, display in GROCERY_MERCHANTS.items() if token in normalized),
        None,
    )


class OpenRouterSpendingClassifier:
    def __init__(
        self,
        api_key: str,
        model: str,
        *,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.client = client

    async def classify(self, descriptions: list[dict[str, Any]]) -> dict[int, TransactionClassification]:
        if not descriptions:
            return {}
        request = {
            "model": self.model,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "Classify whether each redacted card/bank transaction merchant is "
                        "primarily a grocery purchase. Do not infer from amounts, invent "
                        "transactions, or treat restaurants/convenience stores as groceries."
                    ),
                },
                {"role": "user", "content": json.dumps(descriptions)},
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": "grocery_transaction_classifications",
                    "strict": True,
                    "schema": TransactionClassificationBatch.model_json_schema(),
                },
            },
            "provider": {"require_parameters": True},
        }
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "HTTP-Referer": "https://mr-fridge.local",
            "X-OpenRouter-Title": "Mr. Fridge",
        }
        owns_client = self.client is None
        client = self.client or httpx.AsyncClient(timeout=60)
        try:
            response = await client.post(
                "https://openrouter.ai/api/v1/chat/completions",
                headers=headers,
                json=request,
            )
            response.raise_for_status()
            payload = response.json()
        finally:
            if owns_client:
                await client.aclose()
        try:
            content = payload["choices"][0]["message"]["content"]
            batch = TransactionClassificationBatch.model_validate_json(content)
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise RuntimeError("OpenRouter returned invalid spending classifications") from exc
        expected_ids = {int(item["id"]) for item in descriptions}
        result = {item.id: item for item in batch.classifications}
        if len(batch.classifications) != len(expected_ids) or set(result) != expected_ids:
            raise RuntimeError("OpenRouter omitted or duplicated spending classifications")
        return result


class SpendingAnalyzer:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def _parse_transactions(self, payload: bytes) -> list[dict[str, Any]]:
        try:
            text = payload.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ValueError("statement CSV must be UTF-8") from exc
        reader = csv.DictReader(StringIO(text))
        if not reader.fieldnames:
            raise ValueError("statement CSV has no header row")
        transactions: list[dict[str, Any]] = []
        for index, original in enumerate(reader):
            row = {
                _normalized_header(key): (value or "")
                for key, value in original.items()
                if key is not None
            }
            description = _find_value(
                row,
                ("description", "merchant", "name", "details", "memo", "transaction"),
            )
            date = _parse_date(
                _find_value(row, ("date", "transaction_date", "posted_date", "posting_date"))
            )
            debit_text = _find_value(row, ("debit", "debit_amount", "withdrawal"))
            if debit_text:
                amount = _parse_money(debit_text)
                spend = abs(amount) if amount is not None else None
            else:
                amount = _parse_money(_find_value(row, ("amount", "transaction_amount")))
                transaction_type = _find_value(row, ("type", "transaction_type")).lower()
                spend = (
                    abs(amount)
                    if amount is not None
                    and (amount < 0 or any(term in transaction_type for term in ("debit", "purchase")))
                    else None
                )
            if not description or spend is None or spend <= 0:
                continue
            transactions.append(
                {
                    "id": index,
                    "date": date,
                    "description": description,
                    "spend": round(spend, 2),
                }
            )
        if not transactions:
            raise ValueError("no debit transactions could be read from the statement")
        return transactions

    async def analyze(
        self,
        payload: bytes,
        *,
        consent_external_llm: bool,
    ) -> dict:
        transactions = self._parse_transactions(payload)
        classifications: dict[int, TransactionClassification] = {}
        unknown: list[dict[str, Any]] = []
        for transaction in transactions:
            merchant = _known_grocery_merchant(transaction["description"])
            if merchant:
                classifications[transaction["id"]] = TransactionClassification(
                    id=transaction["id"],
                    is_grocery=True,
                    merchant=merchant,
                    confidence=0.98,
                )
            else:
                unknown.append(
                    {
                        "id": transaction["id"],
                        "description": _redact_description(transaction["description"]),
                    }
                )

        method = "deterministic_merchant_rules"
        warnings: list[str] = []
        if consent_external_llm:
            if not self.settings.openrouter_api_key:
                warnings.append("External LLM consent was given, but OpenRouter is not configured.")
            else:
                try:
                    classifier = OpenRouterSpendingClassifier(
                        self.settings.openrouter_api_key,
                        self.settings.openrouter_model,
                    )
                    classifications.update(await classifier.classify(unknown[:200]))
                    method = "deterministic_plus_openrouter_redacted_descriptions"
                    if len(unknown) > 200:
                        warnings.append("Only the first 200 unknown merchants were sent for classification.")
                except Exception as exc:
                    warnings.append(f"OpenRouter classification failed; local results were kept: {exc}")

        grocery_transactions = [
            transaction
            for transaction in transactions
            if classifications.get(transaction["id"])
            and classifications[transaction["id"]].is_grocery
            and classifications[transaction["id"]].confidence >= 0.7
        ]
        merchant_totals: dict[str, float] = defaultdict(float)
        for transaction in grocery_transactions:
            classification = classifications[transaction["id"]]
            merchant_totals[classification.merchant] += transaction["spend"]
        dated = [transaction["date"] for transaction in transactions if transaction["date"]]
        months = {(date.year, date.month) for date in dated}
        month_count = max(1, len(months))
        grocery_spend = round(sum(item["spend"] for item in grocery_transactions), 2)
        return {
            "id": str(uuid4()),
            "created_at": utc_now().isoformat(),
            "raw_statement_retained": False,
            "external_llm_used": method != "deterministic_merchant_rules",
            "analysis_method": method,
            "transactions_analyzed": len(transactions),
            "grocery_transactions": len(grocery_transactions),
            "total_debits": round(sum(item["spend"] for item in transactions), 2),
            "grocery_spend": grocery_spend,
            "average_monthly_grocery_spend": round(grocery_spend / month_count, 2),
            "period_start": min(dated).date().isoformat() if dated else None,
            "period_end": max(dated).date().isoformat() if dated else None,
            "merchant_totals": [
                {"merchant": merchant, "amount": round(amount, 2)}
                for merchant, amount in sorted(
                    merchant_totals.items(), key=lambda item: item[1], reverse=True
                )
            ],
            "warnings": warnings,
            "disclaimer": (
                "Merchant classification is approximate. Review results before using them "
                "to set a budget; statement import never authorizes a purchase."
            ),
        }
