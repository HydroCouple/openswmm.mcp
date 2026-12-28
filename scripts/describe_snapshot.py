#!/usr/bin/env python3
"""What ``describe()`` shows a client, saved as ``tests/unit/data/describe_snapshot.json``.

The snapshot holds the engine catalog's schema and revision, the overview
(``describe()``), every enum's members and every target's fields and methods
(``describe('<target>')``), without the prose. It is the surface these tools were
last checked against: ``tests/unit/test_describe_snapshot.py`` fails when the
installed engine differs from it, so moving the engine pin means rewriting it,
and the diff of that commit shows what clients gained or lost.

The scheduled engine-tip workflow runs ``--check`` against the tip of the engine,
which lists every difference and warns when the engine's catalog revision is newer
than ``openswmm_mcp.catalog.DOCS_CATALOG_REVISION``.

Usage::

    python scripts/describe_snapshot.py --write   # after moving the engine pin
    python scripts/describe_snapshot.py --check   # exit 1 on any difference
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT = ROOT / "tests" / "unit" / "data" / "describe_snapshot.json"


def build() -> dict[str, Any]:
    """The snapshot of the installed engine, as ``describe()`` reports it without a model."""
    from openswmm.engine import catalog as engine_catalog

    from openswmm_mcp import catalog as cat
    from openswmm_mcp.tools.access import describe

    def ask(topic: str = "") -> dict[str, Any]:
        return asyncio.run(describe(None, topic))

    overview = ask()
    overview.pop("how_to")
    enums = {name: ask(f"enum:{name}")["members"] for name in overview.pop("enums")}

    targets: dict[str, Any] = {}
    for name in sorted(cat.targets()):
        out = ask(name)
        targets[name] = out
        if "fields" not in out:  # describe('output') lists time-series variables instead
            continue
        for key in ("target", "doc", "address"):
            out.pop(key, None)
        out["fields"] = sorted(
            f"{f['name']}: {f['type']} {f['access']}"
            + (f" [{f['units']}]" if "units" in f else "")
            + (f" phases={','.join(f['phases'])}" if f.get("phases") else "")
            for f in out["fields"]
        )
        out["methods"] = sorted(
            f"{m['name']}{m['signature']} via {m['tool']}" for m in out["methods"]
        )

    return {
        "catalog": {
            "schema": engine_catalog.load().get("schema"),
            "revision": engine_catalog.revision(),
        },
        "overview": overview,
        "enums": enums,
        "targets": targets,
    }


def lines(value: Any, prefix: str = "") -> set[str]:
    """Every leaf of a snapshot as one ``path: value`` line, so two snapshots diff as sets."""
    if isinstance(value, dict):
        return set().union(
            *(lines(v, f"{prefix}.{k}" if prefix else str(k)) for k, v in value.items())
        )
    if isinstance(value, list) and all(isinstance(v, str) for v in value):
        return {f"{prefix}: {v}" for v in value} or {f"{prefix}: (empty)"}
    return {f"{prefix} = {json.dumps(value, sort_keys=True)}"}


def differences(saved: dict[str, Any], current: dict[str, Any]) -> list[str]:
    """``- line`` for what the current engine lost, ``+ line`` for what it gained."""
    old, new = lines(saved), lines(current)
    return [f"- {x}" for x in sorted(old - new)] + [f"+ {x}" for x in sorted(new - old)]


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--write", action="store_true", help="rewrite the snapshot")
    mode.add_argument("--check", action="store_true", help="exit 1 if the engine differs from it")
    args = ap.parse_args(argv)

    current = build()
    if args.write:
        SNAPSHOT.write_text(json.dumps(current, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        print(
            f"wrote {SNAPSHOT.relative_to(ROOT)} (catalog revision "
            f"{current['catalog']['revision']}, {len(current['targets'])} targets)"
        )
        return 0

    from openswmm_mcp.catalog import DOCS_CATALOG_REVISION

    on_github = os.environ.get("GITHUB_ACTIONS") == "true"
    revision = current["catalog"]["revision"]
    if revision > DOCS_CATALOG_REVISION:
        message = (
            f"The engine's catalog revision {revision} is newer than revision "
            f"{DOCS_CATALOG_REVISION}, which the docs were written for: paths were renamed "
            "or removed, so the docs, skills and prompts may name old ones."
        )
        print(
            f"::warning title=Catalog revision::{message}" if on_github else f"WARNING: {message}"
        )

    saved = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    diff = differences(saved, current)
    if not diff:
        print(f"describe() matches {SNAPSHOT.relative_to(ROOT)}")
        return 0
    lost = sum(d.startswith("-") for d in diff)
    print(
        f"describe() differs from {SNAPSHOT.relative_to(ROOT)}: {lost} lines lost, "
        f"{len(diff) - lost} gained"
    )
    print("\n".join(diff))
    if on_github and lost:
        print(
            f"::warning title=describe() snapshot::the engine dropped or changed {lost} lines "
            "clients could rely on; see the log"
        )
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
