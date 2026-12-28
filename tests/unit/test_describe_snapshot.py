"""The engine surface these tools were last checked against (``scripts/describe_snapshot.py``)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

from openswmm.engine import catalog as engine_catalog

from openswmm_mcp.catalog import DOCS_CATALOG_REVISION

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "describe_snapshot", ROOT / "scripts" / "describe_snapshot.py"
)
describe_snapshot = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(describe_snapshot)


def test_describe_matches_snapshot():
    import json

    saved = json.loads(describe_snapshot.SNAPSHOT.read_text(encoding="utf-8"))
    diff = describe_snapshot.differences(saved, describe_snapshot.build())
    assert not diff, (
        "describe() differs from tests/unit/data/describe_snapshot.json. After moving the "
        "engine pin, run `python scripts/describe_snapshot.py --write` and review the diff:\n"
        + "\n".join(diff[:40])
        + (f"\n... and {len(diff) - 40} more" if len(diff) > 40 else "")
    )


def test_docs_were_checked_against_this_catalog_revision():
    assert engine_catalog.revision() <= DOCS_CATALOG_REVISION, (
        f"The engine's catalog revision {engine_catalog.revision()} renamed or removed paths "
        f"since revision {DOCS_CATALOG_REVISION}. Check docs/, README.md, the skills and the "
        "prompts for old paths, then raise DOCS_CATALOG_REVISION in openswmm_mcp/catalog.py."
    )


def test_differences_name_what_was_lost_and_gained():
    saved = {"targets": {"node": {"fields": ["depth: float r [length]"], "methods": []}}}
    current = {
        "targets": {
            "node": {"fields": ["depth: float rw [length]"], "methods": ["f() -> None via call"]}
        }
    }
    assert describe_snapshot.differences(saved, current) == [
        "- targets.node.fields: depth: float r [length]",
        "- targets.node.methods: (empty)",
        "+ targets.node.fields: depth: float rw [length]",
        "+ targets.node.methods: f() -> None via call",
    ]
