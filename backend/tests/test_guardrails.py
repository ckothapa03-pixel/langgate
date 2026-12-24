import json

import pytest

from app.guardrails import check, load_policies

SCHEMA = {"type": "object", "properties": {"refund_amount": {"type": "number"}}}


def run(policies, proposed, final):
    return check(policies, "issue_refund", SCHEMA, ["refund_amount"],
                 {"refund_amount": proposed}, {"refund_amount": final})


def test_default_rules():
    policies = load_policies()
    assert run(policies, 400, 480) == []
    assert "20%" in run(policies, 400, 481)[0]["error"]
    assert "10000" in run(policies, 20000, 20000)[0]["error"]


def test_rules_come_from_the_file(tmp_path):
    path = tmp_path / "p.json"
    path.write_text(json.dumps({"issue_refund": [
        {"field": "refund_amount", "rule": "max", "value": 100}]}))
    assert run(load_policies(str(path)), 400, 101)


def test_misspelt_rule_stops_startup(tmp_path):
    path = tmp_path / "p.json"
    path.write_text(json.dumps({"issue_refund": [
        {"field": "refund_amount", "rule": "maximum", "value": 1}]}))
    with pytest.raises(ValueError):
        load_policies(str(path))
