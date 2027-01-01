# Architecture

```mermaid
flowchart LR
  UI[Angular console] -->|REST, JWT| API[FastAPI]
  API -->|server-sent events| UI
  API --> DB[(PostgreSQL: requests, audit, checkpoints)]
  API <--> R[(Redis: live events, rate limits)]
  API --> G[LangGraph]
  G --> A[Payment or shipping service]
  API --> O[Order system]
  X[Other agents] -->|agent key| API
  API --> N[Slack, Teams, email, webhooks]
  API --> M[Language model]
```

## Other agents

An agent with a key sends its action to `/api/v1/agent/actions`. It joins the same queue. LangGate
records the decision; the agent reads it, carries the action out itself and reports back.

## One approval, start to finish

1. A graph node calls `hitl_gate()`, which calls LangGraph's `interrupt()`. The checkpoint is saved.
2. The API saves the `PENDING` request, its `CREATED` audit record and its alert in one commit, then
   tells open screens. An interrupted creation is finished once (`backend/app/submissions.py`).
3. A reviewer approves, edits or rejects. The API checks role, schema and business rules.
4. One database update moves `PENDING` to `RESUMING` if the version still matches.
5. The decision is written to the audit log **before** the graph resumes.
6. The node runs again, receives the decision and calls the action service with a per-case key.
