# AI Alert Triage & Automated Resolution Platform

## Overview

An AI-powered platform that ingests infrastructure alerts (from BigPanda or manual input), runs a multi-stage LangGraph workflow to classify them and analyze root causes, creates GitLab issues, and optionally triggers automated resolution using Airflow DAGs compiled from AI-generated JSON configs.

**Key safety principles:**

- AI generates **JSON config only** — never raw executable code
- All operators are **pre-registered** in a versioned registry with parameter schemas and safety rules
- **5-layer validation** runs before any DAG compilation
- **Human-in-the-loop checkpoint** before every GitLab issue is created
- Kill switch, retry limits, environment restrictions, and forbidden action lists enforce guardrails

---

## Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                       TRIAGE WORKFLOW                           │
│                                                                 │
│  Alert (BigPanda/Manual)                                        │
│         │                                                       │
│         ▼                                                       │
│  Context Aggregation (logs, topology, deployments)              │
│         │                                                       │
│         ▼                                                       │
│  Classification Agent ──► Root Cause Agent                     │
│         │                        │                             │
│         ▼                        ▼                             │
│  Similar Incident Search    Draft Issue Agent                   │
│                                  │                             │
│                    ┌─────────────┘                             │
│                    ▼                                           │
│           Human Review (LangGraph checkpoint)                   │
│                    │                                           │
│            approved / rejected                                  │
│                    │                                           │
│                    ▼                                           │
│           GitLab Issue Created                                  │
└─────────────────────────────────────────────────────────────────┘

┌─────────────────────────────────────────────────────────────────┐
│                    RESOLUTION WORKFLOW                          │
│                                                                 │
│  GitLab Issue                                                   │
│       │                                                         │
│       ▼                                                         │
│  Planner Agent (uses operator registry)                         │
│       │                                                         │
│       ▼                                                         │
│  Config Generator Agent → JSON Config (NOT Python code)        │
│       │                                                         │
│       ▼                                                         │
│  Validation Engine (5 layers):                                  │
│    1. Schema validation                                         │
│    2. Operator registry validation                              │
│    3. Parameter schema validation                               │
│    4. Guardrail/policy validation                               │
│    5. Dependency graph validation (cycle detection)             │
│       │                                                         │
│       ▼                                                         │
│  DAG Compiler (deterministic Python — no AI)                    │
│       │                                                         │
│       ▼                                                         │
│  GitLab Pipeline Trigger                                        │
│       │                                                         │
│       ▼                                                         │
│  Log Analyzer Agent                                             │
│       │                                                         │
│   ┌───┴────────────────┐                                        │
│   ▼                    ▼                                        │
│ Success             Failure (retryable?)                        │
│ Close Issue          └──► Retry (max 3) ──► Update Issue       │
└─────────────────────────────────────────────────────────────────┘
```

---

## Tech Stack

| Layer    | Technology                                   |
| -------- | -------------------------------------------- |
| Frontend | React 18, TypeScript, Vite, Tailwind CSS     |
| Backend  | Python 3.12, FastAPI, LangGraph, Pydantic v2 |
| LLM      | OpenAI GPT-4o (via `langchain-openai`)       |
| Worker   | Python async, PostgreSQL job polling         |
| Database | PostgreSQL 16                                |
| DevOps   | GitLab Issues + Pipelines + Runner           |

---

## Project Structure

```
ai-agent-gitlab/
├── frontend/                  # React + Vite UI
│   └── src/
│       ├── api/               # Typed API clients
│       ├── components/        # Shared UI components
│       └── pages/             # Route pages
│
├── backend/                   # FastAPI + LangGraph
│   ├── app/
│   │   ├── agents/            # LLM agents (classifier, rca, planner, etc.)
│   │   ├── workflows/         # LangGraph triage + resolution graphs
│   │   ├── services/          # GitLab, validation, DAG compiler, memory
│   │   ├── registry/          # Operator registry (versioned, DB-backed)
│   │   ├── models/            # SQLAlchemy ORM models
│   │   ├── schemas/           # Pydantic v2 schemas
│   │   ├── api/               # FastAPI routes
│   │   └── core/              # Logging, guardrails, audit trail
│   └── alembic/               # Database migrations
│
├── worker/                    # Background job processor
│   └── processors/            # Triage + resolution processors
│
├── shared/
│   └── schemas/               # Canonical JSON schemas
│
└── infrastructure/
    └── docker-compose.yml     # Full stack compose
```

---

## Prerequisites

- Docker + Docker Compose
- OpenAI API key
- GitLab project with a personal access token (scope: `api`)

---

## Quick Start

### 1. Configure environment

```bash
cd infrastructure
cp .env.example .env
# Fill in OPENAI_API_KEY, GITLAB_URL, GITLAB_TOKEN, GITLAB_PROJECT_ID, SECRET_KEY
```

### 2. Start all services

```bash
cd infrastructure
docker-compose up -d
```

| Service            | URL                        |
| ------------------ | -------------------------- |
| Frontend           | http://localhost:3000      |
| Backend API        | http://localhost:8000      |
| API Docs (Swagger) | http://localhost:8000/docs |

### 3. Run database migrations (first time)

```bash
docker-compose exec backend alembic upgrade head
```

The backend also auto-creates tables and seeds the operator registry on startup.

---

## Development Setup

### Backend

```bash
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # fill in your values
uvicorn app.main:app --reload --port 8000
```

### Frontend

```bash
cd frontend
npm install
npm run dev   # runs on http://localhost:3000, proxies /api → localhost:8000
```

### Worker

```bash
cd worker
# Uses the same .env as backend (copy or symlink)
python -m worker.main
```

---

## API Reference

### Alert Ingestion

```
POST /api/v1/alerts/manual          Submit manual alert from UI
POST /api/v1/alerts/bigpanda        Submit single BigPanda alert
POST /api/v1/webhooks/bigpanda      BigPanda webhook (batch)
GET  /api/v1/alerts                 List alerts (paginated, filterable by status)
GET  /api/v1/alerts/{id}            Get alert details + AI analysis
```

### Triage Workflow

```
GET  /api/v1/triage/{alert_id}/status     Get triage progress + AI results
POST /api/v1/triage/{alert_id}/approve   Approve or reject draft issue
```

Body for approve:

```json
{
  "approval_status": "approved",
  "user_edits": {},
  "reviewer_notes": "Looks correct"
}
```

### Resolution Workflow

```
POST /api/v1/resolution/trigger/{issue_id}     Start resolution workflow
GET  /api/v1/resolution/{execution_id}/status  Poll execution status
```

### Operator Registry

```
GET  /api/v1/operators              List all registered operators
POST /api/v1/operators              Register a new operator
GET  /api/v1/operators/{id}         Get operator details
```

---

## BigPanda Webhook

Configure BigPanda to POST to:

```
https://your-domain/api/v1/webhooks/bigpanda
```

Expected payload shape:

```json
{
  "id": "incident-id",
  "status": "critical",
  "service": "api-gateway",
  "host": "prod-api-01",
  "check": "High CPU Usage",
  "description": "CPU usage exceeded 95% threshold",
  "environment": "production"
}
```

---

## Adding Custom Operators

Register via the API or add to the seed list in [backend/app/registry/operator_registry.py](backend/app/registry/operator_registry.py):

```json
{
  "operator_id": "custom.drain_queue",
  "version": "1.0.0",
  "name": "Drain Queue",
  "description": "Drains a specific message queue on a target host",
  "parameters_schema": {
    "type": "object",
    "required": ["host", "queue_name"],
    "properties": {
      "host": { "type": "string" },
      "queue_name": { "type": "string" },
      "dry_run": { "type": "boolean", "default": true }
    }
  },
  "adapter_type": "ssh",
  "allowed_environments": ["staging", "production"],
  "airflow_operator_class": "SSHOperator",
  "requires_approval": false
}
```

Once registered, the AI planner can select this operator in resolution plans. The DAG compiler
then emits the correct Airflow task for it.

---

## Guardrails Reference

| Guardrail                | Config                                                                        |
| ------------------------ | ----------------------------------------------------------------------------- |
| Kill switch              | `KILL_SWITCH=true` env var — halts all executions                             |
| Forbidden actions        | Hardcoded in [backend/app/core/guardrails.py](backend/app/core/guardrails.py) |
| Operator whitelist       | AI must only use operators in the registry                                    |
| Environment restrictions | Per-operator `allowed_environments` list                                      |
| Approval gate            | `requires_approval: true` on operator record                                  |
| Retry limit              | `MAX_RETRIES=3` env var (default)                                             |

---

## Extending Context Aggregation

Edit [backend/app/services/context_aggregator.py](backend/app/services/context_aggregator.py) to
wire in your real data sources:

```python
async def _fetch_recent_logs(host, service, context):
    # Replace mock with real call to Elasticsearch, Loki, Splunk, etc.
    async with httpx.AsyncClient() as c:
        res = await c.get(f"https://elasticsearch:9200/logs/_search?q=host:{host}")
        context["logs"] = res.json()["hits"]["hits"]
```

Common integrations:

- **Logs**: Elasticsearch, Splunk, Loki, CloudWatch Logs
- **Metrics**: Prometheus, Datadog, New Relic
- **Topology**: CMDB, Istio, Consul
- **Deployments**: ArgoCD, Spinnaker, Harness

---

## Key Design Decisions

### DB-based job queue (no Redis/Celery)

PostgreSQL with `SELECT ... FOR UPDATE SKIP LOCKED` handles thousands of concurrent jobs safely
with no extra infrastructure. The worker runs 5 concurrent coroutines (3 triage, 2 resolution).
Switch to Celery + Redis only if you need >10k jobs/second or complex task routing.

### JSON config → compiled DAG (not AI-generated code)

AI outputs a validated JSON config. The backend's `DAGCompiler` deterministically translates that
to Airflow Python. This means:

- No arbitrary code execution paths from AI
- Every execution is auditable and reproducible
- Validation can run before a single line of DAG code is written

### LangGraph for workflows

Explicit state machines with `MemorySaver` checkpoints allow:

- Human-in-the-loop via `interrupt_before`
- Retry loops with preserved state across steps
- Real-time streaming of workflow progress to the UI
