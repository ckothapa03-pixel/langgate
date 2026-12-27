"""Checks a running LangGate: sign in, send one refund, approve it, check the audit log.

    python tools/smoke_test.py                          # against http://localhost:4200
    LANGGATE_URL=http://localhost:8000 python tools/smoke_test.py

It approves a real request, so use it only on a test setup with the stand-in services.
"""
import json
import os
import time
import urllib.error
import urllib.request
import uuid

URL = os.getenv("LANGGATE_URL", "http://localhost:4200").rstrip("/")
PASSWORD = os.getenv("STARTER_PASSWORD", "langgate-dev")


def call(path, body=None, token="", headers=None):
    request = urllib.request.Request(
        URL + "/api/v1" + path, data=None if body is None else json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}",
                 **(headers or {})})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        raise SystemExit(f"FAILED {path}: {exc.code} {exc.read().decode()}")


def sign_in(username):
    return call("/auth/login", {"username": username, "password": PASSWORD})["access_token"]


def wait_until_up(seconds=120):
    end = time.time() + seconds
    while True:
        try:
            # Any answer from the API, even "wrong password", means it is reachable.
            urllib.request.urlopen(urllib.request.Request(
                URL + "/api/v1/requests"), timeout=5)
        except urllib.error.HTTPError as exc:
            if exc.code == 401:
                return
        except OSError:
            pass
        if time.time() > end:
            raise SystemExit(f"FAILED: no answer from {URL}")
        time.sleep(2)


def main():
    wait_until_up()
    operator, approver, admin = (sign_in(name) for name in ("operator", "approver", "admin"))
    # The stand-in order service accepts any order starting with E2E-.
    order = f"E2E-SMOKE-{int(time.time())}"
    created = call("/workflows/warranty_refund_v1/runs",
                   {"order_id": order, "proposed_amount": 400}, operator)
    request_id = created["request_id"]
    version = call(f"/requests/{request_id}", token=approver)["version"]
    decided = call(f"/requests/{request_id}/decide", {"action": "APPROVE", "version": version},
                   approver, {"Idempotency-Key": str(uuid.uuid4())})
    assert decided["status"] == "APPROVED", decided
    assert "400" in decided["result_message"], decided
    assert call("/audit-logs/verify", token=admin)["valid"], "audit chain is broken"
    print(f"OK: {order} approved, {decided['result_message']}")


if __name__ == "__main__":
    main()
