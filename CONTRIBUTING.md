# Contributing

Open an issue first for anything bigger than a small fix.

## Set up and test
Follow "Run without Docker" in the README, then:

    cd backend && pytest -q          # API tests
    cd frontend && npm run build     # web app
    pytest e2e                       # browser tests, with the API and web app running

## Rules
- Add or update a test with every change in behaviour. Do not remove safety checks to make a
  test pass.
- A change to the database needs a migration in `backend/app/migrations/versions`.
- Never commit `deploy/.env`, keys or real customer data.
- Security problems go through [SECURITY.md](SECURITY.md), not an issue.
