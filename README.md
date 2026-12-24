# LangGate

![CI](https://github.com/ckothapa03-pixel/langgate/actions/workflows/ci.yml/badge.svg)

A human-in-the-loop approval layer for LangGraph agents. The agent pauses before a
sensitive action, a reviewer approves, edits or rejects it, and the graph resumes.

**Stack:** Python, LangGraph, FastAPI, PostgreSQL / SQLite, Redis, Angular, Docker

## Features
- `hitl_gate()` SDK built on LangGraph `interrupt()`
- Review form generated from the tool's JSON Schema
- Server-side guardrails configured in `backend/app/policies.json`, and read-only fields
- Workflow graph, before/after comparison and decision history
- Claim and release, so two reviewers do not work on the same request
- Version check and idempotency key to prevent double execution
- Time limits per risk level; overdue requests expire without running
- Checkpoint history, and safe reopening of rejected or expired requests
- HMAC-signed webhook alerts for high-risk and expired requests
- Background recovery for approvals interrupted by a crash (never re-runs the action)
- Hash-chained, tamper-evident audit log with verification and CSV export
- OpenTelemetry traces in Jaeger, and Prometheus metrics at `/metrics`
- Alembic database migrations, applied automatically at startup
- Sign-in limit: 5 attempts per user and address, then a 5-minute wait
- GitHub Actions runs the tests and the frontend build on every push
- Signing out ends the session on the server, including copied tokens
- JWT login with an HttpOnly refresh cookie and role-based access
- Live queue updates with Server-Sent Events and Redis Pub/Sub

## Demo logins
Users `operator`, `approver`, `admin` and `auditor`. The local development password is
`langgate-dev` (change it with `DEMO_PASSWORD`).

## Run with Docker (PostgreSQL)
```bash
docker compose -f deploy/docker-compose.yml up --build
```
Open http://localhost:4200.

- Traces: http://localhost:16686 (service `langgate-api`)
- Metrics: http://localhost:8000/metrics

## Run without Docker (SQLite)
Backend (Python 3.11+):
```bash
python -m venv .venv
.venv\Scripts\activate
pip install -e ./sdk -r backend/requirements.txt
cd backend
uvicorn app.main:app --reload
```
Frontend (Node 24.15+ or 26), in a second terminal:
```bash
cd frontend
npm install
npm start
```
Run tests with `pytest` inside `backend`.

## Changing the database
Edit `backend/app/db.py`, then from `backend` run
`alembic revision --autogenerate -m "what changed"`, check the new file in
`app/migrations/versions`, and restart the API.

## Status
Early development. Users are demo accounts, so do not deploy it.
