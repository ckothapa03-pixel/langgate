# Operations

## Before going live
- [ ] `APP_ENV=production` starts without errors.
- [ ] HTTPS with a real certificate.
- [ ] Real payment or shipping service, and it rejects a repeated `Idempotency-Key`.
- [ ] `ORDER_SERVICE_URL` points at your real order system.
- [ ] Each agent has its own key, and unused keys are disabled.
- [ ] Monitoring running, and `deploy/alertmanager.yml` sends alerts to a person.
- [ ] Approvers and admins use two-step login (`REQUIRE_MFA=true`, or at your SSO provider).
- [ ] Backups scheduled, copied off the machine, and one restore tried.
- [ ] Second person rule confirmed with two real users.
- [ ] Data owner has approved sending complaint text to the model provider.
- [ ] Security review by someone who did not build it.

## Organizations
- Leave `ALLOW_SIGNUP` unset on a public server (see `ROADMAP.md`, section 5).
- `APP_URL` must be the address people open, or emailed links will not work.
- "Continue with Google": create an OAuth client (type: web application) in Google Cloud Console and
  set `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET`. Authorized redirect URI:
  `<APP_URL>/api/v1/auth/social/google/callback`
- "Continue with GitHub": create an OAuth app in GitHub, Settings, Developer settings, and set
  `GITHUB_CLIENT_ID` and `GITHUB_CLIENT_SECRET`. Callback URL:
  `<APP_URL>/api/v1/auth/social/github/callback`
- Put these values in `deploy/.env`. Never commit that file.
- Back up before upgrading: migrations 0020 and 0021 add organizations and their details.

## Row-Level Security
On PostgreSQL the database only shows a transaction the rows of the organization it names. If the
application connects as a superuser (the Compose default), it creates the role `langgate_app` and
steps down to it for every transaction. A superuser is needed, or a user with CREATEROLE if it can
bypass Row-Level Security.

- Looking at data by hand with a user that is not a superuser shows nothing until you run
  `SET app.org = '*';`.
- Backups made as such a user need `PGOPTIONS="-c app.org=*" pg_dump --enable-row-security`.
- Dumps and restores use `--no-privileges`; the grants are made again when the API starts.

## Visitor addresses
The sign-in limit counts by address. The API believes a forwarded address only from the networks in
`FORWARDED_ALLOW_IPS` (default: private ones). Set it to your proxy's network if yours differs.

## Watch
| Sign | Meaning | Do |
| --- | --- | --- |
| `/ready` fails | Database unreachable | Check PostgreSQL |
| `langgate_queue_depth` keeps rising | Reviewers are behind | Add reviewers |
| `langgate_sla_breaches_total` rises | Requests are expiring | Check staffing and alerts |
| A request is `FAILED` | The action was refused, so it did not run | Read the reason in the audit log |
| A request is `UNKNOWN` | The action may or may not have run | Check the payment system, then resolve it (below) |
| Hash chain check fails | Someone changed the audit table | Keep the database as it is and investigate |

## Kubernetes
```
kubectl create secret generic langgate-secrets --from-env-file=production.env
helm install langgate deploy/helm/langgate --set ingress.enabled=true
```
Keep `production.env` out of Git. Behind an ingress, the audit log records the ingress address
unless nginx is told to trust it (see `deploy/nginx.https.conf`).

## Outcomes
Approved is not the same as done. The action column says what is known:

| Shown | Meaning | Counts as executed |
|---|---|---|
| Confirmed by the action service | Your service answered with a reference | Yes |
| Agent reported success | The agent said so; LangGate did not check | Yes |
| Marked done by an admin | A person checked and recorded a reference | Yes |
| Done, source not recorded | Finished before this was recorded | Yes |
| Approved, waiting for the agent | The agent has not reported yet | No |
| Simulated: nothing was sent | No `ACTION_URL` was set | No |
| Not confirmed | It may or may not have happened. A person has to check | No |
| Gave up | Nothing was sent after every try. A person has to decide | No |

Set `ACTION_URL` before using LangGate for real actions. Without it every built-in action is
simulated. A reference is what the sender typed or returned; LangGate does not verify it.

An agent should act only when `may_execute` is true, and should save its own intent before acting.
LangGate cannot stop an agent that already holds the arguments from running them twice.

## Unknown outcomes
A request is UNKNOWN when the action may or may not have happened: the service did not
answer, answered without a reference, or the server stopped part way. It is never repeated
on its own. An admin checks the payment or shipping service, then chooses one of:
- **It was done**: record the transaction reference.
- **It was not done**: the request becomes FAILED and the order is free again.
- **Try again safely**: sends the same Idempotency-Key. Use only if your service ignores
  keys it has already handled.

## Interrupted submissions
An agent's action is reserved before it is built. If building fails, the agent can send the same
thing again at once. After a crash the reservation is held for 60 seconds, then a retry or the
background check finishes it. The background check stops after 5 tries (the agent's own tries count
too), and does nothing while the emergency stop is on or the agent is stopped, disabled or expired.
A retry by the agent still works after 5 tries.

An `external_id` stays tied to what was first sent with it, even if that first try failed.

Webhooks may arrive more than once. A `REQUEST_CREATED` alert carries `event_id`, so a receiver
can ignore a repeat.

## Time limits
A request is "due soon" in the last quarter of its limit, at most 15 minutes. The queue filter,
reports and the live warning use that same rule. The check runs every 30 seconds, so a limit set
under 2 minutes can pass its warning window between two checks.

## Going back to an older version
Older code does not start on a newer database. Downgrade the database first, while the newer image
is still built, then switch the code. Name the database version the older code expects: `0025` for
the step before outcome sources, `0024` for
the step before time limit warnings, `0023` for the step before interrupted submissions.

```
docker compose -f deploy/docker-compose.yml stop api
docker compose -f deploy/docker-compose.yml run --rm --no-deps api python -c "from alembic import command; from alembic.config import Config; c = Config(); c.set_main_option('script_location', 'app/migrations'); command.downgrade(c, '0025')"
```

Requests and audit records are kept. Going to `0025` drops only who reported each outcome, which is
filled in again from the audit log on the next upgrade. Rows simulated in the meantime keep the
status `SIMULATED`, which older screens show as that word. Going to `0024` also drops the record of announced warnings.
Going to `0023` also drops fingerprints and unfinished submissions, so an agent sending an
unfinished one again is treated as new. Back up first.

## Emergency stop
An admin turns it on from the **Agents** screen, with a reason. While it is on:
- nothing can be approved (rejecting still works), and no action is run or retried
- agents cannot send new actions, and their approved ones read as `STOPPED` with no values
- time limits keep running, so waiting requests can expire (they never run)

It cannot recall a call already sent, or values an agent has already collected.

## Approved is not done
Each request shows the state of the action itself: Not run, Running, Waiting for the agent to do
it, Done, Failed or Not confirmed. An agent reports with `done()`; sending the same report again
is safe, and a different one is refused.

## One action per order
An order can have one approved refund and one approved replacement. For partial refunds,
set `ALLOW_REPEAT_ACTIONS=true` and enforce the refundable balance in your payment service.

## Alerts
Alerts are stored in the database until delivered, with up to 8 tries over about 20
minutes. A receiver can see the same alert twice, so treat `request_id` and `event` as its key.
After the last try an error is logged.

## Backups
The `backup` container dumps the database daily into `backups/`, keeping 14 days
(`BACKUP_KEEP_DAYS`). It shows as unhealthy in `docker compose ps` when the newest dump is
older than 26 hours. Nothing copies the dumps off the machine; arrange that yourself.
Restore with `tools/restore.ps1`. On Linux the files belong to root.

A dump holds everything, including password hashes, so protect it like the database itself.
Two-step login keys are encrypted when `MFA_KEY` is set (required in production). Keep that
key somewhere safe and apart from the backups; without it, only recovery codes work. The Kubernetes chart has no backup job.

## Lost phone or recovery codes
An admin chooses **Reset two-step** on the Users screen. If the only admin is locked out,
clear it in the database:
`UPDATE users SET totp_on=false, totp_secret=NULL, recovery_codes=NULL, totp_last_step=NULL WHERE username='admin';`

## Single sign-on identity
The first single sign-on links an account to the provider's permanent ID for that person.
If the provider account is recreated, an admin chooses **Unlink single sign-on** on the Users
screen.

## Agent risk levels
Each agent has a lowest risk level (**HIGH** unless an admin changes it on the Agents screen).
An agent can rate an action higher, never lower.

## Refund requests to your service
`issue_refund` includes `refund_amount_minor`, the amount in paise as a whole number.
Use it for the payment.

## Retries and confirmation
- Automatic retries happen only when no connection could be made, so nothing was sent. The waits
  are `EXEC_RETRY_SECONDS` (30), then double, up to `EXEC_MAX_ATTEMPTS` (5) tries in all. After
  that the request shows "Gave up: nothing was sent" until an admin decides.
- The emergency stop holds waiting retries. An admin can call one off from the queue.
- With `ACTION_STATUS_CHECK=true`, LangGate asks `GET ACTION_URL/status/<Idempotency-Key>` about
  unconfirmed actions. Sign check: the same headers, signed over the path. Answer
  `{"state": "DONE", "reference": "..."}` only if it really ran. Any other answer leaves it to a
  person.

## Keys and secrets
- **Change MFA_KEY:** put the new key in `MFA_KEY`, the old one in `MFA_KEY_OLD`, restart, then
  remove `MFA_KEY_OLD`. Restart all API copies together.
- **Change JWT_SECRET_KEY:** the same with `JWT_SECRET_KEY_OLD`. Remove it after 12 hours.
- **From a secret manager:** set `NAME_FILE` to a mounted file in place of `NAME`, for example
  `ACTION_SECRET_FILE=/run/secrets/action`.
- `RATE_LIMIT_FAIL_CLOSED=true` refuses sign-ins while Redis is down, instead of allowing them.
