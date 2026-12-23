from jsonschema import Draft202012Validator

MAX_INCREASE = 1.20  # reviewer may raise a refund by at most 20%


def check(tool_name: str, schema: dict, editable: list, proposed: dict, final: dict) -> list[dict]:
    """Return field-level errors; an empty list means the edit is allowed."""
    errors = [{"field": ".".join(map(str, e.path)) or "(root)", "error": e.message}
              for e in Draft202012Validator(schema).iter_errors(final)]

    for key in proposed.keys() | final.keys():
        if key not in editable and proposed.get(key) != final.get(key):
            errors.append({"field": key, "error": "field is read-only"})

    if not errors and tool_name == "issue_refund":
        if final["refund_amount"] > proposed["refund_amount"] * MAX_INCREASE:
            errors.append({"field": "refund_amount",
                           "error": "cannot exceed the agent's proposal by more than 20%"})
    return errors
