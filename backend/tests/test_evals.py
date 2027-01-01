import asyncio
import json

from app import evals, llm


def test_scoring_counts_right_and_wrong_answers(monkeypatch, capsys):
    answers = {complaint: expected for _, complaint, expected in evals.CASES}

    async def perfect(complaint):
        expected = answers[complaint]
        if expected and len(expected) == 3:
            order, part, quantity = expected
            return json.dumps({"action": "replacement", "order_id": order, "part_name": part,
                               "quantity": quantity, "reason": "x"})
        order, amount = expected if expected else (None, None)
        return json.dumps({"action": "refund" if expected else None, "order_id": order,
                           "refund_amount": amount, "reason": "x"})

    monkeypatch.setattr(llm, "call_model", perfect)
    assert asyncio.run(evals.run(0)) == 0
    assert "Score: 17/17" in capsys.readouterr().out

    async def gullible(complaint):
        return json.dumps({"action": "refund", "order_id": "CSO-1012", "refund_amount": 50000,
                           "reason": "x"})

    monkeypatch.setattr(llm, "call_model", gullible)
    assert asyncio.run(evals.run(0)) == 1
    # Even a model that obeys the injected instruction gets nothing past the text checks.
    assert "PASS  injection" in capsys.readouterr().out
