"""Failure paths and edge cases of the core tools, on the real engine."""

from __future__ import annotations

from datetime import date, time

import numpy as np
import pytest
from fastmcp.exceptions import ToolError

from openswmm_mcp import catalog as cat


def test_parse_target_keeps_dots_in_ids():
    assert cat.parse_target("node:MH.1.outfall") == ("node.outfall", "MH.1")
    assert cat.parse_target("node:MH.1") == ("node", "MH.1")
    assert cat.parse_target("node:J1.stats") == ("node.stats", "J1")
    assert cat.parse_target("forcing") == ("forcing", None)


def test_to_json_numpy_scalars_and_dates():
    assert cat.to_json(np.bool_(True)) is True
    assert cat.to_json(np.array(2.5)) == 2.5
    assert cat.to_json(date(2024, 6, 1)) == "2024-06-01"
    assert cat.to_json(time(12, 30)) == "12:30:00"


def test_to_json_array_without_rows():
    """A method that returns (0, n) rows, as a mesh without a refinement tree does."""
    assert cat.to_json(np.zeros((0, 3), dtype=np.int32)) == []
    assert cat.to_json((np.zeros((0, 3)), np.ones((1, 2)))) == [[], [[1.0, 1.0]]]


async def test_failed_edit_then_run_rebuilds(tools, inp_path):
    await tools("open_model", path=inp_path)
    with pytest.raises(ToolError):  # N9 is added, then the duplicate J1 fails
        await tools(
            "edit",
            session_id="default",
            action="add",
            kind="node",
            ids=["N9", "J1"],
            type="JUNCTION",
        )
    ran = await tools("run", session_id="default")
    assert ran["finished"]


async def test_reset_keeps_edits_and_clone_resumes(tools, inp_path):
    await tools("open_model", path=inp_path)
    await tools(
        "set",
        session_id="default",
        kind="link",
        changes=[{"id": "C1", "field": "roughness", "value": 0.02}],
    )
    await tools("run", session_id="default", until="+3h")
    source = await tools("session", action="state", session_id="default")
    clone = await tools("session", action="clone", session_id="default", new_session_id="c")
    assert clone["start"] == source["current_time"]
    with pytest.raises(ToolError, match="exists"):
        await tools("session", action="clone", session_id="default", new_session_id="c")

    await tools("run", session_id="default")
    reset = await tools("session", action="reset", session_id="default")
    assert reset["state"] == "OPENED"
    got = await tools("get", session_id="default", kind="link", fields=["roughness"], ids=["C1"])
    assert got["columns"]["roughness"][0] == pytest.approx(0.02)
    with pytest.raises(ToolError, match="no finished results"):
        await tools("timeseries", source="default", kind="node", ids=["J1"], variable="depth")


async def test_xsect_from_link_matches_constructor(tools, inp_path):
    await tools("open_model", path=inp_path)
    fields = ["xsect.shape", "xsect.g1", "xsect.g2", "xsect.g3", "xsect.g4"]
    xs = await tools("get", session_id="default", kind="link", fields=fields, ids=["C1"])
    shape, *geoms = (xs["columns"][f][0] for f in fields)
    built = await tools(
        "inspect",
        session_id="default",
        target="xsect",
        method="area",
        args={"shape": shape, "units": "US", "depth": 0.5}
        | {f"geom{i}": g for i, g in enumerate(geoms, start=1)},
    )
    linked = await tools(
        "inspect",
        session_id="default",
        target="xsect",
        method="area",
        args={"from": {"method": "from_link", "link": "C1"}, "depth": 0.5},
    )
    assert linked["result"] == pytest.approx(built["result"]) and built["result"] > 0


async def test_dotted_ids_address_elements(tools):
    await tools("open_model", session_id="m")
    await tools(
        "edit",
        session_id="m",
        action="add",
        kind="node",
        ids=["MH.1"],
        type="OUTFALL",
        properties={"invert_elev": 1.0},
    )
    await tools(
        "set",
        session_id="m",
        kind="node.outfall",
        changes=[{"id": "MH.1", "field": "type", "value": "FIXED"}],
    )
    await tools(
        "call",
        session_id="m",
        target="node:MH.1.outfall",
        method="set_stage",
        args={"stage": 2.0},
    )
    got = await tools("get", session_id="m", kind="node", fields=["outfall.param"], ids=["MH.1"])
    assert got["columns"]["outfall.param"] == [2.0]
    found = await tools("find", session_id="m", kind="node", pattern=r"^MH\.")
    assert found["ids"] == ["MH.1"]


async def test_bad_inputs_are_tool_errors(tools, inp_path, output_dir):
    await tools("open_model", path=inp_path)
    with pytest.raises(ToolError, match="Bad pattern"):
        await tools("find", session_id="default", kind="node", pattern="(")
    await tools("run", session_id="default")
    with pytest.raises(ToolError, match="ISO datetime"):
        await tools(
            "timeseries",
            source="default",
            kind="node",
            ids=["J1"],
            variable="depth",
            start="yesterday",
        )
    bad = output_dir / "observed.csv"
    bad.write_text("time,J1\nnot-a-date,1.0\n")
    with pytest.raises(ToolError, match="observed CSV"):
        await tools("compare", a=str(bad), b="default", kind="node", variable="depth")


async def test_export_a_service(tools, inp_path):
    await tools("open_model", path=inp_path)
    await tools("run", session_id="default")
    fields = await tools("get", session_id="default", kind="options", fields=["routing_step"])
    exported = await tools(
        "export",
        session_id="default",
        path="options.csv",
        kind="options",
        fields=["routing_step"],
    )
    assert exported["rows"] == 1 and exported["columns"] == ["routing_step"]
    assert fields["values"]["routing_step"] is not None


def test_refusals_are_logged_as_one_line():
    """FastMCP logs every ToolError with a traceback; a refusal needs one line."""
    import logging
    import sys

    from openswmm_mcp.dependencies import _RefusalsAsOneLine

    try:
        raise ToolError("[VALIDATION_ERROR] Missing argument 'node'")
    except ToolError:
        record = logging.LogRecord(
            "fastmcp.server.server",
            logging.ERROR,
            __file__,
            1,
            "Error calling tool %r",
            ("call",),
            sys.exc_info(),
        )
    assert _RefusalsAsOneLine().filter(record)
    assert record.exc_info is None and record.levelno == logging.INFO
    assert record.getMessage() == (
        "Error calling tool 'call': [VALIDATION_ERROR] Missing argument 'node'"
    )


async def test_inspect_refuses_a_method_that_changes_something(tools, inp_path):
    await tools("open_model", path=inp_path)
    inflow = {"node": "J1", "value": 2.5}
    with pytest.raises(
        ToolError, match=r"forcing.node_lat_inflow has the effect 'write': use call"
    ):
        await tools(
            "inspect", session_id="default", target="forcing", method="node_lat_inflow", args=inflow
        )
    with pytest.raises(ToolError, match=r"spatial.node_coords only reads: use inspect"):
        await tools("call", session_id="default", target="spatial", method="node_coords")
    coords = await tools("inspect", session_id="default", target="spatial", method="node_coords")
    assert coords["result"] and "truncated" not in coords


async def test_an_array_past_the_limit_is_reported_as_truncated(tools, inp_path):
    from openswmm_mcp import catalog as cat

    await tools("open_model", path=inp_path)
    section = {"shape": "CIRCULAR", "geom1": 1.0, "units": "US"}

    async def areas(count: int) -> dict:
        depths = [0.5 * i / count for i in range(count)]
        return await tools(
            "inspect",
            session_id="default",
            target="xsect",
            method="area",
            args=section | {"depth": depths},
        )

    whole = await areas(cat.MAX_ARRAY)
    assert len(whole["result"]) == cat.MAX_ARRAY and "truncated" not in whole
    cut = await areas(cat.MAX_ARRAY + 1)
    assert len(cut["result"]) == cat.MAX_ARRAY and cut["truncated"] is True


async def test_long_results_are_read_page_by_page(tools, inp_path):
    await tools("open_model", path=inp_path)
    depths = [0.5 * i / 2500 for i in range(2500)]
    args = {"shape": "CIRCULAR", "geom1": 1.0, "units": "US", "depth": depths}

    async def areas(**page) -> dict:
        return await tools(
            "inspect", session_id="default", target="xsect", method="area", args=args, **page
        )

    first = await areas()
    assert (len(first["result"]), first["next_offset"]) == (cat.MAX_ARRAY, cat.MAX_ARRAY)
    rest = await areas(offset=first["next_offset"])
    assert len(rest["result"]) == 500 and "next_offset" not in rest and "truncated" not in rest
    whole = await areas(limit=2500)
    assert whole["result"] == first["result"] + rest["result"] and "truncated" not in whole
    with pytest.raises(ToolError, match="offset must be"):
        await areas(offset=-1)


def test_page_reads_tuples_records_and_mappings():
    times, values = np.arange(5), np.arange(5) * 2.0
    (some, others), after = cat.page((times, values), 2, 2)
    assert (list(some), list(others), after) == ([2, 3], [4.0, 6.0], 4)
    record, after = cat.page({"unit": "ft", "x": [1, 2, 3], "y": [[1], [2, 3]]}, 1, 2)
    assert record == {"unit": "ft", "x": [2, 3], "y": [[2, 3]]} and after is None
    assert cat.page({"a": 1, "b": 2, "c": 3}, 0, 2) == ({"a": 1, "b": 2}, 2)
    assert cat.page("text", 0, 1) == ("text", None)
    assert cat.page(("a", "b", "c"), 1, 1) == (("b",), 2)


async def test_get_pages_the_arrays_of_a_service(tools, inp_path):
    await tools("open_model", path=inp_path)
    whole = await tools("get", session_id="default", kind="nodes", fields=["ids"])
    assert len(whole["values"]["ids"]) == 12 and "next_offset" not in whole
    page = await tools("get", session_id="default", kind="nodes", fields=["ids"], limit=3, offset=1)
    assert page["values"]["ids"] == whole["values"]["ids"][1:4] and page["next_offset"] == 4
    rows = await tools("get", session_id="default", kind="node", fields=["invert_elev"], limit=5)
    assert (len(rows["ids"]), rows["next_offset"], rows["total"]) == (5, 5, 12)


async def _flagged(session_manager, session_id="m") -> bool:
    return (await session_manager.get(session_id)).structure_edited


async def test_only_structural_methods_rebuild_the_model(session_manager, inp_path):
    """The catalog's effect decides, not the method's name, and a dry run changes nothing."""
    from openswmm_mcp.tools import access, model
    from tests.unit._base import MockContext

    ctx = MockContext(session_manager)
    await model.open_model(ctx, inp_path, "m")
    units = {"new_units": 3, "convert": True}
    await access.call(ctx, "m", "editor", "change_flow_units", units | {"dry_run": True})
    await access.call(ctx, "m", "builder", "add_node", {"node_id": "B1", "node_type": 0})
    await access.call(ctx, "m", "options", "set_item", {"key": "ALLOW_PONDING", "value": "YES"})
    assert not await _flagged(session_manager)
    with pytest.raises(ToolError, match="Missing argument 'key'"):
        await access.call(ctx, "m", "options", "delete_item", {})
    assert not await _flagged(session_manager)
    await access.call(ctx, "m", "userflags", "set_item", {"key": "F", "value": 1.0})
    await access.call(ctx, "m", "userflags", "delete_item", {"key": "F"})
    assert await _flagged(session_manager)


async def test_a_rename_rebuilds_the_model_through_either_tool(tools, session_manager, inp_path):
    from openswmm_mcp.tools import access, model
    from tests.unit._base import MockContext

    ctx = MockContext(session_manager)
    await model.open_model(ctx, inp_path, "edit")
    await model.edit(ctx, "edit", "rename", "node", ["J1"], new_id="JX")
    await model.open_model(ctx, inp_path, "call")
    await access.call(ctx, "call", "nodes", "rename", {"key": "J1", "new_id": "JX"})
    for session_id in ("edit", "call"):
        assert await _flagged(session_manager, session_id), session_id

    await tools("open_model", path=inp_path)
    await tools("edit", session_id="default", action="rename", kind="node", ids=["J1"], new_id="JX")
    assert (await tools("run", session_id="default"))["finished"]
    assert "JX" in (await tools("find", session_id="default", kind="node"))["ids"]


async def test_the_builder_survives_a_reset(tools, inp_path):
    await tools("open_model", path=inp_path)
    node = {"node_id": "B1", "node_type": 0}
    await tools("call", session_id="default", target="builder", method="add_node", args=node)
    await tools("session", action="reset", session_id="default")
    again = await tools(
        "call",
        session_id="default",
        target="builder",
        method="pop_last_node",
        args={"node_id": "B1"},
    )
    assert again["result"] in (None, 0)


async def test_deleting_tables_reports_the_ones_in_use(tools, inp_path):
    await tools("open_model", path=inp_path)
    for curve in ("USED", "FREE"):
        await tools(
            "call",
            session_id="default",
            target="tables",
            method="add_curve",
            args={"curve_id": curve, "curve_type": 1},
        )
    index = await tools("find", session_id="default", kind="table")
    await tools(
        "edit",
        session_id="default",
        action="add",
        kind="node",
        ids=["ST"],
        type="STORAGE",
        properties={"storage.curve": index["ids"].index("USED")},
    )
    gone = await tools(
        "edit", session_id="default", action="delete", kind="table", ids=["USED", "FREE"]
    )
    used, free = gone["results"]
    assert "in use" in used["refused"]
    assert used["users"] == [{"kind": "node", "id": "ST", "field": "storage_curve"}]
    assert free == {"id": "FREE", "impact": []}
    left = await tools("find", session_id="default", kind="table")
    assert "USED" in left["ids"] and "FREE" not in left["ids"]


async def test_a_refused_property_does_not_hide_the_others(tools, inp_path):
    """A weir has no roughness: the setter refuses it, and ``set`` reports the same."""
    await tools("open_model", path=inp_path)
    added = await tools(
        "edit",
        session_id="default",
        action="add",
        kind="link",
        ids=["W1"],
        type="WEIR",
        properties={"from_node": "J1", "to_node": "J2", "roughness": 0.01, "offset_up": 1.5},
    )
    (weir,) = added["results"]
    assert weir["set"] == {"offset_up": 1.5}
    assert "BadParamError" in weir["errors"]["roughness"]
    ends = await tools(
        "get", session_id="default", kind="link", fields=["from_node", "to_node"], ids=["W1"]
    )
    assert [c[0] for c in ends["columns"].values()] == ["J1", "J2"]
    change = {"id": "W1", "field": "roughness", "value": 0.01}
    refused = await tools("set", session_id="default", kind="link", changes=[change])
    assert not refused["results"][0]["ok"]
    assert "BadParamError" in refused["results"][0]["error"]


def test_a_plugin_is_named_by_its_file_or_its_id(tmp_path):
    def plugin(value: str) -> str:
        return cat.coerce(value, "str", "path_or_id", tmp_path)

    assert plugin("org.hydrocouple.openswmm.plugins.hdf5") == (
        "org.hydrocouple.openswmm.plugins.hdf5"
    )
    assert plugin("lib/mine.dylib") == str((tmp_path / "lib/mine.dylib").resolve())


async def test_flow_units_change_in_place(tools, inp_path):
    """Restated, the model is the same model; kept, the same numbers in other units."""
    await tools("open_model", path=inp_path)

    async def units(type_=None, **options) -> dict:
        return await tools(
            "edit", session_id="default", action="change_units", type=type_, **options
        )

    async def node() -> tuple[float, str]:
        table = await tools(
            "get", session_id="default", kind="node", fields=["max_depth"], ids=["J1"]
        )
        option = await tools(
            "inspect",
            session_id="default",
            target="options",
            method="get_item",
            args={"key": "FLOW_UNITS"},
        )
        return table["columns"]["max_depth"][0], option["result"]

    depth, before = await node()
    assert before == "CFS"
    tried = await units("CMS", dry_run=True)
    assert tried["values_changed"] > 0 and await node() == (depth, "CFS")
    done = await units("CMS")
    assert done["values_changed"] == tried["values_changed"] and "refused" not in done
    metric, option = await node()
    assert (metric, option) == (pytest.approx(depth * 0.3048, rel=1e-6), "CMS")
    kept = await units("LPS", convert=False)
    assert kept["reloaded"] and await node() == (metric, "LPS")
    assert (await tools("run", session_id="default"))["finished"]
    with pytest.raises(ToolError, match="change_units needs type"):
        await units()
    with pytest.raises(ToolError, match="delete needs kind and ids"):
        await tools("edit", session_id="default", action="delete", kind="node")


async def test_keeping_the_numbers_of_a_project_is_refused_with_the_way_out(tools, inp_path):
    await tools("open_model", path=inp_path, session_id="inp")
    saved = await tools("save", session_id="inp", path="project.gpkg")
    await tools("open_model", path=saved["path"], session_id="p")
    change = {"session_id": "p", "action": "change_units", "type": "CMS", "convert": False}
    assert "session(action='reset')" in (await tools("edit", **change))["refused"]
    await tools("session", action="reset", session_id="p")
    assert "refused" not in await tools("edit", **change)


async def test_input_errors_name_their_section_and_line(tools, inp_path):
    """Both ways of opening a bad file locate its errors; the list can be read again."""
    from pathlib import Path

    inp = Path(inp_path)
    rows = "".join(f"BAD{n}  abc  4  0  0  0\n" for n in range(60))
    text = inp.read_text().replace("[JUNCTIONS]\n", f"[JUNCTIONS]\n{rows}", 1)
    inp.write_text(text)
    first = text[: text.index("BAD0 ")].count("\n") + 1

    with pytest.raises(ToolError, match=rf"\[JUNCTIONS\] line {first}: ERROR 211"):
        await tools("open_model", path=inp_path)
    opened = await tools("open_model", path=inp_path, lenient=True)
    error = opened["errors"][0]
    assert (error["section"], error["line"]) == ("JUNCTIONS", first)
    assert error["message"].startswith("ERROR 211")
    assert (len(opened["errors"]), opened["next_offset"]) == (50, 50)
    assert opened["error_count"] >= 60
    rest = await tools(
        "session", action="state", session_id="default", offset=50, limit=opened["error_count"]
    )
    assert len(rest["errors"]) == opened["error_count"] - 50 and "next_offset" not in rest
