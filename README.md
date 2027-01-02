<img src="docs/brand/LangGate-app.svg" alt="" width="96" height="96">

# LangGate

![CI](https://github.com/ckothapa03-pixel/langgate/actions/workflows/ci.yml/badge.svg)

A human-in-the-loop approval layer for LangGraph agents. The agent pauses before a
sensitive action, a reviewer approves, edits or rejects it, and the graph resumes.

**Stack:** Python, LangGraph, FastAPI, PostgreSQL / SQLite, Redis, Angular, Docker

## Screenshots
**Sign up:** create an account, confirm the email, set up your organization.

![Home page](docs/screenshots/home.png)

![Sign-up page](docs/screenshots/signup.png)

![Overview](docs/screenshots/overview.png)

**Review:** the order's details, the agent's proposal, and your version before and after.

![Review screen](docs/screenshots/review.png)

**Order check:** a request for an order that does not exist never reaches the queue.

![Refused request](docs/screenshots/refused.png)

**Audit log:** every decision, with hash-chain verification.

![Audit log](docs/screenshots/audit-log.png)

**Agents:** other programs get their own keys. They can ask, but never approve.

![Agents](docs/screenshots/agents.png)

**Team:** admins manage accounts and roles.

![User management](docs/screenshots/users.png)

**Reports**

![Reports](docs/screenshots/reports.png)

## Features
**Approvals**
- Refunds, replacement parts and service visits, created from a form or from a customer's
  message (an LLM proposes; a person decides)
- Orders are checked before queueing and again at approval, so a refund cannot exceed what was paid
- Other agents can send their own actions for approval with the SDK
- Approve, edit or reject; server-side rules, read-only fields and editable limits with history
- Claim and release, a second-person rule, and time limits that expire requests without running them

**Safety**
- One action per case, with idempotency keys and one refund and one replacement per order
- An unconfirmed outcome is marked UNKNOWN for a person to check, never silently repeated
- Approved, simulated, reported and confirmed are shown as different things, and every execution attempt is kept
- Emergency stop: one switch blocks every approval and action
- Hash-chained audit log with verification and CSV export
- Personal details are removed from messages before the model sees them (pattern matching,
  so names and addresses are not caught)

**Sign-in**
- Roles, rotating refresh tokens, sign-in limits, account management and optional single sign-on

**Running it**
- Live queue updates, alerts by webhook, Teams or email, Jaeger traces and Prometheus metrics
- PostgreSQL or SQLite with automatic migrations, backup and restore scripts
- A second alert when a request has waited half its time limit
- Reports: what is waiting, time to decide, rejections, approved refunds, each reviewer
- Two-step login with an authenticator app and one-time recovery codes
- A daily database backup in Docker, and optional Prometheus monitoring
- Tests, security scans and browser accessibility checks in GitHub Actions

## First sign-in (development)
On first start, when there are no users, LangGate creates `operator`, `approver`, `admin`
and `auditor` with the password `langgate-dev` (set `STARTER_PASSWORD` before the first
start to use another). For real use, run production mode below.

## Organizations
One installation can serve several organizations, each with its own requests, agents, policies,
users, reports and audit entries. Existing data belongs to the first organization.

- **Forgot password:** *Forgot password?* on the sign-in page emails a link that works once, for
  one hour. Setting a new password signs out every earlier session; two-step login stays on.
- **Invite:** an admin opens Team and invites by email. The link works once, for 24 hours.
- **Sign up:** set `ALLOW_SIGNUP=true` to open the "Create your account" page. After confirming the
  email address, the person sets up the organization (name, slug, type, team size, workspace).
- **Links:** set `APP_URL` to the address people open, and `SMTP_HOST` to send the emails. Without
  a mail server in development the link is written to the API log
  (`docker compose -f deploy/docker-compose.yml logs api`).

- **Google and GitHub:** the buttons appear once their keys are set (see `docs/OPERATIONS.md`).

Limits today: the built-in refund, replacement, visit and AI requests, and the alerts, work for the
first organization only. Other organizations send requests through their own agents. Keep sign-up
closed on a public server until the separation has been independently reviewed. It is enforced by
the application and, on PostgreSQL, by Row-Level Security as well.
See `docs/ROADMAP.md`.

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

## Production mode

Set `APP_ENV=production` and the API refuses to start until these are safe:

| Setting | Needed |
| --- | --- |
| `JWT_SECRET_KEY` | 32 or more random characters |
| `MFA_KEY` | 32 or more random characters; encrypts two-step login keys |
| `COOKIE_SECURE` | `true`, with the app served over HTTPS |
| `POSTGRES_PASSWORD` | your own, using letters and numbers (set it before the database is first created) |
| `WEBHOOK_SECRET` | your own |
| `ACTION_URL`, `ACTION_SECRET` | your service, and 32 or more random characters |
| `ORDER_SERVICE_URL` | your order system |
| `ADMIN_PASSWORD` | 12 or more characters; creates the first `admin` on an empty database |

In production, nobody can approve a request they created; someone else has to. Set
`REQUIRE_SECOND_PERSON=true` to try this rule in development.

No starter users are created, and it will not start while an active account still uses the
starter password. This mode does not provide HTTPS, off-machine backups or real payment and shipping
integrations on its own; see below.

## Connecting your payment or shipping service

Approved actions are sent as `POST {ACTION_URL}/issue_refund` or `/send_replacement`, with
the final values as JSON and these headers:

- `Idempotency-Key`: the same for every attempt on one case. **Your service must not act twice on it.**
- `X-LangGate-Timestamp` and `X-LangGate-Signature`: `sha256=` HMAC, using `ACTION_SECRET`,
  of the timestamp, a dot and the body.

Reply 2xx with `{"reference": "..."}`. A 4xx is a refusal and the request is marked FAILED (408, 409 and 425 count as
unsure). LangGate tries again by itself (up to 3 times) only when it could not connect, so
nothing was sent. A server error or a timeout marks the request UNKNOWN for an admin to check.
`tools/action_service.py` is a working example that moves no money.

## Security and alerts

- Users change their own password with **Change password** (12 or more characters).
- AI requests are limited to 20 per user per 10 minutes (`AI_REQUESTS_PER_10_MINUTES`).
- Email alerts: set `SMTP_HOST`, `SMTP_PORT` (587), `SMTP_USER`, `SMTP_PASSWORD` and
  `ALERT_EMAIL_TO` in `deploy/.env`. They are sent for HIGH and CRITICAL requests.
- CI checks dependencies and images for known security problems, scans for committed secrets and
  saves a list of what is in each image. See [SECURITY.md](SECURITY.md) to report a problem.

## Forms, roles and guardrails

- The review form handles nested values, lists and dates, with a **Raw JSON** view.
- `FINANCE_APPROVER` can do what an approver does, plus amounts that need a finance approver.
- **New request > Service visit** shows the nested form.
- A `read_only_sql` rule is available for agents that propose SQL; no built-in agent uses it.
  Also give that agent a read-only database user.
- Microsoft Teams alerts: set `TEAMS_WEBHOOK_URL`.

## Two-step login, escalation and reports
- **Two-step login:** *Account security* in the side menu. Save the recovery codes it shows.
  An admin can reset it on the *Team* screen if someone loses their phone.
  `REQUIRE_MFA=true` makes approvers and admins set it up (not together with single sign-on).
- **Escalation:** after half the time limit, a second alert goes to your alert channels, for
  every risk level. Change the share with `ESCALATE_AT` (`0` turns it off).
- **Reports:** for approvers, admins and auditors, over 7, 30 or 90 days.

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

- [Architecture](docs/ARCHITECTURE.md), [design decisions](docs/DECISIONS.md), [operations](docs/OPERATIONS.md), [roadmap](docs/ROADMAP.md)
- [API description](docs/openapi.json), [walkthrough](docs/WALKTHROUGH.md), [changes](CHANGELOG.md)
- [Contributing](CONTRIBUTING.md) and [security](SECURITY.md)
- Browser tests: `pytest e2e` with the app running.
- Release: `git tag v1.0.0` then `git push origin v1.0.0` publishes images and the SDK package.
- Speed: with 100,000 stored requests on PostgreSQL, the queue API's slowest p95 was under
  100 ms on the development machine (`tools/speed_test.py`).

## Running it

- **HTTPS:** add `-f deploy/docker-compose.https.yml` to the compose command.
- **Daily backup:** Docker writes one into `backups/` and keeps 14 days. Copy that folder to
  another machine as well.
- **Monitoring:** add `-f deploy/docker-compose.monitoring.yml`, then open
  http://localhost:9090/alerts. Set where alerts go in `deploy/alertmanager.yml`.
- **Backup now:** `.\tools\backup.ps1`. **Restore:** `.\tools\restore.ps1 backups\<file>`.
  **Check a backup restores:** `.\tools\test_restore.ps1` (your data is not touched).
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
`app/evals.py` sends 17 made-up complaints (including a prompt injection) to your model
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
The approval layer is built and tested. The included order, payment and shipping service is a
stand-in that moves no money, and the starter passwords are public. Before real use, connect your
own services, run production mode over HTTPS and have someone independent review the security
([checklist](docs/OPERATIONS.md)).
