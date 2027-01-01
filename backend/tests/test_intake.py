"""M0.1: the complaint reader proposes nothing unless the action and the order are unambiguous."""
import json
import logging

import httpx
import pytest
from app import llm, ratelimit, tenant
from app.db import AuditLog, ExecutionJob, HITLRequest
from sqlalchemy import func, select
from test_api import APPROVER, client  # noqa: F401  (client is a fixture)

URL = "/api/v1/workflows/warranty_refund_v1/from-complaint"
TEXT = "Order CSO-123: the battery failed, please refund Rs 100."
REFUND = {"action": "refund", "order_id": "CSO-123", "refund_amount": 100, "reason": "Failed."}


@pytest.fixture(autouse=True)
def no_ai_limit(monkeypatch):
    """Every case signs in as the same approver, so the per-user AI limit is raised."""
    monkeypatch.setenv("AI_REQUESTS_PER_10_MINUTES", "1000")
    monkeypatch.setattr(ratelimit, "_used", {})  # leave nothing behind for other tests


def answers(monkeypatch, reply):
    async def call_model(complaint):
        return reply if isinstance(reply, str) else json.dumps(reply)
    monkeypatch.setattr(llm, "call_model", call_model)


def rows(client):  # noqa: F811
    """Everything a proposal would leave behind."""
    async def count():
        with tenant.use(tenant.DEFAULT):
            async with client.app.state.sessions() as db:
                return [await db.scalar(select(func.count()).select_from(table))
                        for table in (HITLRequest, ExecutionJob, AuditLog)]
    return client.portal.call(count)


def send(client, text):  # noqa: F811
    return client.post(URL, headers=APPROVER, json={"complaint": text})


def refused(client, text):  # noqa: F811
    before = rows(client)
    response = send(client, text)
    assert response.status_code == 422, response.text
    assert rows(client) == before == [0, 0, 0]
    return response.json()["detail"]


def without(key):
    return {k: v for k, v in REFUND.items() if k != key}


@pytest.mark.parametrize("reply", [
    without("action"),
    {**REFUND, "action": None},
    {**REFUND, "action": "cancel"},
    {**REFUND, "part_name": "battery"},
    {**REFUND, "quantity": 2},
    {"action": "replacement", "order_id": "CSO-123", "part_name": "battery",
     "refund_amount": 100, "reason": "Failed."},
    without("refund_amount"),
    without("order_id"),
], ids=["no action", "null action", "unknown action", "refund with a part",
        "refund with a quantity", "replacement with an amount", "no amount", "no order"])
def test_an_unclear_reply_creates_nothing(client, monkeypatch, reply):  # noqa: F811
    answers(monkeypatch, reply)
    refused(client, TEXT)


@pytest.mark.parametrize("order, text", [
    ("CSO-12", TEXT),                                    # start of a longer number
    ("SO-123", TEXT),                                    # end of a longer number
    ("123", TEXT),                                       # digits only
    ("CSO-123", "Order CSO-1234: refund Rs 100."),
    ("CSO-123", "Order CSO-123-9: refund Rs 100."),
    ("CSO-123", "Order XCSO-123: refund Rs 100."),
    ("CSO-123", "Order CSO 123: refund Rs 100."),        # not written as an order number
    ("battery", TEXT),                                   # an ordinary word
], ids=["prefix", "suffix", "digits", "longer", "extended", "glued", "spaced", "word"])
def test_part_of_an_order_number_is_refused(client, monkeypatch, order, text):  # noqa: F811
    answers(monkeypatch, {**REFUND, "order_id": order})
    assert "not in the complaint" in refused(client, text)


@pytest.mark.parametrize("order, text", [
    ("CSO-123", "Orders CSO-123 and CSO-456 failed, refund Rs 100."),
    ("CSO-456", "Orders CSO-123, CSO-456: refund Rs 100."),
    ("10023", "Orders 10023 and 10087 failed, refund Rs 100."),
])
def test_two_order_numbers_are_refused(client, monkeypatch, order, text):  # noqa: F811
    answers(monkeypatch, {**REFUND, "order_id": order})
    assert "more than one order number" in refused(client, text)


@pytest.mark.parametrize("order, text, stored", [
    ("CSO-123", TEXT, "CSO-123"),
    ("cso-123", TEXT, "CSO-123"),                        # the complaint's spelling is kept
    ("CSO-123", "My order (CSO-123). Refund Rs 100. Again: cso-123.", "CSO-123"),
    ("CSO-123", "Order no.CSO-123 - refund Rs.100 for model 15, bought 2 days ago", "CSO-123"),
    ("CSO-123", "Order CSO\u2013123 ka battery kharab hai, 100 rupaye wapas chahiye.", "CSO-123"),
    ("10023", "Order 10023: refund Rs 100 please.", "10023"),
], ids=["plain", "other case", "repeated", "punctuation", "long dash", "digits only"])
def test_a_clear_complaint_still_waits_for_a_person(client, monkeypatch, order, text, stored):  # noqa: F811
    answers(monkeypatch, {**REFUND, "order_id": order})
    response = send(client, text)
    assert response.status_code == 201, response.text
    row = client.get(f"/api/v1/requests/{response.json()['request_id']}", headers=APPROVER).json()
    assert row["status"] == "PENDING" and row["proposed_args"]["order_id"] == stored
    assert rows(client)[1] == 0  # nothing is queued to run before a person approves


@pytest.mark.parametrize("status, body", [
    (200, "<html>Asha Rao, 12 Lake Road, SECRET-MARKER</html>"),
    (200, '{"choices": "SECRET-MARKER"}'),
    (200, '{"choices": [{"finish_reason": "content_filter: SECRET-MARKER"}]}'),
    (400, "SECRET-MARKER"),
], ids=["not JSON", "wrong shape", "blocked", "error status"])
def test_the_provider_reply_is_never_logged(client, monkeypatch, caplog, status, body):  # noqa: F811
    real = httpx.AsyncClient
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    transport = httpx.MockTransport(lambda request: httpx.Response(status, text=body))
    monkeypatch.setattr(llm.httpx, "AsyncClient", lambda **kw: real(transport=transport, **kw))
    caplog.set_level(logging.DEBUG, logger="app.llm")
    response = send(client, TEXT)
    assert response.status_code == 502, response.text
    assert "SECRET-MARKER" not in caplog.text + response.text
    assert rows(client) == [0, 0, 0]
