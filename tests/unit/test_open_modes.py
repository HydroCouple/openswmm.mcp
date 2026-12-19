"""``open_model`` on GeoPackage projects, and opens that read only part of a model."""

from __future__ import annotations

import shutil

import pytest
from fastmcp.exceptions import ToolError

from tests.unit.conftest import DATA


@pytest.mark.parametrize("mode", ["metadata", "period"])
async def test_a_partial_open_answers_questions_only(tools, output_dir, mode):
    inp = output_dir / "twod_example.inp"
    shutil.copy(DATA / inp.name, inp)
    full = await tools("open_model", path=str(inp), session_id="full")
    part = await tools("open_model", path=str(inp), session_id="part", mode=mode)
    assert part["mode"] == mode and "mode" not in full
    assert (part["start"], part["end"]) == (full["start"], full["end"])
    assert part["counts"] == full["counts"]
    nodes = await tools("get", session_id="part", kind="node", fields=["invert_elev"])
    assert nodes["total"] == full["counts"]["node"]

    refused = [
        ("run", {}),
        ("save", {"path": "part.inp"}),
        ("set", {"kind": "node", "changes": [{"id": "x", "field": "max_depth", "value": 1.0}]}),
        ("edit", {"action": "delete", "kind": "node", "ids": ["x"]}),
        ("call", {"target": "solver", "method": "write", "args": {"path": "part.inp"}}),
        ("session", {"action": "reset"}),
        ("session", {"action": "clone", "new_session_id": "copy"}),
    ]
    for tool, arguments in refused:
        with pytest.raises(ToolError, match=f"mode='{mode}', which reads only part"):
            await tools(tool, session_id="part", **arguments)
    assert not (output_dir / "part.inp").exists()
    state = await tools("session", action="state", session_id="part")
    assert state["state"] == "OPENED"


async def test_a_project_opens_edits_and_runs_like_its_inp(tools, inp_path, output_dir):
    source = await tools("open_model", path=inp_path, session_id="inp")
    saved = await tools("save", session_id="inp", path="project.gpkg")
    project = await tools("open_model", path=saved["path"], session_id="project")
    assert project["files"]["project"] == saved["path"]
    assert project["counts"] == source["counts"]
    assert (project["start"], project["end"]) == (source["start"], source["end"])

    plain = await tools("run", session_id="inp")
    ran = await tools("run", session_id="project")
    assert ran["finished"]
    for part in ("runoff", "routing"):
        error = plain["continuity_errors"][part]
        assert ran["continuity_errors"][part] == pytest.approx(error, abs=1e-9)

    # A structural edit rebuilds through an .inp; the session still knows its project.
    await tools("session", action="reset", session_id="project")
    await tools(
        "edit",
        session_id="project",
        action="add",
        kind="node",
        ids=["N9"],
        type="JUNCTION",
        properties={"invert_elev": 5.0},
    )
    state = await tools("session", action="reset", session_id="project")
    assert state["files"]["project"] == saved["path"]
    assert state["counts"]["node"] == source["counts"]["node"] + 1

    with pytest.raises(ToolError, match="reads .inp models only"):
        await tools("open_model", path=saved["path"], session_id="p2", mode="period")
    with pytest.raises(ToolError, match="not 'report.txt'"):
        (output_dir / "report.txt").write_text("text")
        await tools("open_model", path="report.txt", session_id="p3")
