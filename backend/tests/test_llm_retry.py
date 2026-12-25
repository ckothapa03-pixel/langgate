import asyncio

import httpx
import pytest
from fastapi import HTTPException

from app import llm

OK = {"choices": [{"message": {"content": "hello"}}]}


def run(monkeypatch, *replies):
    calls, real = [], httpx.AsyncClient

    def handler(request):
        reply = replies[len(calls)]
        calls.append(reply)
        if reply == "timeout":
            raise httpx.ReadTimeout("slow", request=request)
        return httpx.Response(reply, json=OK)

    monkeypatch.setenv("LLM_API_KEY", "k")
    monkeypatch.setattr(llm, "RETRY_WAITS", (0, 0))
    monkeypatch.setattr(llm.httpx, "AsyncClient",
                        lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    return calls, lambda: asyncio.run(llm.call_model("x"))


def test_a_busy_model_is_asked_again(monkeypatch):
    calls, call = run(monkeypatch, 503, "timeout", 200)
    assert call() == "hello" and len(calls) == 3


@pytest.mark.parametrize("replies, tries", [((503, 503, 503), 3), ((401,), 1),
                                            (("timeout",) * 3, 3)])
def test_it_gives_up(monkeypatch, replies, tries):
    calls, call = run(monkeypatch, *replies)
    with pytest.raises(HTTPException) as error:
        call()
    assert error.value.status_code == 502 and len(calls) == tries


def test_a_blocked_complaint_says_so_and_is_not_retried(monkeypatch):
    blocked = {"choices": [{"finish_reason": "content_filter: PROHIBITED_CONTENT", "index": 0}]}
    calls, call = run(monkeypatch, 200)
    monkeypatch.setitem(OK, "choices", blocked["choices"])
    with pytest.raises(HTTPException) as error:
        call()
    assert "safety filter" in error.value.detail and len(calls) == 1
