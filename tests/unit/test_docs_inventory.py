"""The documentation lists what the server has: tools, actions, prompts, skills, settings.

Counts and names are read from the code, so a page that falls behind fails here.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path
from typing import get_args, get_type_hints

import pytest

from openswmm_mcp import catalog as cat
from openswmm_mcp import journal, server
from openswmm_mcp.config import ServerSettings
from openswmm_mcp.prompts.workflows import prompts_mcp
from openswmm_mcp.skills import __file__ as skills_package
from openswmm_mcp.tools import ledger, model, platform, scenario
from openswmm_mcp.tools.access import _NEWER_ROOTS, _PROCESS_ONLY, _ROOT_CLASSES

ROOT = Path(__file__).resolve().parents[2]
README = (ROOT / "README.md").read_text(encoding="utf-8")
TOOLS = (ROOT / "docs/user-guide/tools.md").read_text(encoding="utf-8")
PROMPTS = (ROOT / "docs/user-guide/prompts.md").read_text(encoding="utf-8")
INDEX = (ROOT / "docs/index.rst").read_text(encoding="utf-8")
CONFIGURATION = (ROOT / "docs/getting-started/configuration.md").read_text(encoding="utf-8")
SKILLS = {p.parent.name for p in Path(skills_package).parent.glob("*/SKILL.md")}
CORE = ["set" if fn.__name__ == "set_fields" else fn.__name__ for fn in server.CORE_TOOLS]
PLATFORM = [fn.__name__ for fn in platform.TOOLS] + ["platform_study"]
LEDGER = [fn.__name__ for fn in ledger.TOOLS]
GYM = ["gym_describe", "gym_config", "gym_env", "gym_job", "gym_score"]


def _table(text: str) -> set[str]:
    """The names in code font that open a table row."""
    return set(re.findall(r"^\| `(\w+)", text, re.MULTILINE))


def test_tool_counts():
    core, gym, plat, ledg = len(CORE), len(GYM), len(PLATFORM), len(LEDGER)
    assert f"**{core} core tools**" in README
    assert f"gym ({gym} tools), platform ({plat} tools) and ledger ({ledg} tools)" in README
    assert f"registers {core} core tools" in TOOLS
    assert f"add {gym} gym tools, {plat} platform tools and {ledg} ledger tools" in TOOLS
    assert f"{core} core\ntools" in INDEX
    assert f"`core` ({core} tools), `gym` ({gym} tools), `platform` ({plat} tools)" in CONFIGURATION
    assert (
        f"-- {core} tools:" in server.__doc__ and f"-- {plat} tools that submit" in server.__doc__
    )


def test_every_tool_is_documented():
    assert set(CORE + GYM + PLATFORM + LEDGER) <= _table(TOOLS)
    for name in CORE + PLATFORM + LEDGER:
        assert f"`{name}`" in README, name


def test_gym_tools_are_the_ones_listed():
    gym = pytest.importorskip("openswmm_mcp.tools.gym")
    assert [fn.__name__ for fn in gym.TOOLS] == GYM
    for fn in gym.TOOLS[1:]:  # gym_describe takes a topic
        row = next(line for line in TOOLS.splitlines() if line.startswith(f"| `{fn.__name__}("))
        for action in get_args(get_type_hints(fn)["action"]):
            assert f"`{action}`" in row, f"{fn.__name__}: {action}"


@pytest.mark.parametrize("tool", [model.edit, model.session, scenario.scenario])
def test_every_action_is_documented(tool):
    for action in get_args(get_type_hints(tool)["action"]):
        assert f"`{action}`" in TOOLS, action


def test_scenario_actions_that_leave_the_project_alone_come_first():
    """The page says every action from ``commit`` down saves the session's edits."""
    section = TOOLS[TOOLS.index("### Scenarios and patches") : TOOLS.index("### Opening part")]
    rows = [line.split("|")[1] for line in section.splitlines() if line.startswith("| `")]
    actions = [action for row in rows for action in re.findall(r"`(\w+)`", row)]
    assert sorted(actions) == sorted(get_args(get_type_hints(scenario.scenario)["action"]))
    reads = [journal.effect_of("scenario", {"action": a}) == "read" for a in actions]
    assert reads == sorted(reads, reverse=True)
    assert actions[reads.index(False)] == "commit"


def test_standalone_targets():
    text = TOOLS[TOOLS.index("**Standalone targets need adapters.**") :]
    named = set(re.findall(r"`(\w+)`", text[: text.index("- **Lifecycle")]))
    # The docs name every adapter, also one whose target the installed engine lacks.
    assert named == set(_ROOT_CLASSES) | set(_PROCESS_ONLY) | set(_NEWER_ROOTS)


async def test_prompts_and_skills():
    prompts = {p.name for p in await prompts_mcp.list_prompts()} | {"use_skill"}
    assert set(re.findall(r"^### `(\w+)`", PROMPTS, re.MULTILINE)) == prompts
    assert f"includes {len(prompts)} guided-workflow prompts" in PROMPTS
    listed = README[README.index("## Available Prompts") : README.index("## Configuration")]
    assert _table(listed) == prompts
    assert f"{len(prompts)} guided-workflow prompts and {len(SKILLS)} bundled\nskills" in INDEX
    assert {name for name in SKILLS if name not in server.INSTRUCTIONS} == set()


def test_every_setting_is_documented():
    names = {f"OPENSWMM_MCP_{field.upper()}" for field in ServerSettings.model_fields}
    for page in (README, CONFIGURATION):
        assert names <= _table(page), names - _table(page)


def _set_calls() -> list:
    pages = [*ROOT.glob("docs/user-guide/*.md"), *Path(skills_package).parent.rglob("*.md")]
    pages += [ROOT / "README.md", ROOT / "docs/getting-started/quickstart.md"]
    pattern = re.compile(r"\bset\([^()]*?kind=[\"'](\S+?)[\"'],\s*changes=(\[\{.*?\}\])", re.DOTALL)
    return [
        pytest.param(kind, changes, id=f"{page.name}-{kind}-{i}")
        for page in pages
        for i, (kind, changes) in enumerate(pattern.findall(page.read_text(encoding="utf-8")))
    ]


@pytest.mark.parametrize(("kind", "changes"), _set_calls())
def test_set_examples_write_writable_fields(kind, changes):
    for field in re.findall(r"[\"']field[\"']:\s*[\"']([\w.]+)", changes):
        member = cat.field(kind, field)
        assert member["access"] == "rw", f"{kind}.{field} is read-only"
        value = re.search(r"[\"']value[\"']:\s*(\[.*?\]|[\d.]+|'[^']*')\}", changes)
        assert value and ast.literal_eval(value.group(1)) is not None


def test_there_are_set_examples():
    assert len(_set_calls()) >= 4
