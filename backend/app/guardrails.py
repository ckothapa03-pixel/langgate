"""Schema checks plus business rules from policies.json.

Rules are plain data checked by the functions below; nothing is ever eval()'d.
"""
import json
import os
from datetime import date
from decimal import Decimal
from pathlib import Path

import sqlglot
from jsonschema import Draft202012Validator
from sqlglot import expressions as sql

# Who may approve a value above the limit. These do not restrict the value itself.
ROLE_RULES = {"admin_above": (("ADMIN",), "an admin"),
              "finance_above": (("FINANCE_APPROVER", "ADMIN"), "a finance approver")}
WRITES = (sql.Insert, sql.Update, sql.Delete, sql.Drop, sql.Create, sql.Alter, sql.Merge,
          sql.Into, sql.Command, sql.TruncateTable, sql.Grant, sql.Lock)


def read_only_sql(text: str) -> bool:
    """One SELECT that changes nothing. Parsed, not matched as text.

    A second line of defence only: the database user must also be read-only, because
    a function called from a SELECT can still have side effects.
    """
    try:
        statements = sqlglot.parse(text, read="postgres")
    except sqlglot.errors.SqlglotError:
        return False
    if len(statements) != 1 or not isinstance(statements[0], sql.Query):
        return False
    return not any(statements[0].find(kind) for kind in WRITES)


def allowed_domain(address: str, domains: list) -> bool:
    return address.count("@") == 1 and address.rsplit("@", 1)[1].lower() in domains


def lookup(values: dict, path: str):
    """'contact.email' reads values["contact"]["email"]."""
    for part in path.split("."):
        values = values[part]
    return values


MONEY_FIELDS = ("refund_amount",)


def exact(value) -> Decimal:
    """Money as written, without binary floating point rounding."""
    return Decimal(str(value))


def whole_paise(value) -> bool:
    return exact(value) * 100 == int(exact(value) * 100)


# name -> (passes(new, proposed, limit), message)
RULES = {
    "max": (lambda new, old, limit: new <= limit,
            "cannot be more than {limit}"),
    "max_increase_percent": (lambda new, old, limit: exact(new) <= exact(old) * (1 + exact(limit) / 100),
                             "cannot exceed the agent's proposal by more than {limit}%"),
    "allowed": (lambda new, old, limit: new in limit,
                "must be one of {limit}"),
    "allowed_domains": (lambda new, old, limit: allowed_domain(new, limit),
                        "must use one of these domains: {limit}"),
    "not_past": (lambda new, old, limit: new >= date.today().isoformat(),
                 "cannot be in the past"),
    "read_only_sql": (lambda new, old, limit: read_only_sql(new),
                      "must be a single read-only SELECT"),
}


def load_policies(path: str | None = None) -> dict:
    """Read the rules once at startup and refuse to start if one is misspelt."""
    path = path or os.getenv("POLICY_FILE") or Path(__file__).with_name("policies.json")
    policies = json.loads(Path(path).read_text(encoding="utf-8"))
    for tool, rules in policies.items():
        for rule in rules:
            if rule["rule"] not in (*RULES, *ROLE_RULES) or "field" not in rule or "value" not in rule:
                raise ValueError(f"Invalid guardrail rule for {tool}: {rule}")
    return policies


def check(policies: dict, tool_name: str, schema: dict, editable: list,
          proposed: dict, final: dict) -> list[dict]:
    """Return field-level errors; an empty list means the values are allowed."""
    errors = [{"field": ".".join(map(str, e.path)) or "(root)", "error": e.message}
              for e in Draft202012Validator(
                  schema, format_checker=Draft202012Validator.FORMAT_CHECKER).iter_errors(final)]

    for key in proposed.keys() | final.keys():
        if key not in editable and proposed.get(key) != final.get(key):
            errors.append({"field": key, "error": "field is read-only"})

    errors += [{"field": key, "error": "cannot have more than 2 decimal places"}
               for key in MONEY_FIELDS
               if isinstance(final.get(key), (int, float)) and not whole_paise(final[key])]

    if errors:  # business rules assume well-typed values
        return errors

    for rule in policies.get(tool_name, []):
        # Switched off, or about who may approve rather than what is allowed.
        if rule.get("enabled") is False or rule["rule"] in ROLE_RULES:
            continue
        field, limit = rule["field"], rule["value"]
        passes, message = RULES[rule["rule"]]
        if not passes(lookup(final, field), lookup(proposed, field), limit):
            errors.append({"field": field, "error": message.format(limit=limit)})
    return errors


def role_needed(policies: dict, tool_name: str, final: dict, role: str) -> str | None:
    """A message when this role may not approve these values."""
    for rule in policies.get(tool_name, []):
        if rule.get("enabled") is False or rule["rule"] not in ROLE_RULES:
            continue
        roles, who = ROLE_RULES[rule["rule"]]
        if lookup(final, rule["field"]) > rule["value"] and role not in roles:
            return f"Only {who} can approve {rule['field']} above {rule['value']:g}"
    return None


def assigned_role(policies: dict, tool_name: str, proposed: dict) -> str:
    """The lowest role that may approve the proposal, shown in the queue."""
    for role in ("APPROVER", "FINANCE_APPROVER"):
        if not role_needed(policies, tool_name, proposed, role):
            return role
    return "ADMIN"
