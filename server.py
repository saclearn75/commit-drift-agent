"""FastAPI backend for the Commitment Drift Agent dashboard."""

from __future__ import annotations

import os
import sys

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from typing import List

load_dotenv()

sys.path.append(os.path.dirname(os.path.abspath(__file__)))
from pipeline import run_pipeline

app = FastAPI(title="RocketRide Commitment Drift Agent API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class AuditRequest(BaseModel):
    connectors: List[str] = Field(default_factory=lambda: ["Gmail", "Linear", "GitHub"])


@app.get("/")
async def index():
    path = os.path.join(os.path.dirname(__file__), "app.html")
    return FileResponse(path)


@app.get("/api/health")
async def health():
    return {
        "ok": True,
        "hydra_configured": bool(os.getenv("HYDRADB_API_KEY") or os.getenv("HYDRA_DB_API_KEY")),
        "openai_configured": bool(os.getenv("OPENAI_API_KEY")),
        "insforge_configured": bool(os.getenv("INSFORGE_API_KEY") and os.getenv("INSFORGE_API_URL")),
    }


@app.post("/api/audit")
async def run_audit(req: AuditRequest):
    connectors = req.connectors or []
    if not connectors:
        raise HTTPException(status_code=400, detail="connectors must be a non-empty list")

    try:
        node_result = run_pipeline(connectors)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    return {"result": node_result}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("server:app", host="127.0.0.1", port=8000, reload=True)
