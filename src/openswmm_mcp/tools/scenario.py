"""The ``scenario`` tool: scenarios, revisions and patches of a GeoPackage project.

The engine's ``History`` is kept out of its catalog, so this tool calls it directly. Each
action has the effect ``openswmm_mcp.journal`` records for it. An action that only reads
leaves the project as it is and says when the session holds edits the project does not;
every other action first saves those edits. After ``switch``, ``revert`` and an applied
patch the working copy is another model, so the session opens it.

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
}
_REPLACES_MODEL = ("switch", "revert", "apply_patch")


def _answers(resolutions: dict[str, Any] | None) -> dict[int, Any] | None:
    """JSON answers to a patch's conflicts as the engine takes them."""
    if resolutions is None:
        return None
    try:
        return {int(k): tuple(v) if isinstance(v, list) else v for k, v in resolutions.items()}
    except ValueError:
        raise ToolError(
            f"[{ErrorCode.VALIDATION_ERROR}] resolutions are keyed by change number, as "
            f"check_patch lists them; got {sorted(resolutions)}."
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
    ],
    ref: str | None = None,
    to_ref: str | None = None,
    name: str | None = None,
    message: str | None = None,
    path: str | None = None,
    kinds: list[str] | None = None,
    ids: list[str] | None = None,
    on_dirty: Literal["refuse", "discard"] = "refuse",
    mode: Literal["strict", "interactive", "force"] = "strict",
    reverse: bool = False,
    resolutions: dict[str, Any] | None = None,
    offset: int = 0,
    limit: int = 200,
) -> dict:
    """Version control for a session opened from a .gpkg project. ref names a scenario,
    milestone, revision (id or its first 4+ characters) or run.

    Read: status; log(ref); refs; compare and patch_text(ref, to_ref; default: last commit to
    saved model); run_revision(ref); journal_draft, a commit message.
    Change: commit(message); create(name, ref); switch(ref, on_dirty); revert(ref);
    tag(name, ref); journal_append(message, kinds, ids), journal_undo, journal_redo; enable;
    adopt, for runs of older files.
    Patches: patch_create(path, ref, to_ref, kinds, ids); check_patch(path); apply_patch(path;
    message commits it; "interactive" takes resolutions {"<change>": "keep", "take" or
    ["value", x]}).
    Changes first save the session's edits to the project; switch, revert and apply_patch
    reopen the session.
    """
    session = await get_session(ctx, session_id)
    session.require_full("use its history")
    given = {"ref": ref, "name": name, "message": message, "path": path}
    missing = [key for key in _NEEDS.get(action, ()) if not given[key]]
    if missing:
        raise ToolError(f"[{ErrorCode.VALIDATION_ERROR}] {action} needs {', '.join(missing)}.")
    file = str(resolve_path(path, str(get_session_manager(ctx).working_dir))) if path else None
    who = provenance.run_actor(ACTIVE.get())
    reads = effect_of("scenario", {"action": action}) == "read"
    patch = {"mode": mode, "reverse": reverse, "resolutions": _answers(resolutions)}

    def _listed(items: list[Any]) -> dict[str, Any]:
        page, after = cat.page(items, offset, limit)
        out = {"total": len(items), "items": cat.to_json(page)}
        return out | ({"next_offset": after} if after else {})

    def _report(report: Any) -> dict[str, Any]:
        out = cat.to_json(report._replace(changes=[]))
        return out | {"changes": _listed(report.changes)}

    def _text(h: History) -> dict[str, Any]:
        text = h.patch_text(ref, to_ref, kinds, ids, message, *who)
        out = {"text": text[:MAX_PATCH_TEXT]}
        return out | ({"truncated": True} if len(text) > MAX_PATCH_TEXT else {})

    def _commit(h: History) -> dict[str, Any]:
        base = h.status().base_revision_id
        revision = h.commit(message, *who)
        return {"revision_id": revision, "changed": revision != base}

    def _append(h: History) -> None:
        kind = kinds[0] if kinds else "object"
        objects = [{"kind": kind, "id": i} for i in ids] if ids else None
        h.journal_append(session_id, message, who[0], objects, *who[1:])

    actions: dict[str, Callable[[History], Any]] = {
        "status": lambda h: None,
        "log": lambda h: _listed(h.log(ref)),
        "refs": lambda h: _listed(h.refs()),
        "compare": lambda h: _listed(h.compare(ref, to_ref)),
        "patch_text": _text,
        "run_revision": lambda h: {"revision_id": h.run_revision(ref)},
        "journal_draft": lambda h: {"message": h.journal_draft()},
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
        "check_patch": lambda h: _report(h.check_patch(file, **patch)),
        "apply_patch": lambda h: _report(
            h.apply_patch(file, commit=bool(message), message=message, **_actor(who), **patch)
        ),
    }

    def _run() -> dict[str, Any]:
        if action in _REPLACES_MODEL and session.state in ("STARTED", "RUNNING"):
            raise ToolError(
                f"[{ErrorCode.INVALID_STATE}] {action} replaces the model of a running "
                "simulation; run it to the end or session(action='reset') first."
            )
        if not reads:
            project.save_edits(session)
        with project.history(session) as h:
            result = actions[action](h)
            status = cat.to_json(h.status())
        out: dict[str, Any] = {"session_id": session_id, "action": action}
        if file:
            out["path"] = file
        out |= result or {}
        out["status"] = status
        if action in _REPLACES_MODEL and status["model_hash"] != session.project_hash:
            out["model"] = open_project(session)
        if session.unsaved:
            out["unsaved_edits"] = True  # made in this session, and not in the project yet
        return out

    return await session.call(_run, context=f"scenario {action}")


def _actor(who: tuple[str, str | None, str]) -> dict[str, str | None]:
    return dict(zip(("author", "agent_session", "app"), who))
