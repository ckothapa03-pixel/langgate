# Roadmap

Every item from the production-grade roadmap. A box is ticked only when the code is here and has
a test or a CI check. "Partly" says what is still missing. Ticking every box would still not
prove it is production ready: see the release conditions at the end.

## Order of work
1. Tenant isolation and execution correctness
2. Accounts: password reset, sessions, MFA for social sign-in
3. Organization management, employees, roles and workspaces
4. Per-organization AI providers, integrations and tool registry
5. Approval workflows and policy engine
6. SDKs, web experience, observability, infrastructure, v1.0 release

## Found in the review of Dec 30, 2026
- [x] A request key was unique across all organizations, so two could collide (fixed, 0022)
- [x] Nothing runs unless the workflow still waits at the approved checkpoint with the approved
      action
- [x] Forwarded client addresses are only trusted from private networks (`FORWARDED_ALLOW_IPS`)
- [ ] The first execution try runs inside the web request, not in a worker
- [ ] LangGraph checkpoint tables have no Row-Level Security
- [ ] The audit hash chain and the Redis channel are shared by all organizations (reads are filtered)
- [ ] Google and GitHub sign-in have only been tested with stand-ins

## 1. Execution reliability (P0)
- [x] Fencing: only the server that holds a job can save its result
- [ ] Failed settlement handling. Partly: the recovery sweep repairs it; no fault-injection test
- [x] Durable attempt history
- [x] Execution tied to the exact approved checkpoint
- [ ] Persistent downstream idempotency. Partly: one key per case is sent; your service must keep it
- [x] Automatic external reconciliation (needs the status endpoint in your service)
- [ ] Background workers. Partly: retries run in the background; the first try runs in the request
- [x] Retry with exponential backoff, only when nothing was sent
- [x] Dead-letter state after the last try
- [ ] Transactional outbox. Partly: the job is saved with the decision; events are not
- [x] Separate approval and execution status
- [x] Repeat-safe reports from external agents

## 2. Security (P0)
- [x] Encrypt MFA secrets saved as plain text
- [x] Key rotation for MFA and sign-in keys
- [ ] Mandatory MFA for privileged users. Partly: `REQUIRE_MFA` exists and is off by default
- [ ] Step-up sign-in for sensitive admin actions
- [ ] SSO identity and issuer hardening. Partly: bound to issuer and subject
- [x] Trusted reverse proxy configuration (default: private networks; narrow it for your setup)
- [x] Rate limiting that can fail closed
- [ ] API key expiry and scopes. Partly: agent keys have expiry and allowed tools
- [ ] Secret manager integration. Partly: secrets can be read from mounted files
- [ ] Log masking. Partly: pattern based, so names and addresses are not caught
- [ ] Audit integrity protected outside the database
- [x] Container vulnerability scanning
- [x] Secret scanning
- [x] SBOM
- [ ] Recovery for social sign-in users, and MFA for them
- [ ] Protected attachments, granular API key permissions, written threat model
- [ ] Signed images and releases, independent security validation

## 3. AI governance (P1)
- [ ] Agent registry. Partly: agent keys with a lowest risk level and allowed tools
- [ ] Tool registry
- [ ] Server-enforced tool schemas
- [ ] Tool permissions. Partly: allowed tool names per agent
- [ ] Policy-based authorization. Partly: rules per tool
- [ ] Independent risk classification
- [ ] Prompt injection detection and tests
- [ ] PII detection and redaction. Partly: patterns, plus your own hook
- [ ] Action restrictions. Partly
- [ ] Financial limits. Partly: guardrail rules and role limits per tool
- [ ] Agent budgets
- [ ] Token and cost tracking
- [x] Kill switch
- [ ] Auto-approve low risk
- [ ] Mandatory human for high risk. Partly: today a person decides everything
- [ ] Policy dry run
- [ ] LLM fallback
- [ ] Evaluation framework. Partly
- [ ] AI providers: Gemini, OpenAI, Anthropic, Azure OpenAI, Bedrock, Groq, Mistral, Ollama, custom
- [ ] Encrypted provider credentials per organization, model discovery, defaults, timeouts, budgets
- [ ] Tools with input and output schemas, roles, agents, retries, timeouts, versions, history
- [ ] Templates for common business actions (returns, cancellations, subscriptions, deployments, ...)
- [ ] Circuit breakers, ambiguous-request rejection, policy import, export, rollback and simulation
- [ ] Policy scope by agent, workspace and department; conflict resolution; violation monitoring
- [ ] Agent owners, categories, versions, connection tests, rate limits, sandboxes, analytics

## 4. Approval workflows (P1)
- [ ] Multi-stage
- [ ] Sequential
- [ ] Parallel
- [ ] Quorum
- [ ] Conditional routing. Partly: by role and amount
- [ ] Department routing
- [ ] Delegation
- [ ] Escalation reassignment. Partly: escalation alerts, no reassignment
- [x] Expiration
- [ ] Recurring rules
- [ ] Templates
- [ ] Reviewer availability
- [ ] Workflow versioning. Partly: policy versions
- [ ] Visual builder
- [ ] Reviewer assignment, withdrawal, resubmission, comments, attachments, ask for information
- [ ] Scheduled execution

## 5. Multi-tenancy (P1, for a shared hosted service)
- [x] Organizations: sign up with email confirmation, any number of them
- [ ] Workspaces
- [ ] Teams
- [ ] Organization roles. Partly: the five existing roles, per organization
- [ ] Tenant isolation. Partly: application filter plus PostgreSQL Row-Level Security on every
      tenant table; not yet independently reviewed; checkpoints are not covered
- [ ] Agents, policies and audit per tenant. Partly: agents, policies and audit views are separate;
      the audit hash chain is one for the installation
- [ ] Limits
- [ ] Invitations. Partly: invite and accept; no resend or revoke screen
- [ ] Retention
- [ ] Export and deletion
- [ ] Cross-tenant tests. Partly: `backend/tests/test_tenants.py`

### Accounts and onboarding (requirements of Dec 29, 2026)
Keep sign-up closed on a public server until an independent isolation review is done.

- [x] Sign in, create an organization, confirm the email address
- [x] Confirm password, accept terms (link your own with `TERMS_URL` and `PRIVACY_URL`)
- [x] Invitations by email; sign-up can be switched off
- [x] Forgot and reset password (two-step login stays on)
- [x] Continue with Google and GitHub (needs your OAuth keys; not yet tried against the real services)
- [ ] Single sign-on per organization (today: one for the installation)
- [ ] Remember me, list of sessions and devices
- [ ] Isolated demo without signing in
- [x] Organization setup: name, slug, type, team size, one workspace name
- [ ] Onboarding steps after creating: more workspaces, integrations, agents, tools, policies, employees
- [ ] Roles: platform super admin, owner, developer, manager, viewer
- [ ] Organization settings: name, logo, time zone, departments
- [ ] AI providers per organization: own keys, models, fallbacks, budgets, connection test
- [ ] Integrations per organization: APIs, MCP servers, webhooks, custom tools, SDK code,
      health checks, sandbox
- [ ] Refund, replacement, visit and AI requests for every organization (today: the first one only)
- [ ] Email, Slack and Teams alerts per organization (today: the first one only)
- [ ] Employees: resend or revoke invitations, remove, transfer ownership, delegation
- [ ] Profile: picture, language, time zone, notification choices
- [ ] Usage and limits; retention, export, backup and deletion per organization
- [x] PostgreSQL Row-Level Security, with a role that cannot bypass it

## 6. SDKs and integrations (P2)
- [ ] Python SDK improvements (sync and async, typed responses, errors, timeouts)
- [ ] TypeScript SDK
- [ ] LangChain adapter
- [ ] LangGraph package
- [ ] OpenAI Agents, CrewAI and AutoGen adapters
- [ ] MCP gateway
- [ ] Versioned API docs. Partly: `docs/openapi.json`
- [x] Signed webhooks with retries
- [ ] CLI
- [ ] PyPI and npm packages
- [ ] Examples, API playground, mock environment. Partly: one example agent and stand-in service
- [ ] Integration onboarding, connection tests, health, history, templates, SSRF protection
- [ ] n8n adapter; JavaScript SDK

## 7. Web app (P2)
- [ ] Landing page
- [ ] Read-only visitor view
- [ ] Organization switcher
- [ ] Agent onboarding steps
- [ ] Policy builder. Partly: policy screen
- [ ] Workflow builder
- [ ] Global search. Partly: queue search
- [ ] Dashboard customization
- [x] Live notifications
- [ ] Execution timeline. Partly: attempt list and history
- [ ] Agent health
- [ ] Cost dashboard
- [ ] CSV and PDF export. Partly: CSV
- [ ] Accessibility testing. Partly: automated checks on some screens
- [ ] Responsive layout check
- [ ] Loading, empty and error states. Partly
- [ ] Feature showcase, integration catalog, developer docs, demo, privacy, terms, contact, status
- [ ] Role dashboards, my requests, my approvals, saved filters, activity, notification center
- [ ] Notification templates, preferences, reminders, delivery history; Slack per organization
- [ ] Reports by workspace, agent and tool; date ranges; PDF, Excel and scheduled exports

## 8. Observability (P1)
- [ ] OpenTelemetry. Partly: traces for the workflow
- [ ] Structured logging. Partly: `LOG_FORMAT`
- [ ] Per-agent metrics
- [ ] LLM latency and tokens
- [ ] Approval latency. Partly: reports
- [ ] Queue, policy and database connection metrics
- [ ] Uptime dashboard and Grafana
- [ ] Configurable service targets
- [ ] Alert delivery check. Partly: CI checks that alert rules load
- [ ] Incident tools
- [ ] Reporting accuracy and speed

## 9. Infrastructure and recovery (P1)
- [ ] Check on a real Kubernetes cluster
- [ ] Autoscaling, disruption budget, network policies
- [ ] Migration job and rollback
- [ ] Graceful shutdown. Partly
- [x] Health probes
- [ ] Rolling deploys. Partly: not tested
- [ ] Encrypted off-site backups. Partly: daily local dumps
- [ ] Point-in-time recovery
- [ ] Restore tests. Partly: test and script exist
- [ ] Recovery document and high availability setup
- [x] Production settings and secrets are checked at start

## 10. Testing (P0)
- [x] Unit, integration, browser and migration tests
- [ ] Concurrency. Partly
- [ ] Load and stress. Partly: `tools/speed_test.py`
- [ ] Chaos
- [ ] Security testing. Partly: scans and tests, no penetration test
- [ ] Tenant isolation. Partly: API tests and one browser test
- [ ] AI attack tests
- [ ] Disaster recovery drill
- [ ] Long running
- [ ] SDK contract tests

## 11. Release (P2)
- [x] MIT license, CONTRIBUTING, SECURITY, changelog
- [ ] Version numbers and GitHub releases
- [ ] Code of conduct, issue and pull request templates
- [ ] Docs website, tutorials, deployment and troubleshooting guides. Partly: `docs/`
- [ ] Threat model
- [ ] Benchmarks

## Release conditions
- [ ] Correct under duplicate requests and worker failures, shown under load
- [ ] Independent security review
- [ ] Deployment, restore and alerting shown to work in an environment like the real one
- [ ] Performance limits measured
- [ ] Installation from the guides checked by someone else

## 12. Ideas to research before claiming anything new
- [ ] Approval impact simulation, cross-agent conflicts and duplicates, intent-bound authorization
- [ ] Verifiable approval evidence, compensation workflows, portable governance contracts
