# LangGate

![CI](https://github.com/ckothapa03-pixel/langgate/actions/workflows/ci.yml/badge.svg)

A human-in-the-loop approval layer for LangGraph agents. The agent pauses before a
sensitive action, a reviewer approves, edits or rejects it, and the graph resumes.

**Stack:** Python, LangGraph, FastAPI, PostgreSQL / SQLite, Redis, Angular, Docker

## Screenshots
**Review:** edit the agent's proposal and compare before and after.

![Review screen](docs/screenshots/review.png)

**Safety check:** a complaint with no amount creates nothing.

![Blocked complaint](docs/screenshots/blocked.png)

**Audit log:** every decision, with hash-chain verification.

![Audit log](docs/screenshots/audit-log.png)

**Users:** admins manage accounts and roles.

![User management](docs/screenshots/users.png)

## Features
- An LLM reads a customer complaint and chooses a refund or a replacement part; a person
  approves it
- Two agent actions behind the same gate: issue a refund, or send a replacement part
- Phone numbers, emails, card, Aadhaar and PAN numbers are removed from complaints before
  the model sees them (pattern matching, so names and addresses are not caught)
- Admin screen for limits, including amounts only an admin may approve
- Queue filtered by risk, with cursor pagination in the API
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
- Sign-in limit: 5 attempts per user and address, and 20 per user from all addresses, then a 5-minute wait
- GitHub Actions runs the tests and the frontend build on every push
- Signing out ends the session on the server, including copied tokens
- Admin screen to add users, change roles, reset passwords and disable accounts
- JWT login with an HttpOnly refresh cookie and role-based access
- Live queue updates with Server-Sent Events and Redis Pub/Sub

## First sign-in (development)
On first start, when there are no users, LangGate creates `operator`, `approver`, `admin`
and `auditor` with the password `langgate-dev` (set `STARTER_PASSWORD` before the first
start to use another). For real use, run production mode below.

## Orders
Docker looks every order up in a stand-in service before it is queued, and again when it is
approved. It knows only these made-up orders (add more in `tools/orders.json`):

| Order | Paid (INR) | Warranty |
|---|---|---|
| CSO-98421 | 1200 | valid |
| CSO-20114 | 800 | valid |
| CSO-31877 | 450 | valid |
| CSO-40562 | 52000 | valid |
| CSO-55555 | 6500 | ended |
| CSO-77001 | 38000 | valid |

For real use set `ORDER_SERVICE_URL` to your order system (see `backend/app/orders.py`).

## Agents that run somewhere else
An admin creates a key under **Agents**. The agent sends actions, waits for the decision and
carries them out itself; see `sdk/README.md` and `tools/example_agent.py`.

## Backups
`.\tools\backup.ps1` saves the database, `.\tools\restore.ps1 <file>` replaces it, and
`.\tools\test_restore.ps1` proves a backup restores without touching your data.

## Production mode

Set `APP_ENV=production` and the API refuses to start until these are safe:

| Setting | Needed |
| --- | --- |
| `JWT_SECRET_KEY` | 32 or more random characters |
| `COOKIE_SECURE` | `true`, with the app served over HTTPS |
| `POSTGRES_PASSWORD` | your own, using letters and numbers (set it before the database is first created) |
| `WEBHOOK_SECRET` | your own |
| `ACTION_URL`, `ACTION_SECRET` | your service, and 32 or more random characters |
| `ADMIN_PASSWORD` | 12 or more characters; creates the first `admin` on an empty database |

In production, nobody can approve a request they created; someone else has to. Set
`REQUIRE_SECOND_PERSON=true` to try this rule in development.

No starter users are created, and it will not start while an active account still uses the
starter password. This mode does not provide HTTPS, backups or real payment and shipping
integrations on its own; see below.

## Connecting your payment or shipping service

Approved actions are sent as `POST {ACTION_URL}/issue_refund` or `/send_replacement`, with
the final values as JSON and these headers:

- `Idempotency-Key`: the same for every attempt on one case. **Your service must not act twice on it.**
- `X-LangGate-Timestamp` and `X-LangGate-Signature`: `sha256=` HMAC, using `ACTION_SECRET`,
  of the timestamp, a dot and the body.

Reply 2xx with `{"reference": "..."}`. A 4xx is treated as a refusal. Errors and timeouts are
tried 3 times, then the request is marked FAILED for a person to check.
`tools/action_service.py` is a working example that moves no money.

## Security and alerts

- Users change their own password with **Change password** (12 or more characters).
- AI requests are limited to 20 per user per 10 minutes (`AI_REQUESTS_PER_10_MINUTES`).
- Email alerts: set `SMTP_HOST`, `SMTP_PORT` (587), `SMTP_USER`, `SMTP_PASSWORD` and
  `ALERT_EMAIL_TO` in `deploy/.env`. They are sent for HIGH and CRITICAL requests.
- CI checks dependencies for known security problems.

## Forms, roles and guardrails

- The review form handles nested values, lists and dates, with a **Raw JSON** view.
- `FINANCE_APPROVER` can do what an approver does, plus amounts that need a finance approver.
- **New request > Service visit** shows the nested form.
- A `read_only_sql` rule is available for agents that propose SQL; no built-in agent uses it.
  Also give that agent a read-only database user.
- Microsoft Teams alerts: set `TEAMS_WEBHOOK_URL`.

## Single sign-on and privacy

- **SSO:** register a web app with your provider (Google, Microsoft Entra, Okta, Keycloak),
  with redirect address `https://<your-host>/api/v1/auth/oidc/callback`, then set `OIDC_ISSUER`,
  `OIDC_CLIENT_ID`, `OIDC_CLIENT_SECRET` and `OIDC_REDIRECT_URI`. An admin first adds each
  user with their email address as the username. Providers that send no `email_verified`
  (such as Entra) need `OIDC_USERNAME_CLAIM=preferred_username`.
- **Redaction:** complaints and log messages have emails, cards, Aadhaar, PAN, phone, UPI and
  social security numbers removed. It does not catch names or addresses; `REDACT_HOOK`
  (`package.module:function`) can add your own detector.
- **CORS:** off. Set `CORS_ORIGINS` only if the web app is on a different address from the API.

## More

- [Architecture](docs/ARCHITECTURE.md), [design decisions](docs/DECISIONS.md), [operations](docs/OPERATIONS.md)
- [API description](docs/openapi.json), [walkthrough](docs/WALKTHROUGH.md), [changes](CHANGELOG.md)
- Browser tests: `pytest e2e` with the app running.
- Release: `git tag v1.0.0` then `git push origin v1.0.0` publishes images and the SDK package.
- Speed: with 100,000 stored requests on PostgreSQL, the queue API's slowest p95 was under
  100 ms on the development machine (`tools/speed_test.py`).

## Running it

- **HTTPS:** add `-f deploy/docker-compose.https.yml` to the compose command.
- **Backup:** `.\tools\backup.ps1`. **Restore:** `.\tools\restore.ps1 backups\<file>`.
  Backups hold real data: keep them private and copy them to another machine.
- **Health:** `/health` and `/ready` on port 8000. Set `LOG_FORMAT=json` for JSON logs.

## Run with Docker (PostgreSQL)
```bash
docker compose -f deploy/docker-compose.yml up --build
```
Open http://localhost:4200.

- Traces: http://localhost:16686 (service `langgate-api`)
- Metrics: http://localhost:8000/metrics

## AI model (optional)
To create requests from complaint text, put your key in `deploy/.env` (ignored by Git):
```
LLM_API_KEY=your-key
```
The default is Gemini through its OpenAI-compatible API. Change `LLM_BASE_URL` and
`LLM_MODEL` to use another provider. Do not send real customer data to a free tier.
Without Docker, set `LLM_API_KEY` as an environment variable.

### Scoring the model
`app/evals.py` sends 16 made-up complaints (including a prompt injection) to your model
and prints a score:
```bash
docker compose -f deploy/docker-compose.yml exec api python -m app.evals
```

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
A working prototype. The included payment service is a stand-in that moves no money, and the starter passwords are public,
so change them before anyone else can reach it.
