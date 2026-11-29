"""C5 Explanation Assistant (CP-4).

The model only ever sees the approved fields (I6). It has no tools, no write access and no
free text from users. Template text is always available, so the system works with no AI at all.
"""
from __future__ import annotations

import json
import os

from .engine import TIER_LABEL, AT_RISK

PROMPT_VERSION = "expl-v1"
APPROVED_FIELDS = ("ingredient_name", "unit", "count", "delivery_date", "days_to_delivery",
                   "expected_total", "high_total", "runway_expected", "runway_high",
                   "shortfall_expected", "shortfall_high", "tier", "confidence")

SYSTEM_PROMPT = (
    "You write short plain-language explanations of an inventory estimate for a restaurant manager. "
    "Use only the JSON fields you are given. Mention the ingredient name, the tier label "
    "(Shortage Likely, At Risk or OK) and the delivery date exactly as given, and the key numbers. "
    "Do not recommend, suggest or mention buying or ordering. Do not add facts. "
    "Plain text only, at most three sentences."
)


class AIUnavailable(Exception):
    pass


def approved_fields(result: dict, ingredient_name: str, unit: str, delivery_date: str) -> dict:
    """I6: the only data that may leave the system toward the AI service."""
    return {
        "ingredient_name": ingredient_name, "unit": unit, "count": result["on_hand"],
        "delivery_date": delivery_date, "days_to_delivery": result["days_to_delivery"],
        "expected_total": round(result["expected_total"], 2), "high_total": round(result["high_total"], 2),
        "runway_expected": round(result["runway_expected"], 2), "runway_high": round(result["runway_high"], 2),
        "shortfall_expected": round(result["shortfall_expected"], 2),
        "shortfall_high": round(result["shortfall_high"], 2),
        "tier": TIER_LABEL[result["tier"]], "confidence": result["confidence"],
    }


def _n(x: float) -> str:
    return f"{x:.2f}".rstrip("0").rstrip(".")


def template_text(f: dict) -> str:
    """Deterministic fallback explanation built only from approved fields."""
    name, u = f["ingredient_name"], f["unit"]
    head = f"{name}: {_n(f['count'])} {u} counted."
    tail = " This is an estimate from recent usage, so please compare it with what you see in the kitchen."
    if f["tier"] == TIER_LABEL[AT_RISK]:
        return (f"{head} At the recent pace, stock is expected to last until the next delivery on "
                f"{f['delivery_date']} (about {_n(f['expected_total'])} {u} of use over {f['days_to_delivery']} service days). "
                f"In a busier case, usage could reach {_n(f['high_total'])} {u} and stock would last about "
                f"{_n(f['runway_high'])} days, a possible shortfall of {_n(f['shortfall_high'])} {u}. "
                f"Flagged {f['tier']} (confidence: {f['confidence']}).{tail}")
    return (f"{head} At the recent pace, about {_n(f['expected_total'])} {u} would be used over the "
            f"{f['days_to_delivery']} service days before the next delivery on {f['delivery_date']}. "
            f"That is about {_n(f['runway_expected'])} days of stock, so this is flagged {f['tier']} "
            f"(confidence: {f['confidence']}). In a busier case usage could reach {_n(f['high_total'])} {u}, "
            f"a shortfall of up to {_n(f['shortfall_high'])} {u}.{tail}")


def build_prompt(fields: dict) -> str:
    assert set(fields) == set(APPROVED_FIELDS), "only approved fields may reach the AI service"
    return json.dumps(fields, sort_keys=True)


class Provider:
    """Interface for an AI service: complete(system, user, timeout) -> text."""
    name = "provider"

    def complete(self, system: str, user: str, timeout: float) -> str:
        raise NotImplementedError


class AnthropicProvider(Provider):
    """Calls the Anthropic Messages API. Enabled only when ANTHROPIC_API_KEY and RUNWAY_LLM_MODEL are set."""
    name = "anthropic"

    def __init__(self, api_key: str | None = None, model: str | None = None):
        self.api_key = api_key or os.environ.get("ANTHROPIC_API_KEY")
        self.model = model or os.environ.get("RUNWAY_LLM_MODEL")
        if not self.api_key or not self.model:
            raise AIUnavailable("ANTHROPIC_API_KEY and RUNWAY_LLM_MODEL must both be set")

    def complete(self, system: str, user: str, timeout: float) -> str:
        import requests  # imported lazily so the core has no hard dependency on it
        try:
            r = requests.post(
                "https://api.anthropic.com/v1/messages",
                headers={"x-api-key": self.api_key, "anthropic-version": "2023-06-01",
                         "content-type": "application/json"},
                json={"model": self.model, "max_tokens": 300, "temperature": 0.2,
                      "system": system, "messages": [{"role": "user", "content": user}]},
                timeout=timeout)
            r.raise_for_status()
            parts = r.json().get("content", [])
            return "".join(p.get("text", "") for p in parts if p.get("type") == "text").strip()
        except Exception as exc:  # network error, timeout, HTTP error, bad JSON
            raise AIUnavailable(str(exc)) from exc


def provider_from_env() -> Provider | None:
    """None means AI explanations are disabled and template text is used."""
    if os.environ.get("ANTHROPIC_API_KEY") and os.environ.get("RUNWAY_LLM_MODEL"):
        return AnthropicProvider()
    return None
