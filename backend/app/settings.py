"""Safety checks for real deployments. They apply when APP_ENV=production."""
import asyncio
import os

from sqlalchemy import select

from . import auth, tenant
from .db import Account

PUBLIC_PASSWORD = "langgate-dev"  # printed in the README, so it is not a secret
MIN_PASSWORD = 12


def production() -> bool:
    return os.getenv("APP_ENV", "").strip().lower() == "production"


def second_person_required() -> bool:
    """Whether whoever created a request is barred from approving it."""
    value = os.getenv("REQUIRE_SECOND_PERSON", "").strip().lower()
    return value == "true" if value else production()


def mfa_required() -> bool:
    """Approvers and admins must use two-step login."""
    return os.getenv("REQUIRE_MFA", "").strip().lower() == "true"


def cors_origins() -> list[str]:
    origins = [o.strip().rstrip("/") for o in os.getenv("CORS_ORIGINS", "").split(",") if o.strip()]
    if "*" in origins:
        raise RuntimeError("CORS_ORIGINS must list exact addresses, not *")
    return origins


def _stop(problems: list[str]):
    if problems:
        raise RuntimeError("Not safe to start in production:\n- " + "\n- ".join(problems))


def check_environment():
    # A single sign-on user has no LangGate password to set it up with.
    if mfa_required() and os.getenv("OIDC_ISSUER"):
        raise RuntimeError("Use REQUIRE_MFA or single sign-on, not both. "
                           "With single sign-on, turn on two-step login at your provider.")
    if not production():
        return
    problems = []
    if len(os.getenv("JWT_SECRET_KEY", "")) < 32:
        problems.append("Set JWT_SECRET_KEY to at least 32 random characters.")
    if len(os.getenv("MFA_KEY", "")) < 32:
        problems.append("Set MFA_KEY to at least 32 random characters.")
    if os.getenv("COOKIE_SECURE") != "true":
        problems.append("Set COOKIE_SECURE=true and serve the app over HTTPS.")
    url = os.getenv("DATABASE_URL", "")
    if not url:
        problems.append("Set DATABASE_URL to a PostgreSQL database.")
    elif "langgate_pass" in url:
        problems.append("Change the database password (POSTGRES_PASSWORD).")
    if os.getenv("WEBHOOK_SECRET") == "local-webhook-secret":
        problems.append("Change WEBHOOK_SECRET from the public default.")
    action_url = os.getenv("ACTION_URL", "")
    if not action_url or action_url == "http://actions:9100":
        problems.append("Set ACTION_URL to your real payment and shipping service.")
    if os.getenv("ORDER_SERVICE_URL", "") in ("", "http://actions:9100"):
        problems.append("Set ORDER_SERVICE_URL to your real order system.")
    secret = os.getenv("ACTION_SECRET", "")
    if len(secret) < 32 or secret == "local-action-secret":
        problems.append("Set ACTION_SECRET to at least 32 random characters.")
    _stop(problems)


async def prepare_accounts(sessions):
    """Development gets starter users. Production gets one admin and no public passwords."""
    if not production():
        await auth.seed_starter_users(sessions)
        return
    async with sessions() as db:
        with tenant.system():
            rows = (await db.scalars(select(Account))).all()
        if not rows:
            password = os.getenv("ADMIN_PASSWORD", "")
            if len(password) < MIN_PASSWORD or password == PUBLIC_PASSWORD:
                _stop([f"Set ADMIN_PASSWORD ({MIN_PASSWORD}+ characters) to create the first admin."])
            db.add(Account(username="admin", role="ADMIN", **auth.password_fields(password)))
            await db.commit()
            return
    weak = [row.username for row in rows if row.active
            and await asyncio.to_thread(auth.password_matches, PUBLIC_PASSWORD, row)]
    _stop([f"These accounts still use the public starter password: {', '.join(sorted(weak))}."]
          if weak else [])
