# Changelog

## 1.0.0 (not released yet)
- The queue has four tabs with totals from the server: Pending, Needs checking, Recently decided
  and All. Each pages by cursor with the same filters, with no limit on how far back you can go.
  Top search asks the server
- Overview numbers open the same requests they count, and do not change with queue filters
- New: `GET /api/v1/queue-summary`, `state=investigate` and `state=closed` on the request list,
  several risk levels (`risk_level=HIGH,CRITICAL`), and `state` on each agent (an expired key is
  no longer shown as active)
- Team screen password and username hints now match the server
- **Changed:** with no `ACTION_URL`, an approved built-in action now shows **Simulated** and is not
  counted as executed. Before, it showed Done. The result message ends with
  "(simulated, nothing was sent)"
- A finished action now says who says so: your action service, the agent, or an admin. Reports
  and the overview count these apart, and count unknown and given-up actions separately.
  Database migration 0026
- **Changed:** the agent status endpoint returns `may_execute` and `outcome_source`, and stops
  returning `args` once an outcome is recorded, so a completed action is not sent again. An agent
  cannot report on an action an admin has already settled (409)
- Each request says who may try it again (`retry`)
- An agent action an admin had already confirmed is no longer offered to the agent after an
  upgrade. Simulated attempts are listed as Simulated, and given-up ones as gave up instead of
  not confirmed. Database migration 0027
- **Changed:** "due soon" now means one thing everywhere: the last quarter of the time limit, at
  most 15 minutes. The queue filter used a flat 15 minutes, so a CRITICAL request now shows as due
  soon for its last 3 minutes 45 seconds
- Each request is warned about once, across organizations, restarts and API copies. Before, the
  warning repeated on every check when more than one organization had one. Database migration 0025
- A failure while a request is being created no longer loses or duplicates it. The request, its
  audit record and its alert are saved together, and an agent's interrupted submission is finished
  by a retry or in the background. Database migration 0024
- A raised minimum risk level now applies to a recovered submission and to a reopened agent
  action. A slow worker that another has replaced can no longer save or release the submission
- **Changed:** an agent that reuses an `external_id` with any different summary, reason, risk level,
  editable fields or arguments now gets 409. Before, only the tool and arguments were compared
- AI complaint intake now refuses unclear proposals. A missing action is no longer read as a
  refund, the order number must match a whole word in the complaint, and complaints with two
  look-alike order numbers are refused. The model provider's replies are no longer logged
- The refund amount and replacement quantity must also be stated clearly in the complaint.
  New request has an optional Order number box for messages that do not settle which order
- New official logo everywhere, drawn by one component, with new favicons, app icons, web manifest
  and a loading screen. Brand files are in `docs/brand`
- Approval queue keeps the list beside the open request, with separate scrolling, Previous and
  Next, expand/restore, and a link for each request. Browser Back works on phones
- Settings, Team, Policies and Agents open as menus of choices
- Settings: profile name, organization details, and a list of active sessions you can end
- Team: searchable members, password reset links, and invitations you can resend or revoke
- Policies: switch rules on and off, test a value without running anything, restore a version
- Agents: stop or resume chosen agents. Replacing a key no longer re-enables a disabled agent
- Audit log is paged, and its export follows the filters on screen
- Overview shows the three gates in one row, each opening the matching requests
- Database migration 0023
- New design across the whole app: public home page, stone-gate sign-in pages, an Overview screen,
  full-page review of a request, search and alerts, and layouts for phones. Fonts are bundled
  (Newsreader, Instrument Sans and IBM Plex Mono, SIL Open Font License).
- Reports include how many actions actually ran.
- Forgot password: a one-time link, valid for 1 hour, that ends all sign-ins
- An approved action runs only from the workflow state the reviewer saw
- Forwarded visitor addresses are trusted only from private networks
- PostgreSQL Row-Level Security keeps organizations apart inside the database (migration 0022)
- Fixed: a request key used by one organization could collide with another's
- New sign-in, sign-up, organization setup and invitation pages, and a navy and cyan theme
- Sign in or register with Google or GitHub, once their keys are set
- Fixed: without Redis, live updates reached only one of an organization's open screens
- Organizations: anyone can create one (when `ALLOW_SIGNUP=true`), confirm it by email and invite
  people. Each sees only its own requests, agents, policies, users, reports and audit entries
- Database migration 0020 puts existing data into the first organization
- Closed requests read as a record: status, who decided, when, why and whether the action ran.
  A rejected or expired request no longer shows as finished in green
- The track shows the decision under the gate, and a last step "Action" shows what happened
- When the action service cannot be reached, LangGate retries with growing waits, then keeps the
  request in a dead-letter state for an admin
- Unknown outcomes can be confirmed by asking the action service
- Agent keys can expire and be limited to named tools
- MFA and sign-in keys can be changed without locking people out; old plain values are encrypted
- Secrets can be read from files; rate limiting can be set to fail closed
- Approval queue with live updates, claims, time limits and filters
- Every execution attempt is kept; approved and done are shown separately
- Automatic retries only when no connection could be made; server errors now go to a person
- An agent can safely repeat its result report
- Emergency stop for all approvals and actions
- CI: secret scan, image scan and SBOM; SECURITY.md and CONTRIBUTING.md
- Schema-built review forms with nested values, lists and dates
- Guardrails, approval by role, second-person rule
- Hash-chained audit log, time travel, alerts, single sign-on
- Docker Compose, Kubernetes chart, production safety checks
- Sign-in limit per account, so faked client addresses cannot bypass it
- An action service reply without a reference is no longer treated as success
- A reused Idempotency-Key is refused unless it repeats the same decision
- A request cannot be reopened twice at the same moment
- Escalation alerts, a Reports screen and two-step login
- Daily backup container, optional Prometheus and Alertmanager
- CI builds and tests the Docker setup
- Hardening: a code is needed to turn off two-step login, its keys can be encrypted (MFA_KEY),
  single sign-on is tied to the provider's ID, agents have a lowest risk level, a server keeps
  and checks its claim on a running action, and reports count only our own refunds
- An unsure AI answer is refused instead of becoming a refund
- Decision, audit record and execution job are saved together before anything runs
- UNKNOWN status when nobody confirmed an action; admins mark it done, not done, or retry
- One refund and one replacement per order (ALLOW_REPEAT_ACTIONS=true allows more)
- Sign-ins end after 12 hours; 12 character passwords for every account in production
- API docs and demo buttons are off in production; live updates stop for disabled users
- CI tests races on a real PostgreSQL
- Exact versions for direct Python dependencies
- Money limited to 2 decimals, compared exactly, and also sent to the service in paise
- Refresh tokens change on every use; reuse of an old one ends the sign-in
- Policy history, with the version recorded on each decision
- Alerts are stored and retried, so a restart does not lose them
- Queue loads more than 200 pending requests
- Orders are looked up before queueing and again at approval; over-paid refunds are refused
- Other agents can send actions for approval with their own keys (Agents screen, SDK client)
- The database enforces valid states and references; bandit, Dependabot, alert rules and accessibility tests
- Automated restore test, and tools/test_restore.ps1
- New console design with a gate timeline and a New request form; demo buttons removed
- Service visits accept any customer email domain
