# Operations

## Before going live
- [ ] `APP_ENV=production` starts without errors.
- [ ] HTTPS with a real certificate.
- [ ] Real payment or shipping service, and it rejects a repeated `Idempotency-Key`.
- [ ] Backups scheduled, copied off the machine, and one restore tried.
- [ ] Second person rule confirmed with two real users.
- [ ] Data owner has approved sending complaint text to the model provider.
- [ ] Security review by someone who did not build it.

## Watch
| Sign | Meaning | Do |
| --- | --- | --- |
| `/ready` fails | Database unreachable | Check PostgreSQL |
| `langgate_queue_depth` keeps rising | Reviewers are behind | Add reviewers |
| `langgate_sla_breaches_total` rises | Requests are expiring | Check staffing and alerts |
| A request is `FAILED` | The action was refused or not confirmed | Check the payment system before doing anything by hand |
| Hash chain check fails | Someone changed the audit table | Keep the database as it is and investigate |

## Kubernetes
```
kubectl create secret generic langgate-secrets --from-env-file=production.env
helm install langgate deploy/helm/langgate --set ingress.enabled=true
```
Keep `production.env` out of Git. Behind an ingress, the audit log records the ingress address
unless nginx is told to trust it (see `deploy/nginx.https.conf`).
