import pytest


@pytest.fixture(autouse=True)
def repeats(monkeypatch):
    """Older tests reuse one order number. test_execution turns the rule back on."""
    monkeypatch.setenv("ALLOW_REPEAT_ACTIONS", "true")
