"""The dispatcher's hand-kept lists stay in step with the engine catalog.

The tools are driven by the catalog, but a few lists are written by hand: which standalone
targets can be built, which solver members the session tools own, which tools only read. A
catalog that gains an entry none of them knows must fail here, not in front of an agent.
"""

from __future__ import annotations

import re

import pytest
from fastmcp.exceptions import ToolError

from openswmm_mcp import catalog as cat
from openswmm_mcp import journal, server
from openswmm_mcp.tools.access import _PROCESS_ONLY, _ROOT_CLASSES, _tool_for
from tests.unit.test_method_contract import REFUSED

#: Solver methods that change something and that ``call`` may run: reviewed one by one, so a
#: new one has to be placed here or in ``SOLVER_DENY``.
SOLVER_CALLABLE = {
    "close_runoff_interface",
    "open_runoff_interface_read",
    "open_runoff_interface_write",
    "plugin_remove",
    "plugin_set",
    "read_runoff_step",
    "remove_frozen_ground",
    "request_cancel",
    "save_runoff_step",
    "set_frozen_ground",
    "set_phase_callback",  # refused for its Python callback
    "set_run_actor",
    "set_run_controller",
    "set_run_series",
    "write",
    "write_compat",
    "write_geopackage",
    "write_with_plugin",
}


def _roots() -> dict[str, dict]:
    return {name: t for name, t in cat.targets().items() if "construct" in t}


def test_every_standalone_target_is_built_or_refused_by_name():
    assert set(_roots()) == set(_ROOT_CLASSES) | set(_PROCESS_ONLY)
    assert not set(_ROOT_CLASSES) & set(_PROCESS_ONLY)


@pytest.mark.parametrize("root", sorted(_roots()))
async def test_a_standalone_target_without_arguments_is_a_typed_refusal(tools, inp_path, root):
    """Each method either runs, names a missing argument, or refuses with a typed error."""
    await tools("open_model", path=inp_path, session_id="s")
    missing = re.compile(r"Missing argument|needs a 'path' argument|xsect needs \[")
    methods = [m for m in cat.members(root).values() if m["form"] != "property"]
    assert methods
    for member in methods:
        try:
            await tools(_tool_for(member), session_id="s", target=root, method=member["name"])
        except ToolError as exc:
            assert missing.search(str(exc)) or REFUSED.search(str(exc)), f"{member['path']}: {exc}"
            if "'path' argument" in str(exc):
                assert "path" in _roots()[root]["construct"]["args"], member["path"]


def test_the_solver_deny_list_matches_the_catalog():
    methods = {n: m for n, m in cat.members("solver").items() if m["form"] != "property"}
    assert cat.SOLVER_DENY <= set(methods)
    changing = {n for n, m in methods.items() if m["effect"] != "read"}
    assert changing - cat.SOLVER_DENY == SOLVER_CALLABLE


@pytest.mark.parametrize(
    "method", ["open_metadata", "open_simulation_period", "advance_to", "open_results"]
)
async def test_the_solver_lifecycle_stays_with_the_session_tools(tools, inp_path, method):
    await tools("open_model", path=inp_path, session_id="s")
    with pytest.raises(ToolError, match="open_model/run/session/save"):
        await tools("call", session_id="s", target="solver", method=method)


def test_the_journal_and_the_server_agree_on_what_only_reads():
    named = {"set" if fn.__name__ == "set_fields" else fn.__name__ for fn in server.READ_ONLY}
    core = {"set" if fn.__name__ == "set_fields" else fn.__name__ for fn in server.CORE_TOOLS}
    assert {t for t in journal._READ if t in core} == named


async def test_renamed_and_shared_view_paths_still_resolve(tools, inp_path, monkeypatch):
    """A path the engine renamed answers as the path it is now, as ``describe`` does."""
    monkeypatch.setitem(
        cat.catalog(), "renamed", {"junction": "node", "node.water_depth": "node.depth"}
    )
    with pytest.warns(DeprecationWarning):
        assert cat.field("node", "water_depth") is cat.field("node", "depth")
        assert cat.field("junction", "stats.max_depth") is cat.field("node", "stats.max_depth")
    assert cat.field_names("junction") == cat.field_names("node")
    assert cat.parse_target("junction:J1.stats") == ("node.stats", "J1")
    assert cat.field("surface2d.groundwater", "active") is cat.field("groundwater2d", "active")
    await tools("open_model", path=inp_path, session_id="s")
    old = await tools("get", session_id="s", kind="junction", fields=["water_depth"], ids=["J1"])
    new = await tools("get", session_id="s", kind="node", fields=["depth"], ids=["J1"])
    assert old["columns"]["water_depth"] == new["columns"]["depth"]
