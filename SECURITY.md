# Security

## Reporting a problem
Please do not open a public issue. Use **Security > Report a vulnerability** on the GitHub
repository, which only the maintainer can read. Say what you did, what happened and what you
expected. Use made-up data only, and never send passwords, keys or customer details.

## Supported version
Only the latest code on `main`.

## What is checked on every change
Tests, dependency audits, a code security check, a secret scan of the whole history, and a scan
of the Docker images. A list of what is inside each image (SBOM) is kept with each run.

## Known limits
- No independent security review has been done yet.
- The emergency stop cannot recall a call already sent, or values an agent has already collected.
- See the [operations checklist](docs/OPERATIONS.md) before real use.
