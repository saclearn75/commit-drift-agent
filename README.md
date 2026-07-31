# Commitment Drift Agent

A RocketRide hackathon project that audits whether customer commitments match what engineering actually shipped. It pulls cross-source context, scores drift with an LLM, and logs the intent outcome to a backend — then shows the result in a simple web UI.

## The problem

Sales and support promise features in email. Tickets get marked done. Code may still be draft. Those signals live in different tools, so the mismatch is easy to miss until a customer asks for the feature in production.

## What it does

The agent runs a three-stage audit:

1. **HydraDB** — retrieve linked context across Gmail, Linear, and GitHub (context graph)
2. **OpenAI** — evaluate whether those sources agree (drift / risk / intent)
3. **InsForge** — persist the audit outcome to `drift_logs` via a **custom node**

Two demo modes:

- **3-source audit** — Gmail + Linear + GitHub → typically detects drift (ticket complete, PR still draft)
- **2-source / blind-spot audit** — Gmail + Linear only → can look “clear” when code reality is hidden

## Why these three tools

| Tool | Role in the story |
| --- | --- |
| **HydraDB** | One retrieval layer over commitments scattered across email, tickets, and code. The context graph is what makes “did we ship what we promised?” a single query instead of three manual checks. |
| **RocketRide** | Pipeline / agent framing for the hackathon: design the flow as stages (context → LLM → intent log) and ship a runnable agent UX around that composition. |
| **InsForge** | Durable backend for audit outcomes. Drift status, severity, and summary land in a real table so the run is more than a one-off chat reply. |

**How they connect:** the RocketRide-shaped pipeline is executed by a local FastAPI app. The UI triggers `/api/audit` → HydraDB returns connector context → OpenAI scores drift → the custom InsForge node writes the record → the UI displays each stage’s live output.

## Custom InsForge node (differentiator)

RocketRide did not ship a stock InsForge node in the catalog we had available. Rather than fake a backend step, we **hand-built** a custom intent logger:

- Location: `custom_nodes/insforge_drift_node.py`
- Behavior: maps drift evaluation into InsForge `drift_logs` (`project`, `drift_detected`, `severity`, `summary`) and returns the real record id
- Why it matters: closing the loop from “model said there’s drift” to “logged intent state in our backend” — the piece that turns an LLM demo into an auditable agent step

## Architecture (runtime)

```text
Web UI (app.html)
    → FastAPI /api/audit
        → HydraDB (context graph / connectors)
        → OpenAI (drift & risk evaluation)
        → Custom InsForge node (drift_logs)
    → UI shows each stage
```

## Run instructions

### Prerequisites

- Python 3.10+
- API keys for HydraDB, OpenAI, and InsForge

### 1. Install

```bash
cd commit-drift-agent
python -m pip install -r requirements.txt
```

### 2. Configure env

Copy `.env.example` to `.env` and fill in:

```env
INSFORGE_API_URL=https://<your-app>.us-east.insforge.app/api/database/records/drift_logs
INSFORGE_API_KEY=ik_...
INSFORGE_PROJECT_ID=<uuid>

HYDRADB_BASE_URL=https://api.hydradb.com
HYDRADB_PROJECT_ID=default
HYDRADB_API_KEY=sk_live_...

OPENAI_API_KEY=sk-...
OPENAI_MODEL=gpt-4o-mini
```

InsForge table expected columns: `project`, `drift_detected`, `severity`, `summary` (plus `id` / timestamps).

### 3. Start the API

```bash
uvicorn server:app --reload --host 127.0.0.1 --port 8000
```

### 4. Open the UI

Go to [http://127.0.0.1:8000](http://127.0.0.1:8000)

- **Run 3-Source Audit** — full coverage (expects drift when GitHub draft vs Linear completed)
- **Run 2-Source Audit** — blind-spot mode (GitHub omitted)

The first run can take ~30–60s while HydraDB indexes/retrieves.

### Optional: CLI pipeline

```bash
python main.py
```

### Health check

```bash
curl http://127.0.0.1:8000/api/health
```

## Repo map

| Path | Purpose |
| --- | --- |
| `app.html` | Demo dashboard UI |
| `server.py` | FastAPI entry (`/api/audit`, serves UI) |
| `pipeline.py` | Orchestrates HydraDB → OpenAI → InsForge |
| `services/hydradb_client.py` | HydraDB ingest/query |
| `services/openai_client.py` | Drift evaluation |
| `custom_nodes/insforge_drift_node.py` | **Custom** InsForge intent logger |
| `.env.example` | Required configuration |
