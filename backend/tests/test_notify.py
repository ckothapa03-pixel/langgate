import asyncio
from types import SimpleNamespace

import httpx

from app import notify


def test_delivery_is_signed_and_retried(monkeypatch):
    seen = []

    async def no_wait(_):
        pass

    def receiver(request):
        seen.append(request)
        return httpx.Response(500 if len(seen) == 1 else 204)

    monkeypatch.setattr(notify.asyncio, "sleep", no_wait)
    ok = asyncio.run(notify.deliver("http://hook", "s3cret", {"text": "hi"},
                                    transport=httpx.MockTransport(receiver)))
    assert ok and len(seen) == 2
    request = seen[-1]
    assert request.headers["X-LangGate-Signature"] == notify.sign(
        "s3cret", request.headers["X-LangGate-Timestamp"], request.content)


def test_medium_risk_sends_nothing(monkeypatch):
    monkeypatch.setenv("WEBHOOK_URL", "http://hook")
    asyncio.run(notify.alert(None, "REQUEST_CREATED", SimpleNamespace(risk_level="MEDIUM", org_id="default")))
    assert not notify._tasks
