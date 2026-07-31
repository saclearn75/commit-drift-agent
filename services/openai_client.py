"""OpenAI drift / risk evaluation over HydraDB context."""

from __future__ import annotations

import json
import os
import re
from typing import Any

from openai import OpenAI


def _client() -> OpenAI:
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise RuntimeError("OPENAI_API_KEY is not set")
    return OpenAI(api_key=api_key)


def evaluate_drift(connectors: list[str], hydra_context: dict[str, Any]) -> dict[str, Any]:
    """Ask OpenAI to evaluate commitment drift from retrieved HydraDB context."""
    model = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
    display = hydra_context.get("display") or ""
    hits = hydra_context.get("hits") or []

    system = (
        "You are a commitment-drift auditor. Compare promises across the provided "
        "connector context only. Detect whether customer commitments match ticket "
        "status and whether code has actually shipped when GitHub evidence is present. "
        "Do not invent missing connectors. If GitHub is absent, judge only Gmail vs "
        "Linear: matching promise + COMPLETED ticket => NO_DRIFT / CLEAR / LOW. "
        "If GitHub shows draft/unmerged while Linear is COMPLETED and Gmail has a "
        "hard customer promise => DRIFT_DETECTED / FLAGGED_HIGH_RISK / HIGH. "
        "Respond with JSON only."
    )
    user = {
        "active_connectors": connectors,
        "hydra_display": display,
        "hydra_hits": [
            {
                "connector": h.get("connector"),
                "title": h.get("title"),
                "text": h.get("text"),
            }
            for h in hits
        ],
        "instructions": (
            "Return an object with keys: drift_status "
            "(DRIFT_DETECTED|NO_DRIFT|INSUFFICIENT_CONTEXT), risk_level "
            "(HIGH|MEDIUM|LOW), intent_state (FLAGGED_HIGH_RISK|CLEAR|NEEDS_REVIEW), "
            "summary (one or two sentences grounded only in provided hits)."
        ),
    }

    client = _client()
    response = client.chat.completions.create(
        model=model,
        temperature=0,
        response_format={"type": "json_object"},
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": json.dumps(user)},
        ],
    )
    raw_text = response.choices[0].message.content or "{}"
    parsed = _parse_json(raw_text)

    drift_status = str(parsed.get("drift_status") or "INSUFFICIENT_CONTEXT").upper()
    risk_level = str(parsed.get("risk_level") or "MEDIUM").upper()
    intent_state = str(parsed.get("intent_state") or "NEEDS_REVIEW").upper()
    summary = str(parsed.get("summary") or raw_text).strip()

    return {
        "drift_status": drift_status,
        "risk_level": risk_level,
        "intent_state": intent_state,
        "summary": summary,
        "model": model,
        "raw": parsed,
    }


def _parse_json(text: str) -> dict[str, Any]:
    try:
        data = json.loads(text)
        return data if isinstance(data, dict) else {"summary": text}
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, re.DOTALL)
        if not match:
            return {"summary": text}
        try:
            data = json.loads(match.group(0))
            return data if isinstance(data, dict) else {"summary": text}
        except json.JSONDecodeError:
            return {"summary": text}
