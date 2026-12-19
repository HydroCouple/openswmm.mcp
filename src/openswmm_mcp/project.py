"""A session opened from a GeoPackage project, and the project's saved working copy.

The project file holds the history of its model: scenarios, revisions and milestones
(``openswmm.engine.History``), and one *working copy*, the model as last saved. A session
edits its own copy in memory. ``save_edits`` writes it over the working copy, and only when
nobody else has changed that since the session read it. ``History`` is opened for one call at
a time, so SWMMVis or the command line can use the project between calls.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from openswmm.engine import GEOPACKAGE_PLUGIN_ID, GeoPackage, History

from openswmm_mcp.errors import ErrorCode, ToolError
from openswmm_mcp.session import SimSession


@contextmanager
def history(session: SimSession) -> Iterator[History]:
    """The history of the session's project, open for the duration of the block."""
    if not session.project:
        raise ToolError(
            f"[{ErrorCode.INVALID_STATE}] Session '{session.session_id}' has no project. Save "
            "its model with save(session_id, 'project.gpkg') and open_model that file."
        )
    gpkg = GeoPackage(session.project)
    try:
        yield History(gpkg)
    finally:
        gpkg.close()


def mark_saved(session: SimSession) -> None:
    """Note that the session and the project's working copy hold the same model."""
    with history(session) as h:
        session.project_hash = h.status().model_hash
    session.unsaved = False


def save_edits(session: SimSession) -> None:
    """Write the session's edits, if any, over the project's working copy."""
    if not session.unsaved:
        return
    with history(session) as h:
        if h.status().model_hash != session.project_hash:
            raise ToolError(
                f"[{ErrorCode.STALE_OBJECT}] {session.project} was changed by another program "
                "since this session read it, and writing this session's edits would undo that. "
                "Keep them with save(session_id, 'other.gpkg'), then close and reopen the project."
            )
    session.require_solver().write_with_plugin(session.project, GEOPACKAGE_PLUGIN_ID)
    mark_saved(session)
