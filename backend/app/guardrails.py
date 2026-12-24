"""Schema checks plus business rules from policies.json.

Rules are plain data checked by the functions below; nothing is ever eval()'d.
"""
import json
import os
from pathlib import Path

from jsonschema import Draft202012Validator

# name -> (passes(new, proposed, limit), message)
RULES = {
    "max": (lambda new, old, limit: new <= limit,
            "cannot be more than {limit}"),
    "max_increase_percent": (lambda new, old, limit: new <= old * (1 + limit / 100),
                             "cannot exceed the agent's proposal by more than {limit}%"),
    "allowed": (lambda new, old, limit: new in limit,
                "must be one of {limit}"),
}


def load_policies(path: str | None = None) -> dict:
    """Read the rules once at startup and refuse to start if one is misspelt."""
    path = path or os.getenv("POLICY_FILE") or Path(__file__).with_name("policies.json")
    policies = json.loads(Path(path).read_text(encoding="utf-8"))
    for tool, rules in policies.items():
        for rule in rules:
            if rule["rule"] not in RULES or "field" not in rule or "value" not in rule:
                raise ValueError(f"Invalid guardrail rule for {tool}: {rule}")
    return policies


def check(policies: dict, tool_name: str, schema: dict, editable: list,
          proposed: dict, final: dict) -> list[dict]:
    """Return field-level errors; an empty list means the values are allowed."""
    errors = [{"field": ".".join(map(str, e.path)) or "(root)", "error": e.message}
              for e in Draft202012Validator(schema).iter_errors(final)]

    for key in proposed.keys() | final.keys():
        if key not in editable and proposed.get(key) != final.get(key):
            errors.append({"field": key, "error": "field is read-only"})

    if errors:  # business rules assume well-typed values
        return errors

    for rule in policies.get(tool_name, []):
        field, limit = rule["field"], rule["value"]
        passes, message = RULES[rule["rule"]]
        if not passes(final[field], proposed[field], limit):
            errors.append({"field": field, "error": message.format(limit=limit)})
    return errors
