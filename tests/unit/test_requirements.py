"""The extras that ``pyproject.toml`` asks of other packages exist.

pip only warns about an extra a package does not have, so a wrong one goes unseen:
``fastmcp[auth]`` stood here although no release of fastmcp 3 has that extra.
"""

from __future__ import annotations

from importlib import metadata
from pathlib import Path

import pytest
from packaging.requirements import Requirement

PYPROJECT = Path(__file__).resolve().parents[2] / "pyproject.toml"


def _requirements() -> list[Requirement]:
    tomllib = pytest.importorskip("tomllib")  # Python 3.11 and later
    project = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))["project"]
    groups = [project["dependencies"], *project["optional-dependencies"].values()]
    return [Requirement(line) for group in groups for line in group]


def test_every_extra_asked_for_exists():
    missing = []
    for requirement in _requirements():
        try:
            provided = metadata.metadata(requirement.name).get_all("Provides-Extra") or []
        except metadata.PackageNotFoundError:
            continue  # an optional package this environment does not have
        missing += [f"{requirement.name}[{extra}]" for extra in requirement.extras - set(provided)]
    assert missing == []
