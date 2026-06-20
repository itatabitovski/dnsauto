import sys

import pytest


@pytest.fixture
def monkeypatch_argv(monkeypatch):
    def _set(*args):
        monkeypatch.setattr(sys, "argv", ["main.py", *args])

    return _set
