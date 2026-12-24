"""The ``scenario`` tool: scenarios, revisions and patches of a GeoPackage project.

The engine's ``History`` is kept out of its catalog, so this tool calls it directly. Each
action has the effect ``openswmm_mcp.journal`` records for it. An action that only reads
leaves the project as it is and says when the session holds edits the project does not;
every other action first saves those edits. After ``switch``, ``revert``, an applied patch,
a merge and an update the working copy can be another model, so the session opens it.

The engine can also *park* uncommitted edits on a switch, as a revision no scenario points at.
That is not offered: neither ``switch`` nor ``log`` gives the parked revision's id, so nobody
could ask for it again. Creating a scenario, switching to it and committing keeps the edits.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Literal

from fastmcp import Context
from openswmm.engine import History

from openswmm_mcp import catalog as cat
from openswmm_mcp import project, provenance
from openswmm_mcp._util.validation import resolve_path
from openswmm_mcp.dependencies import get_session, get_session_manager
from openswmm_mcp.errors import ErrorCode, ToolError
from openswmm_mcp.journal import ACTIVE, effect_of
from openswmm_mcp.tools.model import open_project

#: Characters of patch text returned; ``patch_create`` writes a longer one to a file.
MAX_PATCH_TEXT = 20_000
#: What an action cannot do without.
_NEEDS = {
    "run_revision": ("ref",),
    "switch": ("ref",),
    "revert": ("ref",),
    "create": ("name",),
    "tag": ("name",),
    "journal_append": ("message",),
    "patch_create": ("path",),
    "check_patch": ("path",),
    "apply_patch": ("path",),
    "patch_create_series": ("path", "ref"),
    "check_patch_series": ("path",),
    "apply_patch_series": ("path",),
    "resolve": ("resolutions",),
    "attach": ("name", "content"),
    "set_follow": ("name",),
}
#: Actions that can give a scenario a new head, and so start a follow (Follow Baseline). The
#: engine keeps the follow's report on the handle the action ran on, so it is read there.
_STARTS_FOLLOW = ("commit", "revert", "apply_patch", "apply_patch_series", "update_from")
_REPLACES_MODEL = (
    "switch",
    "revert",
    "apply_patch",
    "apply_patch_series",
    "merge",
    "resolve",
    "update_from",
    "update_undo",
)


def _answers(resolutions: dict[str, Any] | None) -> dict[int, Any] | None:
    """JSON answers to a patch's or a merge's conflicts as the engine takes them."""
    if resolutions is None:
        return None
    try:
        return {int(k): tuple(v) if isinstance(v, list) else v for k, v in resolutions.items()}
    except ValueError:
        raise ToolError(
            f"[{ErrorCode.VALIDATION_ERROR}] resolutions are keyed by change number, as "
            f"check_patch lists them (a merge's by conflict seq); got {sorted(resolutions)}."
        ) from None


def _update_answers(resolutions: dict[str, Any] | None) -> dict[tuple[str, int], Any] | None:
    """JSON answers to an update's conflicts: each key is "<scenario>:<change index>"."""
    if resolutions is None:
        return None
    try:
        return {
            (key.rpartition(":")[0], int(key.rpartition(":")[2])): (
                tuple(value) if isinstance(value, list) else value
            )
            for key, value in resolutions.items()
        }
    except ValueError:
        raise ToolError(
            f"[{ErrorCode.VALIDATION_ERROR}] an update's resolutions are keyed by "
            f'"<scenario>:<change index>", as its dry run lists them; got {sorted(resolutions)}.'
        ) from None


async def scenario(
    ctx: Context,
    session_id: str,
    action: Literal[
        "status",
        "log",
        "refs",
        "compare",
        "patch_text",
        "run_revision",
        "journal_draft",
        "journal",
        "attachments",
        "enable",
        "adopt",
        "commit",
        "create",
        "switch",
        "revert",
        "tag",
        "journal_append",
        "journal_undo",
        "journal_redo",
        "patch_create",
        "check_patch",
        "apply_patch",
        "patch_create_series",
        "check_patch_series",
        "apply_patch_series",
        "merge",
        "merge_check",
        "resolve",
        "update_from",
        "update_undo",
        "attach",
        "set_follow",
        "prune_check",
        "prune",
    ],
    ref: str | None = None,
    to_ref: str | None = None,
    name: str | None = None,
    message: str | None = None,
    path: str | None = None,
    kinds: list[str] | None = None,
    ids: list[str] | None = None,
    on_dirty: Literal["refuse", "discard"] = "refuse",
    mode: Literal["strict", "interactive", "three_way", "force"] = "strict",
    reverse: bool = False,
    resolutions: dict[str, Any] | None = None,
    match_tolerance: float = 0.0,
    write_map: str | None = None,
    content: str | None = None,
    targets: list[str] | None = None,
    revisions: list[str] | None = None,
    method: Literal["rebase", "merge"] = "rebase",
    include_children: bool = False,
    dry_run: bool = False,
    runs_older_than_days: float | None = None,
    offset: int = 0,
    limit: int = 200,
) -> dict:
    """Version control for a session opened from a .gpkg project. ref names a scenario,
    milestone, revision (id or its first 4+ characters) or run.

    Read: status; log(ref); refs; compare and patch_text(ref, to_ref; default: last commit to
    saved model); run_revision(ref); journal_draft, a commit message; journal(ref), its
    entries; attachments(ref, name).
    Change: commit(message); create(name, ref); switch(ref, on_dirty); revert(ref);
    tag(name, ref); journal_append(message, kinds, ids), journal_undo, journal_redo; enable;
    adopt, for runs of older files; attach(name, content, ref) keeps text with a revision.
    Patches: patch_create(path, ref, to_ref, kinds, ids); check_patch(path); apply_patch(path;
    message commits it; "interactive" and "three_way" take resolutions {"<change>": "keep",
    "take" or ["value", x]}). match_tolerance > 0 also matches nodes and links by location
    (CRS units; two candidates conflict); write_map (CSV) keeps the matches.
    Series: patch_create_series(path: a folder, ref: the revision it starts after, to_ref,
    kinds, ids) writes a patch per revision; check_patch_series(path) and
    apply_patch_series(path) take them in order, all or nothing; their changes are numbered as
    one list for resolutions.
    Combine: merge(ref) merges ref into the model three ways (no ref: the merge in progress);
    merge_check(ref) checks it, writing nothing;
    resolve(resolutions {"<conflict seq>": "ours", "theirs" or ["value", x]}); then commit.
    update_from(ref="Baseline", targets, method, revisions, include_children, dry_run) carries
    ref's revisions into the scenarios built on it; its resolutions are {"<scenario>:<change
    index>": "scenario", "source" or ["value", x]}. update_undo(ref: a batch).
    set_follow(name, ref; none: off): each new head of ref rebases name (result: "follow").
    prune_check lists stored models nothing needs; prune frees them (runs_older_than_days: also
    runs that old, off heads). Changes save the session's edits first; model changes reopen
    the session.
    """
    session = await get_session(ctx, session_id)
    session.require_full("use its history")
    given = {"ref": ref, "name": name, "message": message, "path": path} | {
        "resolutions": resolutions,
        "content": content,
    }
    missing = [key for key in _NEEDS.get(action, ()) if not given[key]]
    if missing:
        raise ToolError(f"[{ErrorCode.VALIDATION_ERROR}] {action} needs {', '.join(missing)}.")
    if write_map and action not in ("check_patch", "apply_patch"):
        raise ToolError(
            f"[{ErrorCode.VALIDATION_ERROR}] write_map goes with check_patch or apply_patch; a "
            "series writes no ID map: check its patches one at a time."
        )
    if not hasattr(History, action):
        raise ToolError(
            f"[{ErrorCode.NOT_SUPPORTED}] This openswmm engine's history has no {action}; "
            "it needs a newer engine."
        )
    working_dir = str(get_session_manager(ctx).working_dir)
    file = str(resolve_path(path, working_dir)) if path else None
    map_file = str(resolve_path(write_map, working_dir)) if write_map else None
    who = provenance.run_actor(ACTIVE.get())
    # merge without a ref only reports the merge in progress, which saving edits would stop.
    reads = effect_of("scenario", {"action": action}) == "read" or (action == "merge" and not ref)
    replaces = action in _REPLACES_MODEL and not reads and not dry_run

    def _patch() -> dict[str, Any]:
        out = {"mode": mode, "reverse": reverse, "resolutions": _answers(resolutions)}
        # Only when asked, so that an engine from before matching still takes the rest.
        if match_tolerance:
            out["match_tolerance"] = match_tolerance
        if map_file:
            out["write_map"] = map_file
        return out

    def _listed(items: list[Any]) -> dict[str, Any]:
        page, after = cat.page(items, offset, limit)
        out = {"total": len(items), "items": cat.to_json(page)}
        return out | ({"next_offset": after} if after else {})

    def _report(report: Any) -> dict[str, Any]:
        out = cat.to_json(report._replace(changes=[]))
        return out | {"changes": _listed(report.changes)}

    def _series(result: Any) -> dict[str, Any]:
        # One list of changes, numbered as the series' answers number them.
        patches, changes = [], []
        for one in result.patches:
            report = one.report
            entry = cat.to_json(one._replace(report=None))
            if report is not None:
                entry["report"] = cat.to_json(report._replace(changes=len(report.changes)))
                for change in report.changes:
                    changes.append(change._asdict() | {"patch": one.number, "index": len(changes)})
            patches.append(entry)
        return cat.to_json(result._replace(patches=[])) | {
            "patches": patches,
            "changes": _listed(changes),
        }

    def _text(h: History) -> dict[str, Any]:
        text = h.patch_text(ref, to_ref, kinds, ids, message, *who)
        out = {"text": text[:MAX_PATCH_TEXT]}
        return out | ({"truncated": True} if len(text) > MAX_PATCH_TEXT else {})

    def _commit(h: History) -> dict[str, Any]:
        base = h.status().base_revision_id
        revision = h.commit(message, *who)
        return {"revision_id": revision, "changed": revision != base}

    def _merged(merge: Any) -> dict[str, Any]:
        if merge is None:
            return {"merge": None}  # ref is already part of the model's history
        report = merge.report
        out = cat.to_json(merge._replace(conflicts=[], report=None))
        out["conflicts"] = _listed(merge.conflicts)
        out["report"] = report and cat.to_json(report._replace(changes=len(report.changes)))
        return {"merge": out}

    def _resolve(h: History) -> dict[str, Any]:
        merge = None
        for seq, choice in sorted((_answers(resolutions) or {}).items()):
            merge = h.resolve(seq, choice)
        return _merged(merge)

    def _update(h: History) -> dict[str, Any]:
        result = h.update_from(
            ref or "Baseline",
            targets,
            method=method,
            revisions=revisions,
            include_children=include_children,
            dry_run=dry_run,
            message=message,
            resolutions=_update_answers(resolutions),
            **_actor(who),
        )
        scenarios = []
        for one in result.scenarios:
            changes = [c._asdict() | {"index": i} for i, c in enumerate(one.changes)]
            scenarios.append(cat.to_json(one._replace(changes=[])) | {"changes": _listed(changes)})
        return {"batch": result.batch, "scenarios": scenarios}

    def _journal(h: History) -> dict[str, Any]:
        # The engine takes a revision id here; any ref names one through its log.
        return _listed(h.journal(h.log(ref)[0].revision_id if ref else None))

    def _append(h: History) -> None:
        kind = kinds[0] if kinds else "object"
        objects = [{"kind": kind, "id": i} for i in ids] if ids else None
        h.journal_append(session_id, message, who[0], objects, *who[1:])

    def _status(h: History) -> dict[str, Any] | None:
        # An engine from before the edit record has no list of changed objects.
        return {"changed_objects": _listed(h.dirty())} if hasattr(h, "dirty") else None

    actions: dict[str, Callable[[History], Any]] = {
        "status": _status,
        "prune_check": lambda h: {"prune": cat.to_json(h.prune_check(runs_older_than_days))},
        "prune": lambda h: {"prune": cat.to_json(h.prune(runs_older_than_days))},
        "log": lambda h: _listed(h.log(ref)),
        "refs": lambda h: _listed(h.refs()),
        "compare": lambda h: _listed(h.compare(ref, to_ref)),
        "patch_text": _text,
        "run_revision": lambda h: {"revision_id": h.run_revision(ref)},
        "journal_draft": lambda h: {"message": h.journal_draft()},
        "journal": _journal,
        "attachments": lambda h: _listed(h.attachments(ref, name)),
        "enable": lambda h: h.enable(),
        "adopt": lambda h: {"revisions": h.adopt()},
        "commit": _commit,
        "create": lambda h: h.create(name, ref, message),
        "switch": lambda h: h.switch(ref, on_dirty),
        "revert": lambda h: {"revision_id": h.revert(ref, message, *who)},
        "tag": lambda h: h.tag(name, ref, message),
        "journal_append": _append,
        "journal_undo": lambda h: {"entry": h.journal_undo(session_id)},
        "journal_redo": lambda h: {"entry": h.journal_redo(session_id)},
        "patch_create": lambda h: h.patch_create(file, ref, to_ref, kinds, ids, message, *who),
        "check_patch": lambda h: _report(h.check_patch(file, **_patch())),
        "apply_patch": lambda h: _report(
            h.apply_patch(file, commit=bool(message), message=message, **_actor(who), **_patch())
        ),
        "patch_create_series": lambda h: _series(
            h.patch_create_series(file, ref, to_ref, kinds, ids)
        ),
        "check_patch_series": lambda h: _series(h.check_patch_series(file, **_patch())),
        "apply_patch_series": lambda h: _series(
            h.apply_patch_series(file, **_actor(who), **_patch())
        ),
        "merge": lambda h: _merged(h.merge(ref)),
        "merge_check": lambda h: _merged(h.merge_check(ref)),
        "resolve": _resolve,
        "update_from": _update,
        "update_undo": lambda h: h.update_undo(ref),
        "attach": lambda h: h.attach(name, content, who[0], ref, *who[1:]),
        "set_follow": lambda h: h.set_follow(name, ref),
    }

    def _followed(h: History) -> dict[str, Any]:
        # An engine from before Follow Baseline has no follow to report.
        if action not in _STARTS_FOLLOW or not hasattr(h, "follow_report"):
            return {}
        follow = h.follow_report()
        if not follow.scenarios:
            return {}
        return {
            "follow": {
                "batch": follow.batch,
                "scenarios": cat.to_json(
                    [one._replace(changes=len(one.changes)) for one in follow.scenarios]
                ),
            }
        }

    def _run() -> dict[str, Any]:
        if replaces and session.state in ("STARTED", "RUNNING"):
            raise ToolError(
                f"[{ErrorCode.INVALID_STATE}] {action} replaces the model of a running "
                "simulation; run it to the end or session(action='reset') first."
            )
        if not reads:
            project.save_edits(session)
        with project.history(session) as h:
            result = actions[action](h)
            followed = _followed(h)
            status = cat.to_json(h.status())
        out: dict[str, Any] = {"session_id": session_id, "action": action}
        if file:
            out["path"] = file
        out |= result or {}
        out |= followed
        out["status"] = status
        if replaces and status["model_hash"] != session.project_hash:
            out["model"] = open_project(session)
        if session.unsaved:
            out["unsaved_edits"] = True  # made in this session, and not in the project yet
        return out

    return await session.call(_run, context=f"scenario {action}")


def _actor(who: tuple[str, str | None, str]) -> dict[str, str | None]:
    return dict(zip(("author", "agent_session", "app"), who))
