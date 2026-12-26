# Changelog

## 1.0.0
- Approval queue with live updates, claims, time limits and filters
- Schema-built review forms with nested values, lists and dates
- Guardrails, approval by role, second-person rule
- Hash-chained audit log, time travel, alerts, single sign-on
- Docker Compose, Kubernetes chart, production safety checks
- Sign-in limit per account, so faked client addresses cannot bypass it
- An action service reply without a reference is no longer treated as success
- A reused Idempotency-Key is refused unless it repeats the same decision
- A request cannot be reopened twice at the same moment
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
- New console design with a gate timeline and a New request form; demo buttons removed
- Service visits accept any customer email domain
