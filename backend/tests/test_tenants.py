"""Organizations sign up on their own, and none can reach another's data."""
import re

import pytest
from sqlalchemy import select

from app import accounts, auth, events, tenant
from app.db import AgentKey, HITLRequest
from test_api import ADMIN, APPROVER, bearer, client, decide, start  # noqa: F401

PASSWORD = "a-long-enough-password"


@pytest.fixture(autouse=True)
def mail(monkeypatch):
    """Collect the links instead of sending them."""
    sent = []

    async def send_link(email, subject, path, token, lasts="24 hours"):
        sent.append((email, path, token))

    monkeypatch.setenv("ALLOW_SIGNUP", "true")
    monkeypatch.setattr(accounts, "send_link", send_link)
    auth._attempts.clear()  # sign-up limits are kept for the whole test run
    return sent


def sign_in(client, email, password=PASSWORD):  # noqa: F811
    r = client.post("/api/v1/auth/login", json={"username": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def setup(token, organization):
    return {"token": token, "organization": organization, "slug": organization.lower().replace(" ", "-"),
            "type": "Company", "team_size": "11-50", "workspace": "Production"}


def sign_up(client, mail, email, organization):  # noqa: F811
    body = {"full_name": "Owner", "email": email, "password": PASSWORD,
            "accept_terms": True}
    assert client.post("/api/v1/auth/signup", json=body).status_code == 202
    r = client.post("/api/v1/auth/verify", json=setup(mail[-1][2], organization))
    assert r.status_code == 201, r.text
    return sign_in(client, email)


def make_agent(client, admin, name="billing"):  # noqa: F811
    r = client.post("/api/v1/agents", headers=admin, json={"name": name})
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['key']}"}


def send(client, agent, external_id="order-1", amount=200):  # noqa: F811
    r = client.post("/api/v1/agent/actions", headers=agent, json={
        "external_id": external_id, "tool_name": "send_coupon", "summary": "Give a coupon",
        "args": {"amount": amount}, "editable_fields": ["amount"]})
    assert r.status_code == 201, r.text
    return r.json()["request_id"]


def test_nothing_is_created_until_the_email_is_confirmed(client, mail):  # noqa: F811
    body = {"full_name": "A", "email": "Owner@Acme.test", "password": PASSWORD,
            "accept_terms": True}
    assert client.post("/api/v1/auth/signup", json={**body, "accept_terms": False}).status_code == 422
    assert client.post("/api/v1/auth/signup", json={**body, "password": "short"}).status_code == 422
    assert client.post("/api/v1/auth/signup", json=body).status_code == 202
    login = {"username": "owner@acme.test", "password": PASSWORD}
    assert client.post("/api/v1/auth/login", json=login).status_code == 401
    token = mail[-1][2]
    assert client.post("/api/v1/auth/verify", json=setup("wrong", "Acme")).status_code == 400
    assert client.post("/api/v1/auth/verify", json=setup(token, "Acme")).status_code == 201
    assert client.post("/api/v1/auth/verify", json=setup(token, "Acme")).status_code == 400  # once only
    assert client.post("/api/v1/auth/login", json=login).status_code == 200
    # Signing up again answers the same way, and sends nothing.
    count = len(mail)
    assert client.post("/api/v1/auth/signup", json=body).status_code == 202 and len(mail) == count


def test_sign_up_is_closed_by_default(client, monkeypatch):  # noqa: F811
    monkeypatch.delenv("ALLOW_SIGNUP")
    assert client.get("/api/v1/auth/signup").json()["enabled"] is False
    assert client.post("/api/v1/auth/signup", json={
        "full_name": "A", "email": "a@b.test", "password": PASSWORD,
        "accept_terms": True}).status_code == 403


def test_organizations_cannot_see_or_touch_each_others_data(client, mail):  # noqa: F811
    theirs = start(client)  # the first organization's request
    a = sign_up(client, mail, "a@acme.test", "Acme")
    b = sign_up(client, mail, "b@beta.test", "Beta")
    # The same agent name and the same external id, without colliding.
    agent_a, agent_b = make_agent(client, a), make_agent(client, b)
    rid_a, rid_b = send(client, agent_a, amount=1), send(client, agent_b, amount=2)

    def ids(headers):
        return {r["id"] for r in client.get("/api/v1/requests", headers=headers).json()}

    assert ids(a) == {rid_a} and ids(b) == {rid_b} and ids(ADMIN) == {theirs}
    for headers, others in ((a, [rid_b, theirs]), (b, [rid_a, theirs]), (ADMIN, [rid_a, rid_b])):
        for rid in others:
            for path in ("", "/graph", "/attempts", "/history"):
                r = client.get(f"/api/v1/requests/{rid}{path}", headers=headers)
                assert r.status_code == 404 or r.json() == [], (path, r.text)
            assert decide(client, rid, "APPROVE", headers=headers).status_code == 404
            assert client.post(f"/api/v1/requests/{rid}/claim", headers=headers).status_code == 404
            assert client.post(f"/api/v1/requests/{rid}/resolve", headers=headers,
                               json={"outcome": "NOT_DONE", "reason": "x"}).status_code == 404
    # Each agent reads its own action under the shared external id.
    assert client.get("/api/v1/agent/actions/order-1", headers=agent_a).json()["request_id"] == rid_a
    assert client.get("/api/v1/agent/actions/order-1", headers=agent_b).json()["request_id"] == rid_b

    # Audit log, export, reports, users and agents hold only the caller's own.
    for headers, mine, other in ((a, "a@acme.test", "b@beta.test"), (b, "b@beta.test", "a@acme.test")):
        for url in ("/api/v1/audit-logs", "/api/v1/audit-logs?format=csv", "/api/v1/users",
                    "/api/v1/agents", "/api/v1/reports"):
            text = client.get(url, headers=headers).text
            assert other not in text
            assert (rid_b if headers is a else rid_a) not in text and theirs not in text
        assert [u["username"] for u in client.get("/api/v1/users", headers=headers).json()] == [mine]
        assert client.patch(f"/api/v1/users/{other}", headers=headers,
                            json={"active": False}).status_code == 404
        assert client.patch("/api/v1/users/admin", headers=headers,
                            json={"active": False}).status_code == 404
    assert client.get("/api/v1/organization", headers=a).json() == {"full_name": "Owner", "slug": "acme", "workspace": "Production", 
        "name": "Acme", "members": 1, "built_in_workflows": False}

    # A stop, a policy and a disabled agent stay inside one organization.
    assert client.post("/api/v1/emergency-stop", headers=a,
                       json={"enabled": True, "reason": "test"}).status_code == 200
    assert decide(client, rid_a, "APPROVE", headers=a).status_code == 409
    assert decide(client, rid_b, "APPROVE", headers=b).status_code == 200
    assert not client.get("/api/v1/emergency-stop", headers=ADMIN).json()["enabled"]
    client.post("/api/v1/agents/billing/disable", headers=a)
    assert client.get("/api/v1/agent/actions/order-1", headers=agent_a).status_code == 401
    assert client.get("/api/v1/agent/actions/order-1", headers=agent_b).status_code == 200
    assert client.get("/api/v1/audit-logs/verify", headers=ADMIN).json()["valid"]


def test_each_organization_has_its_own_policies(client, mail):  # noqa: F811
    a = sign_up(client, mail, "a@acme.test", "Acme")
    before = client.get("/api/v1/policies", headers=ADMIN).json()
    assert [p["rules"] for p in client.get("/api/v1/policies", headers=a).json()] == [
        p["rules"] for p in before]
    tool = before[0]["tool_name"]
    assert client.put(f"/api/v1/policies/{tool}", headers=a, json={"rules": []}).status_code == 200
    assert client.get("/api/v1/policies", headers=ADMIN).json() == before


def test_built_in_workflows_do_not_use_another_organizations_services(client, mail):  # noqa: F811
    a = sign_up(client, mail, "a@acme.test", "Acme")
    r = client.post("/api/v1/workflows/warranty_refund_v1/runs", headers=a,
                    json={"order_id": "CSO-1", "proposed_amount": 10})
    assert r.status_code == 403


def test_an_invited_reviewer_joins_only_that_organization(client, mail):  # noqa: F811
    a = sign_up(client, mail, "a@acme.test", "Acme")
    b = sign_up(client, mail, "b@beta.test", "Beta")
    rid = send(client, make_agent(client, a))
    invite = {"email": "rev@acme.test", "role": "APPROVER"}
    assert client.post("/api/v1/invitations", headers=APPROVER, json=invite).status_code == 403
    assert client.post("/api/v1/invitations", headers=a, json=invite).status_code == 202
    token = mail[-1][2]
    accept = {"token": token, "password": PASSWORD}
    assert client.post("/api/v1/auth/accept", json=accept).status_code == 201
    assert client.post("/api/v1/auth/accept", json=accept).status_code == 400
    reviewer = sign_in(client, "rev@acme.test")
    assert [r["id"] for r in client.get("/api/v1/requests", headers=reviewer).json()] == [rid]
    assert client.get("/api/v1/users", headers=reviewer).status_code == 403
    assert decide(client, rid, "APPROVE", headers=reviewer).status_code == 200
    # One email belongs to one organization; inviting it elsewhere does not move it.
    client.post("/api/v1/invitations", headers=b, json=invite)
    assert client.post("/api/v1/auth/accept",
                       json={"token": mail[-1][2], "password": PASSWORD}).status_code == 409
    assert client.post("/api/v1/users", headers=b, json={
        "username": "shortname", "password": PASSWORD, "role": "OPERATOR"}).status_code == 422


def test_a_query_with_no_organization_fails_instead_of_returning_everything(client):  # noqa: F811
    async def unscoped():
        async with client.app.state.sessions() as db:
            await db.scalars(select(HITLRequest))

    async def keys(org):
        with tenant.use(org):
            async with client.app.state.sessions() as db:
                return (await db.scalars(select(AgentKey.name))).all()

    with pytest.raises(RuntimeError):
        client.portal.call(unscoped)
    make_agent(client, ADMIN)
    assert client.portal.call(keys, "default") == ["billing"]
    assert client.portal.call(keys, "someone-else") == []


def test_links_can_be_looked_at_without_being_used_and_slugs_are_unique(client, mail):  # noqa: F811
    admin = sign_up(client, mail, "owner@acme.test", "Acme")
    body = {"full_name": "B", "email": "b@other.test", "password": PASSWORD, "accept_terms": True}
    assert client.post("/api/v1/auth/signup", json=body).status_code == 202
    token = mail[-1][2]
    for _ in range(2):
        assert client.post("/api/v1/auth/verify/check", json={"token": token}).json() == {
            "email": "b@other.test"}
    assert client.post("/api/v1/auth/verify", json=setup(token, "Acme")).status_code == 409
    assert client.post("/api/v1/auth/verify", json=setup(token, "Other")).status_code == 201

    client.post("/api/v1/invitations", headers=admin, json={"email": "c@acme.test", "role": "APPROVER"})
    join = mail[-1][2]
    assert client.post("/api/v1/auth/invitation", json={"token": join}).json() == {
        "email": "c@acme.test", "role": "APPROVER", "organization": "Acme"}
    assert client.post("/api/v1/auth/verify/check", json={"token": join}).status_code == 400


def test_every_listener_of_an_organization_gets_the_news_and_no_other_does():
    event = {"type": "request.created", "request_id": "r1", "org": "default"}
    wanted = {"type": "request.created", "request_id": "r1"}
    assert events.for_organization(event, "default") == wanted
    assert events.for_organization(event, "default") == wanted  # the second screen too
    assert events.for_organization(event, "someone-else") is None


def test_a_forgotten_password_is_reset_once_and_ends_old_sign_ins(client, mail):  # noqa: F811
    old = sign_up(client, mail, "owner@acme.test", "Acme")
    before = len(mail)
    unknown = client.post("/api/v1/auth/forgot", json={"email": "nobody@acme.test"})
    known = client.post("/api/v1/auth/forgot", json={"email": "owner@acme.test"})
    assert unknown.status_code == known.status_code == 202 and unknown.json() == known.json()
    assert len(mail) == before + 1 and mail[-1][1] == "reset"
    body = {"token": mail[-1][2], "password": "a-completely-new-password"}
    assert client.post("/api/v1/auth/reset", json={**body, "password": "short"}).status_code == 422
    assert client.post("/api/v1/auth/reset", json=body).status_code == 204
    assert client.post("/api/v1/auth/reset", json=body).status_code == 400
    assert client.get("/api/v1/organization", headers=old).status_code == 401
    login = {"username": "owner@acme.test", "password": PASSWORD}
    assert client.post("/api/v1/auth/login", json=login).status_code == 401
    login["password"] = body["password"]
    assert client.post("/api/v1/auth/login", json=login).status_code == 200
