"""HydraDB context graph: ingest connector knowledge and query it."""

from __future__ import annotations

import json
import os
import time
from typing import Any

import requests

HYDRADB_BASE_URL = os.getenv("HYDRADB_BASE_URL", "https://api.hydradb.com").rstrip("/")

# Fixture records representing what Gmail / Linear / GitHub connectors would
# push into HydraDB. Upserted by stable id so HydraDB is the retrieval source.
CONNECTOR_KNOWLEDGE: dict[str, dict[str, Any]] = {
    "Gmail": {
        "id": "acme_saml_gmail_renewal",
        "title": "[ACME-SAML] Contract Renewal",
        "type": "gmail",
        "url": "https://mail.google.com/mail/u/0/#inbox/acme-saml-renewal",
        "timestamp": "2025-07-15T14:22:00Z",
        "content": {
            "text": (
                "Source: Gmail\n"
                "From: sarah@acmecorp.com\n"
                "Subject: [ACME-SAML] Contract Renewal\n\n"
                "We require Okta SAML SSO by mid-August for our $45k renewal."
            )
        },
        "additional_metadata": {
            "connector": "Gmail",
            "from": "sarah@acmecorp.com",
            "subject": "[ACME-SAML] Contract Renewal",
            "project": "ACME-SAML",
        },
        "relations": {"ids": ["acme_saml"], "properties": {"relation": "same_project"}},
    },
    "Linear": {
        "id": "acme_saml_linear_eng402",
        "title": "[ACME-SAML] Implement Okta Metadata Export",
        "type": "linear",
        "url": "https://linear.app/issue/ENG-402",
        "timestamp": "2025-07-20T09:10:00Z",
        "content": {
            "text": (
                "Source: Linear\n"
                "Issue: #ENG-402\n"
                "Title: [ACME-SAML] Implement Okta Metadata Export\n"
                "Status: COMPLETED\n\n"
                "Ticket marked COMPLETED for Okta SAML metadata export work."
            )
        },
        "additional_metadata": {
            "connector": "Linear",
            "issue_id": "#ENG-402",
            "status": "COMPLETED",
            "project": "ACME-SAML",
        },
        "relations": {"ids": ["acme_saml"], "properties": {"relation": "same_project"}},
    },
    "GitHub": {
        "id": "acme_saml_github_pr108",
        "title": "[ACME-SAML] WIP: Draft SAML implementation",
        "type": "github",
        "url": "https://github.com/example/acme-saml/pull/108",
        "timestamp": "2025-07-28T18:05:00Z",
        "content": {
            "text": (
                "Source: GitHub\n"
                "PR: #108\n"
                "Title: [ACME-SAML] WIP: Draft SAML implementation\n"
                "Status: OPEN/DRAFT\n"
                "Merged commits on main: 0\n\n"
                "Pull request is still a draft and has not been merged to production."
            )
        },
        "additional_metadata": {
            "connector": "GitHub",
            "pr_id": "#108",
            "status": "OPEN/DRAFT",
            "merged_commits": 0,
            "project": "ACME-SAML",
        },
        "relations": {"ids": ["acme_saml"], "properties": {"relation": "same_project"}},
    },
}


def _headers(api_key: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {api_key}",
        "API-Version": "2",
    }


def _database() -> str:
    return os.getenv("HYDRADB_PROJECT_ID") or os.getenv("HYDRADB_DATABASE") or "default"


def _api_key() -> str:
    key = os.getenv("HYDRADB_API_KEY") or os.getenv("HYDRA_DB_API_KEY")
    if not key:
        raise RuntimeError("HYDRADB_API_KEY is not set")
    return key


def ensure_database() -> None:
    """Create the HydraDB database if it does not already exist."""
    api_key = _api_key()
    database = _database()
    resp = requests.post(
        f"{HYDRADB_BASE_URL}/databases",
        headers={**_headers(api_key), "Content-Type": "application/json"},
        json={"database": database},
        timeout=60,
    )
    if resp.status_code not in (200, 201, 409):
        legacy = requests.post(
            f"{HYDRADB_BASE_URL}/tenants",
            headers={**_headers(api_key), "Content-Type": "application/json"},
            json={"tenant_id": database},
            timeout=60,
        )
        if legacy.status_code not in (200, 201, 409):
            pass


def ingest_connector_knowledge(connectors: list[str]) -> dict[str, Any]:
    """Upsert selected connector records into HydraDB as app_knowledge."""
    api_key = _api_key()
    database = _database()
    records = []
    for name in connectors:
        doc = CONNECTOR_KNOWLEDGE.get(name)
        if not doc:
            continue
        records.append(
            {
                **doc,
                "database": database,
                "collection": name.lower(),
            }
        )

    if not records:
        return {"ingested": 0, "ids": []}

    ensure_database()
    resp = requests.post(
        f"{HYDRADB_BASE_URL}/context/ingest",
        headers=_headers(api_key),
        data={
            "type": "knowledge",
            "database": database,
            "app_knowledge": json.dumps(records),
        },
        timeout=120,
    )
    if resp.status_code >= 400:
        raise RuntimeError(f"HydraDB ingest failed ({resp.status_code}): {resp.text[:500]}")

    payload = resp.json()
    data = payload.get("data", payload)
    results = data.get("results") or []
    ids = [item.get("id") or item.get("source_id") for item in results if item.get("id") or item.get("source_id")]
    if not ids:
        ids = [r["id"] for r in records]
    return {"ingested": len(records), "ids": ids, "raw": data}


def wait_until_indexed(ids: list[str], timeout_sec: float = 60.0) -> dict[str, Any]:
    """Poll HydraDB until ingested ids are searchable, or timeout."""
    if not ids:
        return {"ready": True, "statuses": []}

    api_key = _api_key()
    database = _database()
    deadline = time.time() + timeout_sec
    last_statuses: list[dict[str, Any]] = []

    while time.time() < deadline:
        resp = requests.get(
            f"{HYDRADB_BASE_URL}/context/status",
            headers=_headers(api_key),
            params={"database": database, "ids": ",".join(ids)},
            timeout=60,
        )
        if resp.status_code < 400:
            payload = resp.json()
            data = payload.get("data", payload)
            last_statuses = data.get("statuses") or data.get("results") or []
            pending = []
            for item in last_statuses:
                status = str(item.get("indexing_status") or item.get("status") or "").lower()
                if status in {"queued", "processing", "pending", "indexing", "graph_creation"}:
                    pending.append(item.get("id"))
            if last_statuses and not pending:
                return {"ready": True, "statuses": last_statuses}

        # Also probe query readiness — app_knowledge can become searchable
        # slightly before status reports completed.
        probe = requests.post(
            f"{HYDRADB_BASE_URL}/query",
            headers={**_headers(api_key), "Content-Type": "application/json"},
            json={
                "database": database,
                "query": "ACME-SAML Okta SAML SSO ENG-402",
                "type": "knowledge",
                "query_by": "hybrid",
                "max_results": 1,
                "query_apps": True,
            },
            timeout=60,
        )
        if probe.status_code < 400:
            chunks = (probe.json().get("data") or {}).get("chunks") or []
            if chunks:
                return {"ready": True, "statuses": last_statuses, "probe_hits": len(chunks)}

        time.sleep(2.0)

    return {"ready": False, "statuses": last_statuses}


def _extract_text(chunk: dict[str, Any]) -> str:
    content = chunk.get("chunk_content") or chunk.get("content") or chunk.get("text")
    if isinstance(content, str):
        try:
            parsed = json.loads(content)
        except json.JSONDecodeError:
            return content
        if isinstance(parsed, dict):
            inner = parsed.get("content")
            if isinstance(inner, dict):
                return str(inner.get("text") or inner.get("markdown") or "")
            return str(parsed.get("text") or content)
        return content
    if isinstance(content, dict):
        return str(content.get("text") or content.get("markdown") or "")
    return str(chunk.get("snippet") or chunk.get("chunk") or "")


def _extract_connector(chunk: dict[str, Any], text: str) -> str:
    meta = chunk.get("additional_metadata") or chunk.get("metadata") or {}
    if isinstance(meta, dict) and meta.get("connector"):
        return str(meta["connector"])
    ctype = str(chunk.get("type") or "").lower()
    for name in ("Gmail", "Linear", "GitHub"):
        if name.lower() == ctype or name.lower() in text.lower() or f"source: {name.lower()}" in text.lower():
            return name
    collection = str(chunk.get("collection") or chunk.get("sub_tenant_id") or "")
    for name in ("Gmail", "Linear", "GitHub"):
        if name.lower() == collection.lower():
            return name
    return ctype or "unknown"


def _extract_title(chunk: dict[str, Any], text: str) -> str:
    raw_content = chunk.get("chunk_content")
    if isinstance(raw_content, str):
        try:
            parsed = json.loads(raw_content)
            if isinstance(parsed, dict) and parsed.get("title"):
                return str(parsed["title"])
        except json.JSONDecodeError:
            pass
    for key in ("title", "filename", "source"):
        value = chunk.get(key)
        if value and not _looks_like_hash(str(value)):
            return str(value)
    for line in text.splitlines():
        lower = line.lower()
        if lower.startswith("subject:"):
            return line.split(":", 1)[1].strip()
        if lower.startswith("title:"):
            return line.split(":", 1)[1].strip()
    chunk_id = str(chunk.get("id") or chunk.get("chunk_uuid") or "result")
    return chunk_id if not _looks_like_hash(chunk_id) else "context hit"


def _looks_like_hash(value: str) -> bool:
    return len(value) >= 24 and all(ch in "0123456789abcdef" for ch in value.lower())


def query_context_graph(connectors: list[str], query: str | None = None) -> dict[str, Any]:
    """Query HydraDB for commitment-related context across selected connectors."""
    api_key = _api_key()
    database = _database()
    collections = [c.lower() for c in connectors if c in CONNECTOR_KNOWLEDGE]
    q = query or (
        "ACME-SAML Okta SAML SSO contract renewal ENG-402 PR draft commitment status"
    )

    body: dict[str, Any] = {
        "database": database,
        "query": q,
        "type": "knowledge",
        "query_by": "hybrid",
        "mode": "thinking",
        "max_results": 10,
        "graph_context": True,
        "query_apps": True,
        "recency_bias": 0.2,
    }
    if collections:
        body["collections"] = collections

    resp = requests.post(
        f"{HYDRADB_BASE_URL}/query",
        headers={**_headers(api_key), "Content-Type": "application/json"},
        json=body,
        timeout=120,
    )
    if resp.status_code >= 400 and "collections" in body:
        body.pop("collections", None)
        resp = requests.post(
            f"{HYDRADB_BASE_URL}/query",
            headers={**_headers(api_key), "Content-Type": "application/json"},
            json=body,
            timeout=120,
        )
    if resp.status_code >= 400:
        raise RuntimeError(f"HydraDB query failed ({resp.status_code}): {resp.text[:500]}")

    payload = resp.json()
    data = payload.get("data", payload)
    chunks = data.get("chunks") or data.get("results") or data.get("documents") or []

    allowed = {c.lower() for c in connectors}
    formatted = []
    for chunk in chunks:
        text = _extract_text(chunk).strip()
        connector = _extract_connector(chunk, text)
        if allowed and connector.lower() not in allowed:
            continue
        title = _extract_title(chunk, text)
        formatted.append(
            {
                "connector": connector,
                "title": title,
                "text": text,
                "score": chunk.get("score") or chunk.get("relevance"),
                "id": chunk.get("id") or chunk.get("chunk_uuid"),
            }
        )

    # Prefer one clean hit per connector for the dashboard / LLM prompt.
    best_by_connector: dict[str, dict[str, Any]] = {}
    for item in formatted:
        key = str(item["connector"]).lower()
        prev = best_by_connector.get(key)
        # Prefer stable ACME demo ids over opaque upload hashes.
        item_id = str(item.get("id") or "")
        prefer = item_id.startswith("acme_saml_")
        if prev is None:
            best_by_connector[key] = item
        elif prefer and not str(prev.get("id") or "").startswith("acme_saml_"):
            best_by_connector[key] = item

    # Keep connector order from the request when possible.
    ordered = []
    seen = set()
    for name in connectors:
        key = name.lower()
        if key in best_by_connector:
            ordered.append(best_by_connector[key])
            seen.add(key)
    for key, item in best_by_connector.items():
        if key not in seen:
            ordered.append(item)

    display_lines = []
    for item in ordered:
        preview = " ".join(item["text"].split())[:240]
        display_lines.append(f"- [{item['connector']}] {item['title']}: {preview}")

    if not display_lines:
        for name in connectors:
            display_lines.append(f"- [{name}] No HydraDB hits for this connector yet.")

    return {
        "connectors": connectors,
        "query": q,
        "hits": ordered,
        "display": "\n".join(display_lines),
        "graph": data.get("graph") or data.get("graph_context") or data.get("relations"),
        "raw": data,
    }


def fetch_context_for_connectors(connectors: list[str]) -> dict[str, Any]:
    """Ingest selected connector knowledge, wait for index, then query HydraDB."""
    # Only ingest selected connectors so blind-spot runs cannot see GitHub.
    ingest_info = ingest_connector_knowledge(connectors)
    index_info = wait_until_indexed(ingest_info.get("ids") or [])
    context = query_context_graph(connectors)
    context["ingest"] = ingest_info
    context["index"] = index_info
    return context
