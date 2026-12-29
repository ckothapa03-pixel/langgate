import pytest

from app import tenant


@pytest.fixture(autouse=True)
def repeats(monkeypatch):
    """Older tests reuse one order number. test_execution turns the rule back on."""
    monkeypatch.setenv("ALLOW_REPEAT_ACTIONS", "true")


def in_first_organization(work):
    """For test helpers that open the database themselves, outside any signed-in request."""
    async def scoped(*args, **kwargs):
        with tenant.use(tenant.DEFAULT):
            return await work(*args, **kwargs)
    return scoped
