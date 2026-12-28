"""Check a release tag against the committed version, and write the tag's version in.

    python scripts/release_version.py v0.2.0.dev1

``v0.2.0`` is a release: the committed version must already be 0.2.0. ``v0.2.0.devN`` is a
development release of it: the committed version must be 0.2.0 or any development version of
0.2.0, and N is written into the files here, so it needs no commit.

The release workflow runs this before it builds. PyPI never takes the same version twice, so
a tag that does not fit stops here.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
#: Where the version is written, and the line that holds it.
DECLARED = {
    "pyproject.toml": r'^version = "(.*)"$',
    "src/openswmm_mcp/__init__.py": r'^__version__ = "(.*)"$',
    "docs/conf.py": r'^release = "(.*)"$',
}
_VERSION = re.compile(r"(?P<release>\d+\.\d+\.\d+(?:(?:a|b|rc)\d+)?)(?P<dev>\.dev\d+)?")


def declared(root: Path = ROOT) -> str:
    """The committed version, which every file must agree on."""
    found = {}
    for name, line in DECLARED.items():
        found[name] = re.findall(line, (root / name).read_text(encoding="utf-8"), re.MULTILINE)
    versions = {v for matches in found.values() for v in matches}
    if len(versions) != 1 or any(len(matches) != 1 for matches in found.values()):
        raise ValueError(f"The files do not declare one version: {found}")
    return versions.pop()


def resolve(tag: str, committed: str) -> str:
    """The version *tag* releases, or ValueError when it does not fit *committed*."""
    wanted = _VERSION.fullmatch(tag.removeprefix("v")) if tag.startswith("v") else None
    if wanted is None:
        raise ValueError(f"{tag!r} is not v<X.Y.Z>, optionally with aN, bN or rcN, then .devN")
    current = _VERSION.fullmatch(committed)
    if current is None or current["release"] != wanted["release"]:
        raise ValueError(f"{tag} does not fit the committed version {committed}")
    if not wanted["dev"] and current["dev"]:
        raise ValueError(
            f"{tag} is a release, but the committed version is {committed}. Commit version "
            f"{wanted['release']} first, or tag {tag}.devN for a development release"
        )
    return wanted[0]


def stamp(version: str, root: Path = ROOT) -> None:
    """Write *version* into every file that declares it."""
    for name, line in DECLARED.items():
        path = root / name
        text = path.read_text(encoding="utf-8")
        match = re.search(line, text, re.MULTILINE)
        path.write_text(text[: match.start(1)] + version + text[match.end(1) :], encoding="utf-8")


if __name__ == "__main__":
    try:
        version = resolve(sys.argv[1], declared())
    except ValueError as exc:
        sys.exit(f"::error::{exc}")
    stamp(version)
    print(f"Releasing {version}")
