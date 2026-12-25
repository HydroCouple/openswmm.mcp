"""Scenarios, revisions and patches of a GeoPackage project, through the ``scenario`` tool.

Projects, patches and exports land in ``tests/_output/test_scenario/`` for review.
"""

from __future__ import annotations

import contextlib
import getpass
import json
import shutil
import sqlite3
from typing import get_args, get_type_hints

import pytest
from fastmcp.exceptions import ToolError
from openswmm.engine import GeoPackage, History

from openswmm_mcp import journal
from openswmm_mcp.tools import scenario as module


@pytest.fixture
async def project(tools, inp_path, output_dir) -> str:
    """A project file holding the sample model, open as session "p"."""
    await tools("open_model", path=inp_path, session_id="source")
    saved = await tools("save", session_id="source", path="project.gpkg")
    await tools("session", action="close", session_id="source")
    await tools("open_model", path=saved["path"], session_id="p")
    return saved["path"]


async def _depth(tools, session_id="p", node="J1") -> float:
    table = await tools("get", session_id=session_id, kind="node", fields=["max_depth"], ids=[node])
    return table["columns"]["max_depth"][0]


async def _deepen(tools, value, session_id="p", node="J1") -> None:
    change = {"id": node, "field": "max_depth", "value": value}
    done = await tools("set", session_id=session_id, kind="node", changes=[change])
    assert done["results"][0]["ok"], done


async def test_a_scenario_from_edit_to_patch_to_provenance(tools, project, output_dir):
    """Plan 3.5: open, edit, commit, switch, compare, patch, apply elsewhere, export."""

    async def scenario(action, session_id="p", **arguments) -> dict:
        return await tools("scenario", session_id=session_id, action=action, **arguments)

    before = await _depth(tools)
    other = output_dir / "other.gpkg"
    shutil.copy(project, other)

    # The base, then a second scenario with one edit.
    base = await scenario("commit", message="Existing system")
    assert base["changed"] and not base["status"]["dirty"]
    main = base["status"]["scenario"]
    await scenario("create", name="deeper", message="Deepen J1")
    await scenario("switch", ref="deeper")
    await _deepen(tools, before + 2)
    status = await scenario("status")
    assert status["unsaved_edits"] and not status["status"]["dirty"]  # only in the session yet
    done = await scenario("commit", message="Deepen J1 by 2")
    assert done["changed"] and "unsaved_edits" not in done
    assert not (await scenario("commit", message="Nothing new"))["changed"]

    # Who committed is the server's user and journal, not something the caller says.
    log = await scenario("log")
    assert log["items"][0]["message"] == "Deepen J1 by 2"
    assert log["items"][0]["author"] == getpass.getuser()
    assert log["items"][0]["agent_session"].startswith("jr_")
    assert log["items"][0]["app"].startswith("openswmm.mcp ")
    assert (await scenario("log", limit=1))["next_offset"] == 1

    # Switching gives the session the other scenario's model.
    back = await scenario("switch", ref=main)
    assert back["status"]["scenario"] == main and back["model"]["counts"]
    assert await _depth(tools) == before
    changes = await scenario("compare", ref=main, to_ref="deeper")
    (change,) = changes["items"]
    assert (change["object_id"], change["column_name"]) == ("J1", "max_depth")
    assert float(change["new_value"]) == before + 2

    # The change as a patch, applied to another copy of the project.
    patch = await scenario("patch_create", path="deeper.swmmpatch", ref=main, to_ref="deeper")
    text = (await scenario("patch_text", ref=main, to_ref="deeper"))["text"]
    assert "J1" in text and (output_dir / "deeper.swmmpatch").is_file()
    # Against its own from revision, which this project's history holds.
    own = await scenario("check_patch", path=patch["path"], mode="three_way")
    assert (own["clean"], own["conflicts"]) == (1, 0)
    await tools("open_model", path=str(other), session_id="o")
    check = await scenario("check_patch", "o", path=patch["path"])
    assert (check["clean"], check["conflicts"], check["applied"]) == (1, 0, False)
    assert await _depth(tools, "o") == before
    applied = await scenario("apply_patch", "o", path=patch["path"], message="Take deeper")
    assert applied["applied"] and applied["revision_id"] and not applied["status"]["dirty"]
    assert await _depth(tools, "o") == before + 2
    assert (await tools("run", session_id="o"))["finished"]

    # What each project knows about itself, as files.
    old = await tools(
        "export", session_id="p", path="deeper.inp", format="inp_revision", ref="deeper"
    )
    await tools("open_model", path=old["path"], session_id="i")
    assert await _depth(tools, "i") == before + 2
    prov = await tools("export", session_id="o", path="prov.json", format="prov")
    assert "entity" in json.loads((output_dir / "prov.json").read_text()), prov


async def test_reverting_a_commit_gives_the_session_the_old_model(tools, project):
    before = await _depth(tools)
    await tools("scenario", session_id="p", action="commit", message="Base")
    await _deepen(tools, before + 1)
    bad = await tools("scenario", session_id="p", action="commit", message="A mistake")
    undone = await tools("scenario", session_id="p", action="revert", ref=bad["revision_id"])
    assert undone["model"] and await _depth(tools) == before
    log = await tools("scenario", session_id="p", action="log")
    assert log["total"] >= 3


async def test_merging_a_scenario_and_answering_its_conflict(tools, project):
    """Both scenarios deepen J1, one also J2: J2 merges by itself, J1 needs an answer."""

    async def scenario(action, **arguments) -> dict:
        return await tools("scenario", session_id="p", action=action, **arguments)

    before = await _depth(tools)
    main = (await scenario("commit", message="Base"))["status"]["scenario"]
    await scenario("create", name="deeper")
    await scenario("switch", ref="deeper")
    await _deepen(tools, before + 2)
    await _deepen(tools, 3.0, node="J2")
    await scenario("commit", message="Deepen J1 by 2, J2 to 3")
    await scenario("switch", ref=main)
    await _deepen(tools, before + 1)
    await scenario("commit", message="Deepen J1 by 1")

    checked = (await scenario("merge_check", ref="deeper"))["merge"]
    assert (checked["open"], checked["written"], checked["refused"]) == (1, False, "conflict")
    with pytest.raises(ToolError, match="not_found"):
        await scenario("merge")  # a check starts no merge
    started = (await scenario("merge", ref="deeper"))["merge"]
    assert (started["open"], started["written"], started["refused"]) == (1, False, "conflict")
    (conflict,) = started["conflicts"]["items"]
    assert conflict["seq"] == checked["conflicts"]["items"][0]["seq"]
    assert (conflict["object_id"], conflict["column_name"]) == ("J1", "max_depth")
    assert (float(conflict["ours"]), float(conflict["theirs"])) == (before + 1, before + 2)
    assert (await scenario("merge"))["merge"]["open"] == 1  # the merge in progress
    assert await _depth(tools) == before + 1  # nothing is written while a conflict is open

    answered = await scenario("resolve", resolutions={str(conflict["seq"]): "theirs"})
    assert (answered["merge"]["open"], answered["merge"]["written"]) == (0, True)
    assert answered["model"]["counts"]  # the session holds the combined model
    assert (await _depth(tools), await _depth(tools, node="J2")) == (before + 2, 3.0)
    done = await scenario("commit", message="Take deeper")
    assert done["changed"] and (await scenario("log"))["items"][0]["kind"] == "merge"
    assert (await scenario("merge", ref="deeper"))["merge"] is None  # nothing left to combine


async def test_a_patch_series_carries_revisions_to_another_project(tools, project, output_dir):
    """Two revisions of one value, as a series in a folder, applied to a copy of the base."""

    async def scenario(action, session_id="p", **arguments) -> dict:
        return await tools("scenario", session_id=session_id, action=action, **arguments)

    before = await _depth(tools)
    other = output_dir / "series_target.gpkg"
    shutil.copy(project, other)
    base = (await scenario("commit", message="Base"))["revision_id"]
    await _deepen(tools, before + 1)
    await scenario("commit", message="Deepen J1 by 1")
    await _deepen(tools, before + 2)
    await scenario("commit", message="Deepen J1 by 2")
    folder = output_dir / "series"
    shutil.rmtree(folder, ignore_errors=True)
    made = await scenario("patch_create_series", path="series", ref=base)
    assert (made["written"], made["skipped"]) == (2, 0)
    assert [p["status"] for p in made["patches"]] == ["written", "written"]
    assert sorted(f.name for f in folder.iterdir()) == [
        "0001-deepen-j1-by-1.swmmpatch",
        "0002-deepen-j1-by-2.swmmpatch",
    ]

    await tools("open_model", path=str(other), session_id="o")
    check = await scenario("check_patch_series", "o", path=made["path"])
    assert [p["status"] for p in check["patches"]] == ["clean", "clean"]
    assert [(c["patch"], c["index"]) for c in check["changes"]["items"]] == [(1, 0), (2, 1)]
    assert await _depth(tools, "o") == before  # a check writes nothing
    applied = await scenario("apply_patch_series", "o", path=made["path"])
    assert applied["written"] == 2 and not applied["status"]["dirty"]
    assert applied["model"]["counts"]  # the session holds the series' model
    assert await _depth(tools, "o") == before + 2
    log = (await scenario("log", "o"))["items"]
    assert [(r["kind"], r["message"], r["patch_author"]) for r in log[:2]] == [
        ("patch", "Deepen J1 by 2", getpass.getuser()),
        ("patch", "Deepen J1 by 1", getpass.getuser()),
    ]
    again = await scenario("apply_patch_series", "o", path=made["path"])
    assert again["written"] == 0  # each patch is recorded as applied on this line
    assert [p["status"] for p in again["patches"]] == ["already", "already"]


async def test_a_patch_finds_a_renamed_node_by_location(tools, inp_path, project, output_dir):
    """A patch made on J1 applies to a project that calls it MH-1, matched where it lies."""

    async def scenario(action, session_id="p", **arguments) -> dict:
        return await tools("scenario", session_id=session_id, action=action, **arguments)

    before = await _depth(tools)
    base = (await scenario("commit", message="Base"))["revision_id"]
    await _deepen(tools, before + 1)
    await scenario("commit", message="Deepen J1 by 1")
    made = await scenario("patch_create", path="deepen.swmmpatch", ref=base)

    # The other project is the same model with J1 named MH-1, at the same place.
    await tools("open_model", path=inp_path, session_id="copy")
    await tools("edit", session_id="copy", action="rename", kind="node", ids=["J1"], new_id="MH-1")
    renamed = await tools("save", session_id="copy", path="renamed.gpkg")
    await tools("session", action="close", session_id="copy")
    await tools("open_model", path=renamed["path"], session_id="o")

    plain = await scenario("check_patch", "o", path=made["path"])
    assert plain["conflicts"] == 1  # J1 is missing
    check = await scenario(
        "check_patch", "o", path=made["path"], match_tolerance=1.0, write_map="ids.csv"
    )
    (change,) = check["changes"]["items"]
    assert (change["status"], change["target_id"], change["matched_by"]) == (
        "clean",
        "MH-1",
        "location",
    )
    assert change["match_distance"] == 0.0
    assert "\nnode,J1,MH-1\n" in (output_dir / "ids.csv").read_text(encoding="utf-8")
    applied = await scenario(
        "apply_patch", "o", path=made["path"], match_tolerance=1.0, message="Deepen MH-1"
    )
    assert applied["written"] == 1
    assert await _depth(tools, "o", "MH-1") == before + 1
    with pytest.raises(ToolError, match="VALIDATION_ERROR"):
        await scenario("check_patch_series", "o", path=made["path"], write_map="ids.csv")


async def test_updating_scenarios_from_their_source_and_undoing_it(tools, project):
    async def scenario(action, **arguments) -> dict:
        return await tools("scenario", session_id="p", action=action, **arguments)

    before = await _depth(tools)
    main = (await scenario("commit", message="Base"))["status"]["scenario"]
    await scenario("create", name="alt")
    await scenario("switch", ref="alt")
    await _deepen(tools, 3.0, node="J2")
    await scenario("commit", message="Deepen J2")
    await scenario("switch", ref=main)
    await _deepen(tools, before + 1)
    await scenario("commit", message="Deepen J1")

    planned = await scenario("update_from", ref=main, dry_run=True)
    (alt,) = planned["scenarios"]
    assert (alt["name"], alt["outcome"], planned["batch"]) == ("alt", "clean", None)
    assert [c["index"] for c in alt["changes"]["items"]] == list(range(alt["changes"]["total"]))

    updated = await scenario("update_from", ref=main, targets=["alt"])
    assert updated["batch"].startswith("update:") and updated["scenarios"][0]["revision_id"]
    await scenario("switch", ref="alt")
    assert (await _depth(tools), await _depth(tools, node="J2")) == (before + 1, 3.0)

    await scenario("switch", ref=main)
    await scenario("update_undo", ref=updated["batch"])
    await scenario("switch", ref="alt")
    assert (await _depth(tools), await _depth(tools, node="J2")) == (before, 3.0)
    with pytest.raises(ToolError, match=r'keyed by "<scenario>:<change index>"'):
        await scenario("update_from", ref=main, resolutions={"alt": "source"})


async def test_a_scenario_that_follows_baseline_moves_with_its_commits(tools, project):
    """set_follow: a commit of main rebases alt in the same call; the result says so."""

    async def scenario(action, **arguments) -> dict:
        return await tools("scenario", session_id="p", action=action, **arguments)

    before = await _depth(tools)
    main = (await scenario("commit", message="Base"))["status"]["scenario"]
    await scenario("create", name="alt")
    await scenario("switch", ref="alt")
    await _deepen(tools, 3.0, node="J2")
    await scenario("commit", message="Deepen J2")
    await scenario("set_follow", name="alt", ref=main)
    refs = {r["name"]: r["follows"] for r in (await scenario("refs"))["items"]}
    assert refs == {"alt": main, main: None}

    await scenario("switch", ref=main)
    await _deepen(tools, before + 1)
    committed = await scenario("commit", message="Deepen J1")
    follow = committed["follow"]
    assert follow["batch"].startswith("follow:")
    ((name, outcome),) = [(f["name"], f["outcome"]) for f in follow["scenarios"]]
    assert (name, outcome) == ("alt", "clean")
    await scenario("switch", ref="alt")
    assert (await _depth(tools), await _depth(tools, node="J2")) == (before + 1, 3.0)

    await scenario("update_undo", ref=follow["batch"])
    await scenario("switch", ref="alt")
    assert await _depth(tools) == before
    await scenario("set_follow", name="alt")
    assert {r["name"]: r["follows"] for r in (await scenario("refs"))["items"]}["alt"] is None
    with pytest.raises(ToolError, match="set_follow needs name"):
        await scenario("set_follow", ref=main)


async def test_prune_frees_an_old_model_and_switch_refuses_it(tools, project):
    """prune_check lists the stored models nothing needs and writes nothing; prune frees them."""

    async def scenario(action, **arguments) -> dict:
        return await tools("scenario", session_id="p", action=action, **arguments)

    base = (await scenario("commit", message="Base"))["revision_id"]
    await _deepen(tools, 11.0)
    await scenario("commit", message="Deepen J1")
    check = (await scenario("prune_check"))["prune"]
    assert [r["revision_id"] for r in check["revisions"]] == [base]
    assert check["snapshots"] == 1 and check["model_rows"] > 0 and check["runs"] == []
    assert (await scenario("prune_check"))["prune"]["snapshots"] == 1  # nothing was written
    done = (await scenario("prune"))["prune"]
    assert [r["message"] for r in done["revisions"]] == ["Base"]
    with pytest.raises(ToolError, match="pruned"):
        await scenario("switch", ref=base, on_dirty="discard")
    assert (await scenario("prune"))["prune"]["snapshots"] == 0


async def test_status_lists_the_saved_objects_unlike_the_base(tools, project):
    """status: changed_objects names what the saved model changed since its base."""

    async def scenario(action, **arguments) -> dict:
        return await tools("scenario", session_id="p", action=action, **arguments)

    await scenario("commit", message="Base")
    assert (await scenario("status"))["changed_objects"] == {"total": 0, "items": []}
    await _deepen(tools, 11.0)
    # The deeper J1 is not saved to the project yet.
    assert (await scenario("status"))["changed_objects"]["total"] == 0
    await scenario("journal_append", message="Deepened J1", kinds=["node"], ids=["J1"])
    (changed,) = (await scenario("status"))["changed_objects"]["items"]
    assert (changed["object_kind"], changed["object_id"], changed["change"]) == (
        "node",
        "J1",
        "modified",
    )
    assert changed["tables"] and changed["first_at"].endswith("Z")
    await scenario("commit", message="Deepen J1")
    assert (await scenario("status"))["changed_objects"]["total"] == 0


async def test_attachments_and_journal_entries_of_a_revision(tools, project):
    async def scenario(action, **arguments) -> dict:
        return await tools("scenario", session_id="p", action=action, **arguments)

    await scenario("commit", message="Base")
    await scenario("attach", name="view", content='{"zoom": 3}')
    await scenario("attach", name="view", content='{"zoom": 4}')  # replaces the first
    (view,) = (await scenario("attachments"))["items"]
    assert (view["kind"], view["content"]) == ("view", '{"zoom": 4}')
    assert view["actor"] == getpass.getuser()
    assert (await scenario("attachments", name="notes"))["total"] == 0
    with pytest.raises(ToolError, match="attach needs content"):
        await scenario("attach", name="view")

    await _deepen(tools, 9.0)
    await scenario("journal_append", message="Deepened J1", kinds=["node"], ids=["J1"])
    (entry,) = (await scenario("journal"))["items"]  # not in a revision yet
    assert entry["description"] == "Deepened J1" and entry["revision_id"] is None
    done = await scenario("commit", message="Deepen J1")
    assert (await scenario("journal"))["total"] == 0
    (kept,) = (await scenario("journal", ref=done["status"]["scenario"]))["items"]
    assert kept["revision_id"] == done["revision_id"]


async def test_structural_edits_are_committed_too(tools, project):
    base = await tools("scenario", session_id="p", action="commit", message="Base")
    await tools(
        "edit",
        session_id="p",
        action="add",
        kind="node",
        ids=["N9"],
        type="JUNCTION",
        properties={"invert_elev": 5.0},
    )
    done = await tools("scenario", session_id="p", action="commit", message="Add N9")
    assert done["changed"]
    span = {"ref": base["revision_id"], "to_ref": done["revision_id"]}
    changes = await tools("scenario", session_id="p", action="compare", **span)
    assert {(c["object_id"], c["change"]) for c in changes["items"]} == {("N9", "added")}


async def test_switching_keeps_or_drops_uncommitted_edits_as_told(tools, project):
    before = await _depth(tools)
    base = await tools("scenario", session_id="p", action="commit", message="Base")
    await tools("scenario", session_id="p", action="create", name="alt")
    main = base["status"]["scenario"]
    await _deepen(tools, before + 1)
    await tools("scenario", session_id="p", action="commit", message="Deepen J1")
    await _deepen(tools, before + 3)
    with pytest.raises(ToolError, match=r"INVALID_STATE.*reason: dirty"):
        await tools("scenario", session_id="p", action="switch", ref="alt")
    assert await _depth(tools) == before + 3  # refused: the session keeps its edits
    await tools("scenario", session_id="p", action="switch", ref="alt", on_dirty="discard")
    assert await _depth(tools) == before

    # A new scenario at the same revision takes uncommitted edits with it.
    await _deepen(tools, before + 4)
    await tools("scenario", session_id="p", action="create", name="aside")
    moved = await tools("scenario", session_id="p", action="switch", ref="aside")
    assert moved["status"]["dirty"] and await _depth(tools) == before + 4
    await tools("scenario", session_id="p", action="commit", message="Set aside")
    await tools("scenario", session_id="p", action="switch", ref=main)
    assert await _depth(tools) == before + 1
    await tools("scenario", session_id="p", action="switch", ref="aside")
    assert await _depth(tools) == before + 4


async def test_another_programs_changes_are_not_overwritten(tools, project, output_dir):
    """SWMMVis or the command line may save the same project between two calls."""
    await tools("scenario", session_id="p", action="commit", message="Base")
    await tools("open_model", path=project, session_id="vis")
    await _deepen(tools, 20.0, "vis")
    await tools("save", session_id="vis", path=project)
    await _deepen(tools, 30.0, "p", "J2")
    for tool, arguments in (
        ("scenario", {"action": "commit", "message": "Mine"}),
        ("save", {"path": project}),
    ):
        with pytest.raises(ToolError, match="STALE_OBJECT.*changed by another program"):
            await tools(tool, session_id="p", **arguments)
    assert (await tools("save", session_id="p", path="mine.gpkg"))["path"]
    await tools("session", action="close", session_id="p")
    await tools("open_model", path=project, session_id="p")
    assert await _depth(tools) == 20.0


async def test_a_conflicting_patch_changes_nothing_until_answered(tools, project, output_dir):
    before = await _depth(tools)
    other = output_dir / "other.gpkg"
    shutil.copy(project, other)
    await tools("scenario", session_id="p", action="commit", message="Base")
    await _deepen(tools, before + 2)
    saved = await tools("save", session_id="p", path="change.swmmpatch")
    assert saved["format"] == "swmmpatch"

    await tools("open_model", path=str(other), session_id="o")
    await _deepen(tools, before + 5, "o")
    patch = {"session_id": "o", "path": saved["path"]}
    refused = await tools("scenario", action="apply_patch", **patch)
    assert (refused["applied"], refused["refused"]) == (False, "conflict")
    assert await _depth(tools, "o") == before + 5
    taken = await tools(
        "scenario", action="apply_patch", mode="interactive", resolutions={"0": "take"}, **patch
    )
    assert taken["applied"] and await _depth(tools, "o") == before + 2
    undone = await tools("scenario", action="apply_patch", reverse=True, **patch)
    assert undone["applied"] and await _depth(tools, "o") == before


async def test_the_rest_of_the_actions(tools, project):
    async def scenario(action, **arguments) -> dict:
        return await tools("scenario", session_id="p", action=action, **arguments)

    await scenario("enable")
    assert (await scenario("adopt"))["revisions"] >= 0
    await scenario("commit", message="Base")
    await scenario("tag", name="issued", message="Sent for review")
    refs = {r["name"]: r["kind"] for r in (await scenario("refs"))["items"]}
    assert refs["issued"] == "milestone"
    await _deepen(tools, 11.0)
    await scenario("journal_append", message="Deepen J1", kinds=["node"], ids=["J1"])
    assert "Deepen J1" in (await scenario("journal_draft"))["message"]
    await scenario("journal_undo")
    assert "Deepen J1" not in (await scenario("journal_draft"))["message"]
    await scenario("journal_redo")
    assert "Deepen J1" in (await scenario("journal_draft"))["message"]
    with pytest.raises(ToolError, match="no run no-such-run"):
        await scenario("run_revision", ref="no-such-run")


async def test_refusals_say_what_to_do(tools, inp_path, project):
    await tools("open_model", path=inp_path, session_id="plain")
    with pytest.raises(ToolError, match=r"has no project. Save its model with save"):
        await tools("scenario", session_id="plain", action="status")
    with pytest.raises(ToolError, match="switch needs ref"):
        await tools("scenario", session_id="p", action="switch")
    with pytest.raises(ToolError, match=r"ELEMENT_NOT_FOUND.*reason: not_found"):
        await tools("scenario", session_id="p", action="switch", ref="nowhere")
    with pytest.raises(ToolError, match="keyed by change number"):
        await tools(
            "scenario",
            session_id="p",
            action="check_patch",
            path="x.swmmpatch",
            resolutions={"J1": "take"},
        )
    await tools("run", session_id="p", until="+1h")
    with pytest.raises(ToolError, match="running"):
        await tools("scenario", session_id="p", action="switch", ref="main")


def _contents(path: str) -> list[str]:
    """Every row of the file, but for the counters that opening a GeoPackage alone moves."""
    with contextlib.closing(sqlite3.connect(path)) as con:
        return [row for row in con.iterdump() if "sqlite_sequence" not in row]


async def test_reading_actions_leave_the_project_alone(tools, project):
    """What the journal records as a read writes nothing, edits in the session included."""
    await tools("scenario", session_id="p", action="commit", message="Base")
    await _deepen(tools, 12.0)
    held = _contents(project)
    for action in ("status", "log", "refs", "compare", "patch_text", "journal_draft"):
        assert journal.effect_of("scenario", {"action": action}) == "read"
        assert (await tools("scenario", session_id="p", action=action))["unsaved_edits"], action
    assert _contents(project) == held


def test_every_history_method_is_reached():
    """A method the engine adds to History needs an action here, or a tool that calls it."""
    actions = set(get_args(get_type_hints(module.scenario)["action"]))
    methods = {m for m in vars(History) if not m.startswith("_")}
    # export(format=...); follow_report is in the results of the actions that start a follow,
    # since each action opens the project anew; dirty is status's changed_objects.
    # Not offered on purpose: export_project writes a copy of the whole project, to send or
    # archive, which is the user's to do; export_project_check reports what it would hold.
    # rename and delete can become actions once the oldest engine this package accepts has them.
    left_out = {"export_project", "export_project_check", "rename", "delete"}
    assert methods - actions - left_out == {
        "export_inp",
        "export_prov",
        "follow_report",
        "dirty",
    }
    assert actions <= methods
    assert set(journal._BY_ACTION["scenario"]) <= actions and set(module._NEEDS) <= actions
    assert GeoPackage  # History needs a build with GeoPackage support
