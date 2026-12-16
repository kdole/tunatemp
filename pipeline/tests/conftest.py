import pytest


@pytest.fixture(autouse=True)
def _not_on_actions(monkeypatch):
    """CI sets GITHUB_SHA, which turns on reuse of daily layers (ADR-042): tests opt in."""
    monkeypatch.delenv("GITHUB_SHA", raising=False)
