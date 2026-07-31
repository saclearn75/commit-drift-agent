"""RocketRide pipeline: HydraDB -> OpenAI drift eval -> InsForge intent log."""

from __future__ import annotations

import json
from typing import Any

from dotenv import load_dotenv

load_dotenv()

from custom_nodes.insforge_drift_node import run_insforge_node
from services.hydradb_client import fetch_context_for_connectors
from services.openai_client import evaluate_drift


def run_pipeline(active_connectors: list[str]) -> dict[str, Any]:
    """
    Commitment Drift Audit pipeline.

    1. HydraDB — ingest/query connector context graph
    2. OpenAI — evaluate drift & risk from retrieved context
    3. InsForge — log intent state
    """
    print("=" * 50)
    print(" Running RocketRide Pipeline: Commitment Drift Audit")
    print(f" Active HydraDB Connectors: {active_connectors}")
    print("=" * 50)

    print("\n1. [HydraDB Node] Retrieving context graph...")
    hydra_context = fetch_context_for_connectors(active_connectors)
    print(hydra_context.get("display") or "(no display text)")

    print("\n2. [LLM Node] Evaluating drift & risk via OpenAI...")
    evaluation = evaluate_drift(active_connectors, hydra_context)
    print(f"   Result: Status={evaluation['drift_status']} | Risk={evaluation['risk_level']}")
    print(f"   Summary: {evaluation['summary']}")

    print("\n3. [Custom InsForge Node] Dispatching payload to InsForge...")
    llm_payload = {
        "project_id": "ACME-SAML",
        "drift_status": evaluation["drift_status"],
        "risk_level": evaluation["risk_level"],
        "summary": evaluation["summary"],
        "intent_state": evaluation["intent_state"],
        "sources_evaluated": active_connectors,
    }

    try:
        insforge_response = run_insforge_node(llm_payload, evaluation["intent_state"])
        node_result: dict[str, Any] = {
            "node_status": "SUCCESS",
            "payload_sent": llm_payload,
            "insforge_response": insforge_response,
            "hydra_context": {
                "display": hydra_context.get("display"),
                "hits": [
                    {
                        "connector": h.get("connector"),
                        "title": h.get("title"),
                        "text": h.get("text"),
                        "score": h.get("score"),
                    }
                    for h in (hydra_context.get("hits") or [])
                ],
                "query": hydra_context.get("query"),
            },
            "llm_evaluation": evaluation,
        }
        print("   InsForge Status: SUCCESS")
        print(f"   Logged Record ID: {insforge_response.get('record_id')}")
    except Exception as exc:  # noqa: BLE001
        node_result = {
            "node_status": "ERROR",
            "payload_sent": llm_payload,
            "error": str(exc),
            "hydra_context": {
                "display": hydra_context.get("display"),
                "hits": [
                    {
                        "connector": h.get("connector"),
                        "title": h.get("title"),
                        "text": h.get("text"),
                        "score": h.get("score"),
                    }
                    for h in (hydra_context.get("hits") or [])
                ],
                "query": hydra_context.get("query"),
            },
            "llm_evaluation": evaluation,
        }
        print("   InsForge Status: ERROR")
        print(f"   Error Details: {exc}")

    print("\n" + "=" * 50 + "\n")
    return node_result


if __name__ == "__main__":
    result = run_pipeline(["Gmail", "Linear", "GitHub"])
    print(json.dumps(result, indent=2, default=str))
