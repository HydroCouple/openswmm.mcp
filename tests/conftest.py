"""Shared configuration for the openswmm.mcp test suite.

Every test drives the real, compiled ``openswmm.engine``: it is imported here
unconditionally, so an environment without it fails at collection instead of
skipping the suite and reporting green.
"""

from pathlib import Path

import openswmm.engine  # noqa: F401
import pytest


@pytest.fixture(autouse=True)
def no_installed_components(monkeypatch):
    """Keep every test off the user's own component folder.

    The server reads installed skills from ``HYDROCOUPLE_COMPONENTS_HOME``. Here it names a
    folder that does not exist; a test of installed skills sets its own.
    """
    absent = Path(__file__).parent / "_output" / "no_components_home"
    monkeypatch.setenv("HYDROCOUPLE_COMPONENTS_HOME", str(absent))
