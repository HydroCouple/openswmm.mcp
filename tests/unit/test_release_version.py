"""What a tag may publish to PyPI (``scripts/release_version.py``)."""

from __future__ import annotations

import importlib.util
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "release_version.py"
_spec = importlib.util.spec_from_file_location("release_version", SCRIPT)
release_version = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(release_version)


@pytest.mark.parametrize(
    ("tag", "committed", "version"),
    [
        ("v0.2.0", "0.2.0", "0.2.0"),
        ("v0.2.0a1", "0.2.0a1", "0.2.0a1"),
        ("v0.2.0.dev1", "0.2.0.dev0", "0.2.0.dev1"),
        ("v0.2.0.dev12", "0.2.0", "0.2.0.dev12"),
        ("v0.2.0rc1.dev3", "0.2.0rc1.dev0", "0.2.0rc1.dev3"),
    ],
)
def test_tags_that_fit(tag, committed, version):
    assert release_version.resolve(tag, committed) == version


@pytest.mark.parametrize(
    ("tag", "committed", "reason"),
    [
        ("v0.2.0", "0.2.0.dev0", "Commit version 0.2.0 first"),
        ("v0.3.0", "0.2.0", "does not fit"),
        ("v0.3.0.dev1", "0.2.0.dev0", "does not fit"),
        ("v0.2.0.dev1", "0.2.0a1", "does not fit"),
        ("v0.2.0a1", "0.2.0", "does not fit"),
        ("0.2.0", "0.2.0", "is not v<X.Y.Z>"),
        ("v0.2.0-dev1", "0.2.0", "is not v<X.Y.Z>"),
        ("v0.2.0.dev", "0.2.0", "is not v<X.Y.Z>"),
        ("v0.2.0.dev1\n", "0.2.0", "is not v<X.Y.Z>"),
    ],
)
def test_tags_that_do_not(tag, committed, reason):
    with pytest.raises(ValueError, match=reason):
        release_version.resolve(tag, committed)


def _declarations(folder: Path) -> None:
    """The lines that declare the version, each in its own file between two others."""
    for name, line in release_version.DECLARED.items():
        declaration = re.search(line, (ROOT / name).read_text(encoding="utf-8"), re.MULTILINE)[0]
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(f"# before\n{declaration}\n# after\n", encoding="utf-8")


def test_the_tags_version_is_written_into_every_file(output_dir):
    """Run as the workflow runs it, beside files that declare the committed version."""
    _declarations(output_dir)
    (output_dir / "scripts").mkdir(exist_ok=True)
    shutil.copy(SCRIPT, output_dir / "scripts")
    before = release_version.declared(output_dir)
    release = release_version._VERSION.fullmatch(before)["release"]

    def run(tag: str) -> subprocess.CompletedProcess:
        script = output_dir / "scripts" / "release_version.py"
        return subprocess.run([sys.executable, str(script), tag], capture_output=True, text=True)

    refused = run("v99.0.0")
    assert refused.returncode == 1 and refused.stderr.startswith("::error::v99.0.0 does not fit")
    assert release_version.declared(output_dir) == before
    assert run(f"v{release}.dev77").returncode == 0
    assert release_version.declared(output_dir) == f"{release}.dev77"
    page = (output_dir / "docs/conf.py").read_text(encoding="utf-8")
    assert page == f'# before\nrelease = "{release}.dev77"\n# after\n'


def test_files_that_disagree_are_refused(output_dir):
    _declarations(output_dir)
    page = output_dir / "docs/conf.py"
    text = page.read_text(encoding="utf-8").replace('release = "', 'release = "9.')
    page.write_text(text, encoding="utf-8")
    with pytest.raises(ValueError, match="do not declare one version"):
        release_version.declared(output_dir)


def test_the_committed_files_agree():
    assert release_version.declared()
