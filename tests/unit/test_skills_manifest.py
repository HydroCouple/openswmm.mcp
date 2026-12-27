"""The bundled skills as one HydroCouple component (``scripts/skills_manifest.py``).

``src/openswmm_mcp/skills/component.json`` declares, for each bundled skill, the server tools
and toolsets it names. The listing reads it (what a server lacks) and the release manifest is
written from it, so these tests hold it to the server and to each skill's text: a declared
tool or toolset the server does not have fails, and so does a server tool a skill names
without declaring it.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from openswmm_mcp import __version__, skills

from .test_docs_inventory import CORE, GYM, LEDGER, PLATFORM

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "skills_manifest.py"
SKILLS = Path(skills.__file__).parent
FOLDERS = sorted(path.parent.name for path in SKILLS.glob("*/SKILL.md"))
DECLARED = json.loads((SKILLS / "component.json").read_text(encoding="utf-8"))
ID = "org.hydrocouple.openswmm.mcp.skills"
#: Every tool the server can register, by the toolset that registers it (the lists the
#: documentation is checked against). ``run_python`` is switched on by its own setting.
TOOLSETS = {
    "core": {*CORE, "run_python"},
    "gym": set(GYM),
    "platform": set(PLATFORM),
    "ledger": set(LEDGER),
}
TOOLS = set().union(*TOOLSETS.values())
#: Text in code font: a fenced block, or an inline span, which may wrap onto the next line
#: but not past a blank one.
CODE = re.compile(r"```.*?```|`(?:[^`\n]|\n(?!\s*\n))+`", re.DOTALL)


def named(text: str) -> set[str]:
    """The server tools that *text* names.

    A tool is named where it stands in code font, either called (``report(...)``) or alone
    as a whole inline span (`` `report` ``). The same word in running prose is English ("run
    the model", "a report"); after a dot it is something else's method; and in quotes it is a
    value, so ``scenario(action='compare')`` names ``scenario`` and not ``compare``.
    """
    found = set()
    for span in CODE.findall(text):
        inner = span.strip("`")
        for tool in TOOLS:
            alone = inner.strip() == tool and not span.startswith("```")
            if alone or re.search(rf"(?<![\w.'\"]){tool}\(", inner):
                found.add(tool)
    return found


def problems(name: str, declared: dict, text: str) -> list[str]:
    """What is wrong with the tools and toolsets declared for the skill *name*."""
    tools, toolsets = set(declared["tools"]), set(declared["toolsets"])
    needed = {key for key, members in TOOLSETS.items() if key != "core" and members & tools}
    out = [f"declares the tool {t!r}, which the server does not have" for t in tools - TOOLS]
    out += [
        f"declares the toolset {t!r}, which the server does not have"
        for t in toolsets - set(TOOLSETS)
    ]
    out += [
        f"names the tool {t!r} in its text and does not declare it" for t in named(text) - tools
    ]
    out += [
        f"declares the tool {t!r}, which its text does not name"
        for t in (tools & TOOLS) - named(text)
    ]
    if toolsets != needed:
        out.append(f"declares the toolsets {sorted(toolsets)}; its tools need {sorted(needed)}")
    return sorted(f"{name} {problem}" for problem in out)


def text_of(name: str) -> str:
    """A skill's markdown: ``SKILL.md`` and the pages it sends the reader to."""
    pages = sorted((SKILLS / name).rglob("*.md"))
    return "\n\n".join(page.read_text(encoding="utf-8") for page in pages)


def test_the_table_has_a_row_for_each_bundled_skill():
    assert sorted(DECLARED["skills"]) == FOLDERS
    assert DECLARED["id"] == ID


@pytest.mark.parametrize("name", FOLDERS)
def test_the_declared_tools_are_the_ones_the_skill_names(name):
    assert problems(name, DECLARED["skills"][name], text_of(name)) == []


def test_what_counts_as_naming_a_tool():
    assert named("Then `run`.") == {"run"}
    assert named("`run(until='end')`") == {"run"}
    assert named("Run the model, then report what the session shows.") == set()
    assert named("`scenario(action='compare', ref='Baseline')`") == {"scenario"}
    assert named("`solver.run()` with a `session_id`") == set()
    assert named("`get(kind='node',\n   fields=['depth'])`, then `save`") == {"get", "save"}
    assert named("```\nreport(session_id, 'flooding')\n```") == {"report"}


def test_a_wrong_declaration_is_found():
    """The check fails for each mistake it is there to catch."""
    text = "Commit with `tally(action='commit')`, then `run`; `scenario(action='compare')`."
    right = {"toolsets": ["ledger"], "tools": ["run", "scenario", "tally"]}
    assert problems("x", right, text) == []
    # (a) A declared tool, or toolset, that the server does not have.
    assert problems("x", {**right, "tools": [*right["tools"], "dig"]}, text) == [
        "x declares the tool 'dig', which the server does not have"
    ]
    assert problems("x", {**right, "toolsets": ["ledger", "cloud"]}, text) == [
        "x declares the toolset 'cloud', which the server does not have",
        "x declares the toolsets ['cloud', 'ledger']; its tools need ['ledger']",
    ]
    # (b) A server tool that the text names and the declaration leaves out.
    assert problems("x", {**right, "tools": ["run", "tally"]}, text) == [
        "x names the tool 'scenario' in its text and does not declare it"
    ]
    # The declaration also names nothing the text does not, and the toolsets its tools need.
    assert problems("x", {**right, "tools": [*right["tools"], "export"]}, text) == [
        "x declares the tool 'export', which its text does not name"
    ]
    assert problems("x", {**right, "toolsets": []}, text) == [
        "x declares the toolsets []; its tools need ['ledger']"
    ]


def write_manifest(folder: Path) -> dict:
    """Run the script as a release would, into *folder*, and read what it wrote."""
    run = subprocess.run(
        [sys.executable, str(SCRIPT), "--output", str(folder)],
        capture_output=True,
        text=True,
        check=False,
    )
    (folder / "run.txt").write_text(run.stdout + run.stderr, encoding="utf-8")
    path = folder / f"{ID}.hydrocouple-component.json"
    assert (run.returncode, run.stdout.strip()) == (0, f"Wrote {path}"), run.stderr
    return json.loads(path.read_text(encoding="utf-8"))


def test_the_manifest_describes_the_bundled_skills(output_dir):
    manifest = write_manifest(output_dir)
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert manifest.pop("parts") == [
        {
            "kind": "agent-skill",
            "skill": name,
            "requires": {
                "openswmmMcp": f"=={__version__}",
                "toolsets": sorted(DECLARED["skills"][name]["toolsets"]),
                "tools": sorted(DECLARED["skills"][name]["tools"]),
            },
        }  # and no artifacts: the skills ship inside the wheel
        for name in FOLDERS
    ]
    assert len(FOLDERS) == 6
    assert manifest == {
        "schema": "hydrocouple.component/1",
        "id": ID,
        "caption": DECLARED["caption"],
        "description": DECLARED["description"],
        "version": __version__,
        "vendor": "HydroCouple",
        "license": re.search(r'^license = "(.*)"$', pyproject, re.MULTILINE)[1],
    }  # and no tier: the registry sets that


def test_the_manifest_passes_the_registry_validator(output_dir, monkeypatch):
    """Checked with the HydroCouple Registry's own code, which is not copied into this
    repository: ``HYDROCOUPLE_REGISTRY`` names a checkout of HydroCouple/hydrocouple.registry."""
    root = os.environ.get("HYDROCOUPLE_REGISTRY")
    if not root:
        pytest.skip("HYDROCOUPLE_REGISTRY names no checkout of HydroCouple/hydrocouple.registry")
    if sys.version_info < (3, 11):
        pytest.skip("the registry's tools need Python 3.11")
    monkeypatch.setattr(sys, "dont_write_bytecode", True)  # leave the checkout as it is
    spec = importlib.util.spec_from_file_location("_registry", Path(root) / "tools" / "registry.py")
    registry = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(registry)
    found = registry.manifest_problems(Path(root), write_manifest(output_dir), ID, "skills")
    report = f"manifest_problems(root, manifest, {ID!r}, 'skills') with {root}:\n{found}\n"
    (output_dir / "registry_check.txt").write_text(report, encoding="utf-8")
    assert found == []
