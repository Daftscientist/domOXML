"""Keep the process-wide renderer from leaking a browser across tests."""

# pyright: reportUnusedFunction=false

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _close_shared_renderer() -> object:
    yield
    from domoxml.renderer import reset_shared_renderer

    reset_shared_renderer()
