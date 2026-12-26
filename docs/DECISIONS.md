# Design decisions

| Decision | Why | Cost |
| --- | --- | --- |
| The model only proposes; a person approves | It can misread or be manipulated, and money is hard to get back | Every action waits for someone |
| Version column plus a single conditional update | Two reviewers cannot both win, with no locks held open | The loser gets a 409 and reloads |
| Audit record written before resuming | A crash never leaves an action with no record | A record can exist for an action that then failed |
| Recovery never re-runs an action | A crash may happen after the money moved | A person must check those cases |
| Same idempotency key per case | Retries cannot pay twice | The receiving service must honour it |
| Hash-chained audit log | Editing a row is detectable | It does not stop someone who can rewrite the whole table |
| Rules are data, never `eval` | Admins can change limits safely | Only the rule types in the code |
| SSO never creates accounts | A provider login alone grants nothing | An admin adds each user first |
| Server-sent events, not WebSocket | Updates only flow one way | One open connection per screen |
