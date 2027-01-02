import asyncio
import json
import uuid

import httpx
import pytest

from app import actions, llm
from test_api import ADMIN, APPROVER, client, decide, start  # noqa: F401  (fixture)


@pytest.mark.parametrize("reply", [b"{}", b"<html>ok</html>", b'{"reference": null}', b"[]"])
def test_success_without_a_reference_is_not_success(monkeypatch, reply):
    monkeypatch.setenv("ACTION_URL", "http://service")
    transport = httpx.MockTransport(lambda request: httpx.Response(200, content=reply))
    with pytest.raises(actions.ActionError):
        actions.execute("issue_refund", {}, "key", transport)


def test_unsure_model_does_not_become_a_refund(monkeypatch):
    async def unsure(complaint):
        return json.dumps({"action": None, "order_id": "CSO-1", "refund_amount": 500,
                           "reason": "unclear"})
    monkeypatch.setattr(llm, "call_model", unsure)
    with pytest.raises(Exception) as error:
        asyncio.run(llm.propose_from_complaint("I paid 500 for CSO-1", "thread"))
    assert error.value.status_code == 422


def test_idempotency_key_only_replays_the_same_decision(client):  # noqa: F811
    first, second = start(client), start(client)
    key = str(uuid.uuid4())
    assert decide(client, first, "APPROVE", key=key).status_code == 200

    again = decide(client, first, "APPROVE", key=key).json()
    assert again["replayed"] and again["result_message"] == "Refunded INR 400.00 (simulated, nothing was sent)"
    assert decide(client, first, "APPROVE", key=key, headers=ADMIN).status_code == 409
    assert decide(client, first, "REJECT", key=key, reason="no").status_code == 409
    assert decide(client, second, "APPROVE", key=key).status_code == 409
    assert decide(client, second, "APPROVE").status_code == 200  # left untouched


def test_two_admins_cannot_reopen_at_once(client):  # noqa: F811
    rid = start(client)
    decide(client, rid, "REJECT", reason="wrong")
    thread = client.get(f"/api/v1/requests/{rid}", headers=APPROVER).json()["thread_id"]
    history = client.get(f"/api/v1/threads/{thread}/history", headers=ADMIN).json()
    checkpoint = next(h["checkpoint_id"] for h in history if h["rewindable"])

    async def both():
        transport = httpx.ASGITransport(app=client.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            return await asyncio.gather(*(c.post(
                f"/api/v1/threads/{thread}/rewind", headers=ADMIN,
                json={"checkpoint_id": checkpoint, "reason": "again"}) for _ in range(2)))

    assert sorted(r.status_code for r in client.portal.call(both)) == [201, 409]
    pending = client.get("/api/v1/requests?state=open", headers=APPROVER).json()
    assert len(pending) == 1
