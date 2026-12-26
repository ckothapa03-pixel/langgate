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
