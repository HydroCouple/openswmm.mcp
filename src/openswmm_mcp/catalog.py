"""The engine catalog as the MCP tools use it: addressing, coercion and JSON.

``openswmm.engine.catalog`` lists every target the Python API exposes
(services such as ``forcing``, element kinds such as ``node``, sub-views such
as ``node.stats``) and every property and method on them. The generic tools
(``describe``, ``find``, ``get``, ``set``, ``call``) are thin layers over this
module, so a new engine capability reaches the server without new tool code.
"""

from __future__ import annotations

import dataclasses
import difflib
import enum
import math
import re
from datetime import date, datetime, time, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np
from openswmm.engine import _enums

try:
    from openswmm.engine import catalog as _engine_catalog
except ImportError as exc:  # pragma: no cover - depends on the installed engine
    raise ImportError(
        "openswmm.mcp needs an openswmm engine build that ships openswmm.engine.catalog "
        "(built from openswmm.engine after 2026-09-30); upgrade or rebuild the openswmm package."
    ) from exc

from openswmm_mcp.errors import ErrorCode, ToolError

#: Engine catalog revision these tools are written against (openswmm.engine.catalog.revision).
MIN_CATALOG_REVISION = 2
if getattr(_engine_catalog, "revision", lambda: 1)() < MIN_CATALOG_REVISION:  # pragma: no cover
    raise ImportError(
        f"openswmm.mcp needs engine catalog revision {MIN_CATALOG_REVISION} or newer; the "
        "installed openswmm is older. Upgrade or rebuild the openswmm package."
    )

#: Engine catalog revision the docs, skills and prompts were last checked against. The
#: engine raises its revision when it renames or removes a catalog path, so a newer one
#: means they may name old paths: ``tests/unit/test_describe_snapshot.py`` fails until
#: they are reviewed and this is raised.
DOCS_CATALOG_REVISION = 2

#: Catalog schema that gives every method an ``effect``; ``inspect`` and ``call`` divide on it.
MIN_CATALOG_SCHEMA = 2
if _engine_catalog.load().get("schema", 1) < MIN_CATALOG_SCHEMA:  # pragma: no cover
    raise ImportError(
        f"openswmm.mcp needs engine catalog schema {MIN_CATALOG_SCHEMA} or newer (methods with "
        "an effect); the installed openswmm is older. Upgrade or rebuild the openswmm package."
    )

# Lifecycle and handle-level Solver members are driven by the session tools;
# dispatching them through ``call`` would desynchronize session state.
SOLVER_DENY = frozenset(
    {
        "create",
        "open",
        "initialize",
        "start",
        "step",
        "stride",
        "end",
        "report",
        "close",
        "destroy",
        "run",
        "steps",
        "until",
        "advance_to",
        "set_lenient_open",
        "write_staged",
        # The run tools decide which files a run writes.
        "set_run_writers",
        # A second open under the session, and readers nobody would close.
        "open_metadata",
        "open_simulation_period",
        "open_results",
        # Python callables cannot cross MCP.
        "set_progress_callback",
        "set_step_begin_callback",
        "set_step_end_callback",
        "set_warning_callback",
    }
)
# Parameters holding file paths; resolved against the session working directory.
_PATH_PARAMS = re.compile(r"(^|_)(path|file|filename|inp|rpt|out|dir)$")
MAX_ARRAY = 2000


# ---------------------------------------------------------------------------
# Catalog views
# ---------------------------------------------------------------------------
def catalog() -> dict[str, Any]:
    return _engine_catalog.load()


def targets() -> dict[str, dict[str, Any]]:
    return catalog()["targets"]


@lru_cache(maxsize=1)
def _members_by_target() -> dict[str, dict[str, dict[str, Any]]]:
    out: dict[str, dict[str, dict[str, Any]]] = {}
    for m in catalog()["members"]:
        out.setdefault(m["target"], {})[m["name"]] = m
    return out


def canonical(path: str) -> str:
    """Current spelling of a catalog path (``surface2d.groundwater`` -> ``groundwater2d``)."""
    return path if path in targets() else _engine_catalog.canonical(path)


def members(target: str) -> dict[str, dict[str, Any]]:
    return _members_by_target().get(canonical(target), {})


def member(target: str, name: str) -> dict[str, Any] | None:
    """The entry of *name* on *target*; a renamed path gives the entry it is now."""
    entry = members(target).get(name)
    if entry is None:
        owner, _, attr = canonical(f"{canonical(target)}.{name}").rpartition(".")
        entry = members(owner).get(attr)
    return entry


def element_kinds() -> dict[str, dict[str, Any]]:
    """Element targets addressable by id (``node``, ``link``, ``species``, ...)."""
    return {name: t for name, t in targets().items() if "collection" in t}


def suggest(word: str, choices: Any) -> str:
    close = difflib.get_close_matches(word, list(choices), n=4, cutoff=0.5)
    return f" Did you mean: {', '.join(close)}?" if close else ""


def require_target(name: str) -> dict[str, Any]:
    entry = targets().get(canonical(name))
    if entry is None:
        raise ToolError(
            f"[{ErrorCode.VALIDATION_ERROR}] Unknown target '{name}'."
            f"{suggest(name, targets())} Use describe() to list targets."
        )
    return entry


def require_kind(kind: str) -> dict[str, Any]:
    entry = require_target(kind)
    if "collection" not in entry:
        raise ToolError(
            f"[{ErrorCode.VALIDATION_ERROR}] '{kind}' is not an element kind. "
            f"Element kinds: {', '.join(sorted(element_kinds()))}."
        )
    return entry


def element_of(target: str) -> str | None:
    """The element kind a target belongs to (``node`` for ``node.stats``), if any."""
    entry = targets()[target]
    while "collection" not in entry:
        parent = entry.get("parent")
        if parent is None:
            return None
        target, entry = parent, targets()[parent]
    return target


def field(kind: str, name: str) -> dict[str, Any]:
    """Resolve ``stats.max_depth`` on kind ``node`` to its property entry."""
    target, _, attr = f"{kind}.{name}".rpartition(".")
    entry = member(target, attr)
    if entry is None or entry["form"] != "property":
        fields = [f for f in field_names(kind)]
        raise ToolError(
            f"[{ErrorCode.VALIDATION_ERROR}] '{name}' is not a field of '{kind}'."
            f"{suggest(name, fields)} Use describe('{kind}') for its fields."
        )
    return entry


def field_names(kind: str) -> list[str]:
    """All readable fields of a kind, including those on its sub-views."""
    names = []
    kind = canonical(kind)
    for target in targets():
        if target == kind or target.startswith(kind + "."):
            prefix = target[len(kind) + 1 :]
            for m in members(target).values():
                if m["form"] == "property":
                    names.append(f"{prefix}.{m['name']}" if prefix else m["name"])
    return names


def parse_target(text: str) -> tuple[str, str | None]:
    """``node:J1.outfall`` -> (``node.outfall``, ``J1``); ``forcing`` -> (``forcing``, None).

    IDs may contain dots (``node:MH.12``): only a trailing known sub-view name
    (``.outfall``, ``.stats``, ...) is split off.
    """
    if ":" not in text:
        return text, None
    kind, _, rest = text.partition(":")
    require_kind(kind)
    kind = canonical(kind)
    subs = [t[len(kind) + 1 :] for t in targets() if t.startswith(kind + ".")]
    for sub in sorted(subs, key=len, reverse=True):
        if rest.endswith("." + sub) and len(rest) > len(sub) + 1:
            return f"{kind}.{sub}", rest[: -len(sub) - 1]
    return kind, rest


def resolve(solver: Any, target: str, key: str | int | None) -> Any:
    try:
        return _engine_catalog.resolve(solver, canonical(target), key)
    except ValueError as exc:
        raise ToolError(f"[{ErrorCode.VALIDATION_ERROR}] {exc}") from None


def lookup_bulk(solver: Any, path: str) -> Any:
    """Read a collection array such as ``nodes.depths``."""
    target, _, name = path.rpartition(".")
    return getattr(resolve(solver, target, None), name)


def service_values(solver: Any, target: str) -> dict[str, Any]:
    """Current scalar property values of a service target, plus its ``items()`` when it is a
    mapping (``options`` lists every option)."""
    values: dict[str, Any] = {}
    obj = resolve(solver, target, None)
    entries = members(target)
    for name, m in entries.items():
        if m["form"] != "property" or "NDArray" in m.get("type", ""):
            continue
        try:
            values[name] = to_json(getattr(obj, name), limit=50)
        except Exception as exc:
            values[name] = f"unavailable: {type(exc).__name__}"
    items = entries.get("items")
    if (
        items
        and items["form"] in ("method", "item")
        and not any(p["required"] for p in items.get("params", []))
    ):
        try:
            values["items"] = to_json(dict(obj.items()))
        except Exception as exc:
            values["items"] = f"unavailable: {type(exc).__name__}"
    return values


# ---------------------------------------------------------------------------
# Units
# ---------------------------------------------------------------------------
def unit_label(kind: str | None, unit_system: str | None, flow_units: str | None) -> str | None:
    """The catalog unit kind as the model's units (``"ft"``, ``"CMS"``, ...)."""
    return _engine_catalog.unit_label(kind, unit_system, flow_units)


# ---------------------------------------------------------------------------
# Coercion (JSON -> engine) and serialization (engine -> JSON)
# ---------------------------------------------------------------------------
def _enum_names(type_str: str) -> list[str]:
    return [n for n in re.findall(r"\b([A-Z]\w+)\b", type_str) if n in catalog()["enums"]]


#: Records passed whole as a JSON object: a tracking job's release source, numerics and schedule.
RECORD_ARGS = ("ParticleSource", "ParticleSettings", "ParticleSchedule")


def coerce(
    value: Any,
    type_str: str,
    name: str = "",
    working_dir: Path | None = None,
    onto: Any = None,
) -> Any:
    """Convert a JSON value to what an engine parameter/property expects.

    *onto* is the current record of a record field being set: the fields the value names
    replace its own, and the rest stay.
    """
    if value is None:
        return None
    t = type_str or ""
    if t == "XSection" and isinstance(value, (list, tuple, dict)):
        # A link's cross-section is assigned whole: [shape, g1, g2, g3, g4] or a dict.
        if isinstance(value, dict):
            value = [value.get(k, 0.0) for k in ("shape", "g1", "g2", "g3", "g4")]
        shape, *geoms = [*value, 0.0, 0.0, 0.0, 0.0][:5]
        return (coerce(shape, "XSectShape"), *(float(g) for g in geoms))
    if t in RECORD_ARGS and isinstance(value, dict):
        # A record is passed whole: {"kind": "POINT", "points": [[x, y]], ...}.
        import openswmm.engine  # the records are newer than the oldest engine accepted

        types = catalog()["records"][t]["fields"]
        unknown = set(value) - set(types)
        if unknown:
            raise ToolError(
                f"[{ErrorCode.VALIDATION_ERROR}] Unknown field(s) {sorted(unknown)} for a "
                f"{t}: {', '.join(types)}."
            )
        fields = {k: coerce(v, types[k]) for k, v in value.items()}
        if onto is not None:
            return dataclasses.replace(onto, **fields)
        return getattr(openswmm.engine, t)(**fields)
    for enum_name in _enum_names(t):
        if isinstance(value, str) and not value.lstrip("-").isdigit():
            cls = getattr(_enums, enum_name)
            try:
                return cls[value.strip().upper()]
            except KeyError:
                if "str" not in t:
                    raise ToolError(
                        f"[{ErrorCode.VALIDATION_ERROR}] '{value}' is not a "
                        f"{enum_name}. Valid: {', '.join(cls.__members__)}."
                    ) from None
        elif isinstance(value, (int, float)) and "Union" not in t and "|" not in t:
            return getattr(_enums, enum_name)(int(value))
    if working_dir is not None and isinstance(value, str):
        path = Path(value).expanduser()
        resolved = path if path.is_absolute() else (working_dir / path).resolve()
        if "PathLike" in t or _PATH_PARAMS.search(name):
            return str(resolved)
        if name == "path_or_id":  # a plugin's library file, or its component id
            return str(resolved) if "/" in value or "\\" in value or resolved.exists() else value
    if isinstance(value, str) and re.search(r"\bdatetime\b", t):
        try:
            return datetime.fromisoformat(value)
        except ValueError:
            pass
    if isinstance(value, (int, float)) and "timedelta" in t:
        return timedelta(seconds=float(value))
    if isinstance(value, list):
        if "NDArray" in t or "Iterable[float]" in t:
            return np.asarray(value, dtype=float)
        if re.match(r"(?i)tuple", t):
            return tuple(value)
    return value


def _is_array(value: Any) -> bool:
    return isinstance(value, list) or (isinstance(value, np.ndarray) and value.ndim > 0)


def page(value: Any, offset: int, limit: int) -> tuple[Any, int | None]:
    """Entries *offset* to *offset + limit* of *value*, and the next offset when more follow.

    A list, array, tuple or plain mapping is paged itself; a tuple, record or mapping that
    holds arrays has each of them paged.
    """
    if offset < 0 or limit < 1:
        raise ToolError(f"[{ErrorCode.VALIDATION_ERROR}] offset must be >= 0 and limit >= 1.")
    end = offset + limit
    if hasattr(value, "_asdict"):
        fields = value._asdict()
    else:
        fields = dict(enumerate(value)) if isinstance(value, tuple) else value
    size = 0
    if isinstance(fields, dict):
        size = max((len(v) for v in fields.values() if _is_array(v)), default=0)
    if size:
        fields = {k: v[offset:end] if _is_array(v) else v for k, v in fields.items()}
        value = list(fields.values()) if type(value) is tuple else fields
    elif type(value) is tuple or _is_array(value):
        size, value = len(value), value[offset:end]
    elif isinstance(value, dict):
        size, value = len(value), dict(list(value.items())[offset:end])
    return value, end if end < size else None


def to_json(
    value: Any, limit: int = MAX_ARRAY, _depth: int = 0, cut: list[int] | None = None
) -> Any:
    """Convert an engine value to plain JSON (enums by name, arrays capped).

    The full length of every array, mapping or sequence cut at *limit* is appended to *cut*.
    """
    if cut is not None and (
        isinstance(value, (dict, list, tuple, set))
        or (isinstance(value, np.ndarray) and value.ndim > 0)
    ):
        if len(value) > limit:
            cut.append(len(value))
    if value is None or isinstance(value, str):
        return value
    if isinstance(value, (np.dtype, type)):
        return str(value)
    if _depth > 6:  # self-referencing objects: stop rather than recurse forever
        return repr(value)
    if isinstance(value, (bool, np.bool_)):
        return bool(value)
    if isinstance(value, enum.Enum):
        return value.name
    if isinstance(value, (int, np.integer)):
        return int(value)
    if isinstance(value, (float, np.floating)):
        v = float(value)
        return v if math.isfinite(v) else None
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, np.datetime64):
        return str(value)
    if isinstance(value, timedelta):
        return value.total_seconds()
    if isinstance(value, np.ndarray):
        if value.ndim == 0:
            return to_json(value.item(), limit, _depth + 1, cut)
        if value.dtype.names:
            value = [dict(zip(value.dtype.names, row)) for row in value[:limit]]
            return [to_json(v, limit, _depth + 1, cut) for v in value]
        flat = value if value.ndim <= 1 or value.size == 0 else value.reshape(len(value), -1)
        out = [to_json(v, limit, _depth + 1, cut) for v in flat[:limit].tolist()]
        return out
    if hasattr(value, "_asdict"):
        return {k: to_json(v, limit, _depth + 1, cut) for k, v in value._asdict().items()}
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {
            f.name: to_json(getattr(value, f.name), limit, _depth + 1, cut)
            for f in dataclasses.fields(value)
        }
    if isinstance(value, dict):
        return {
            str(to_json(k, limit, _depth + 1, cut)): to_json(v, limit, _depth + 1, cut)
            for k, v in list(value.items())[:limit]
        }
    if isinstance(value, (list, tuple, set)):
        return [to_json(v, limit, _depth + 1, cut) for v in list(value)[:limit]]
    if hasattr(value, "id") and hasattr(value, "index"):
        return value.id  # an element wrapper: report it by id
    fields = {}
    for k in dir(value):
        if k.startswith("_"):
            continue
        try:
            v = getattr(value, k)
        except Exception:
            continue
        if not callable(v):
            fields[k] = v
    if fields:
        return {k: to_json(v, limit, _depth + 1, cut) for k, v in fields.items()}
    return repr(value)
