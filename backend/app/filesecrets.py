"""Reads secrets from files, so they need not be typed into environment variables.

For NAME_FILE=/run/secrets/x, the file's content becomes NAME. This is how Docker secrets,
Kubernetes secrets and the secret managers of the cloud providers hand values to a program.
"""
import os
from pathlib import Path

NAMES = ("DATABASE_URL", "REDIS_URL", "JWT_SECRET_KEY", "JWT_SECRET_KEY_OLD", "MFA_KEY",
         "MFA_KEY_OLD", "ACTION_SECRET", "WEBHOOK_SECRET", "ADMIN_PASSWORD", "LLM_API_KEY",
         "OIDC_CLIENT_SECRET", "SMTP_PASSWORD", "TEAMS_WEBHOOK_URL")


def load():
    for name in NAMES:
        path = os.getenv(f"{name}_FILE")
        if not path:
            continue
        if os.getenv(name):
            raise RuntimeError(f"Set {name} or {name}_FILE, not both")
        value = Path(path).read_text(encoding="utf-8").strip()  # a missing file stops the start
        if not value:
            raise RuntimeError(f"{name}_FILE points to an empty file")
        os.environ[name] = value
