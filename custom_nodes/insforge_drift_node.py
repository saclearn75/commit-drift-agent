"""InsForge intent logger for the FastAPI / Python runtime pipeline.

This is application code used by `pipeline.py` / `server.py`. It is NOT a
RocketRide engine custom node (those need a `.rocketride/schema/*.json`
provider definition). Keep it here for the local audit API; the RocketRide
design canvas maps this stage to `response_answers` in `pipeline.pipe`.
"""

from __future__ import annotations

import os
from typing import Any
from urllib.parse import urlparse

import requests

DEFAULT_PROJECT_ID = "322a2459-f42a-42e3-b958-3699c9d4ea73"
DEFAULT_RECORDS_URL = (
    "https://9mana46z.us-east.insforge.app/api/database/records/drift_logs"
)


def _records_url() -> str:
    explicit = os.getenv("INSFORGE_API_URL")
    if explicit:
        url = explicit.rstrip("/")
        # Older configs pointed at PostgREST /rest/v1 — rewrite to the live API.
        if "/rest/v1/" in url:
            host = url.split("/rest/v1/")[0]
            table = url.split("/rest/v1/")[-1].strip("/") or "drift_logs"
            return f"{host}/api/database/records/{table}"
        if "/api/database/records/" in url:
            return url
        return url

    base = (os.getenv("INSFORGE_URL") or "").rstrip("/")
    if base:
        return f"{base}/api/database/records/drift_logs"
    return DEFAULT_RECORDS_URL


def _api_key() -> str:
    key = os.getenv("INSFORGE_API_KEY")
    if not key:
        raise RuntimeError("INSFORGE_API_KEY is not set")
    return key


def _project_id() -> str:
    return os.getenv("INSFORGE_PROJECT_ID") or DEFAULT_PROJECT_ID


def _map_row(payload: dict[str, Any], intent_state: str) -> dict[str, Any]:
    drift_status = str(payload.get("drift_status") or "").upper()
    risk = str(payload.get("risk_level") or "").upper()
    drift_detected = drift_status in {"DRIFT_DETECTED", "DRIFT", "TRUE", "YES"}
    if intent_state.upper() == "FLAGGED_HIGH_RISK":
        drift_detected = True

    severity = risk if risk in {"HIGH", "MEDIUM", "LOW"} else (
        "HIGH" if drift_detected else "LOW"
    )

    return {
        "project": payload.get("project_id") or "ACME-SAML",
        "drift_detected": drift_detected,
        "severity": severity,
        "summary": payload.get("summary") or "",
    }


def run_insforge_node(payload: dict[str, Any], intent_state: str) -> dict[str, Any]:
    """Insert an intent/audit log into InsForge drift_logs and return the record."""
    api_key = _api_key()
    url = _records_url()
    project_id = _project_id()
    row = _map_row(payload, intent_state)

    headers = {
        "Authorization": f"Bearer {api_key}",
        "apikey": api_key,
        "Content-Type": "application/json",
        "Prefer": "return=representation",
    }

    resp = requests.post(url, headers=headers, json=[row], timeout=60)
    if resp.status_code >= 400:
        raise RuntimeError(
            f"InsForge insert failed ({resp.status_code}): {resp.text[:500]}"
        )

    body = resp.json() if resp.content else []
    if isinstance(body, list) and body:
        record = body[0]
    elif isinstance(body, dict):
        record = body
    else:
        record = {}

    record_id = str(record.get("id") or "unknown")
    return {
        "insforge_project_id": project_id,
        "record_id": record_id,
        "intent_state": intent_state,
        "status": "LOGGED_SUCCESSFULLY",
        "host": urlparse(url).netloc,
        "raw": record,
    }


def execute_insforge_node(payload: dict[str, Any]) -> dict[str, Any]:
    intent_state = str(payload.get("intent_state") or "NEEDS_REVIEW")
    try:
        response = run_insforge_node(payload, intent_state)
        return {
            "node_status": "SUCCESS",
            "payload_sent": payload,
            "insforge_response": response,
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "node_status": "ERROR",
            "payload_sent": payload,
            "error": str(exc),
        }
