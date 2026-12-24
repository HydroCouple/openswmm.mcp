"""Catalog-driven access tools: ``describe``, ``find``, ``get``, ``set``, ``inspect``, ``call``.

Every engine property and method listed in ``openswmm.engine.catalog`` is reachable
through these six tools, so new engine capabilities need no new tool code. A method runs
through ``inspect`` when the catalog gives it the effect ``read`` and through ``call``
otherwise, so a client can approve reading without approving changes.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

from fastmcp import Context
from openswmm.engine import (
    FlowTracer,
    GeoPackage,
    HeatSnapshot,
    HotStart,
    LinkType,
    ModelBuilder,
    NodeType,
    Output2DReader,
    OutputReader,
    TraceLink,
    TraceNode,
    XSectionGeometry,
    _enums,
    capabilities,
)
from openswmm.engine import _dates as dates_functions
from openswmm.engine import _datetime as datetime_functions

try:  # particle tracking is newer than the oldest engine the server accepts
    from openswmm.engine import ParticleTrace, ParticleTracker
except ImportError:  # pragma: no cover - depends on the installed engine
    ParticleTrace = ParticleTracker = None

from openswmm_mcp import catalog as cat
from openswmm_mcp.dependencies import get_session, get_session_manager
from openswmm_mcp.errors import ErrorCode, ToolError
from openswmm_mcp.session import SimSession

_OUTPUT_ENUMS = {
    "node": "OutNodeVar",
    "link": "OutLinkVar",
    "subcatchment": "OutSubcatchVar",
    "system": "OutSystemVar",
}
_FUNCTION_MODULES = {"datetime": datetime_functions, "dates": dates_functions}
_WHERE = re.compile(r"^\s*([\w.]+)\s*(<=|>=|==|!=|<|>)\s*(.+?)\s*$")
_OPS = {
    "<": lambda a, b: a < b,
    "<=": lambda a, b: a <= b,
    ">": lambda a, b: a > b,
    ">=": lambda a, b: a >= b,
    "==": lambda a, b: a == b,
    "!=": lambda a, b: a != b,
}
_DOC_CHARS = 160


def _tool_for(member: dict) -> str:
    """The tool a method runs through: ``inspect`` for a read, ``call`` for anything else."""
    return "inspect" if member["effect"] == "read" else "call"


# ---------------------------------------------------------------------------
# describe
# ---------------------------------------------------------------------------
def _short(doc: str) -> str:
    return doc if len(doc) <= _DOC_CHARS else doc[: _DOC_CHARS - 1] + "…"


def _signature(member: dict) -> str:
    parts = []
    for p in member.get("params", []):
        text = f"{p['name']}: {p['type']}" if p["type"] else p["name"]
        parts.append(text if p["required"] else f"{text} = …")
    return f"({', '.join(parts)}) -> {member.get('returns') or 'None'}"


def _units_context(solver: Any) -> tuple[str | None, str | None]:
    if solver is None:
        return None, None
    try:
        return solver.unit_system, _enums.FlowUnits(int(solver.flow_units)).name
    except Exception:
        return None, None


def _describe_target(name: str, solver: Any) -> dict[str, Any]:
    entry = cat.require_target(name)
    system, flow = _units_context(solver)
    fields, methods = [], []
    for m in cat.members(name).values():
        if m["form"] == "property":
            f = {
                "name": m["name"],
                "type": m["type"],
                "access": m["access"],
                "doc": _short(m["doc"]),
            }
            if "units" in m:
                f["units"] = cat.unit_label(m["units"], system, flow)
            if m.get("phases"):
                f["phases"] = m["phases"]
            fields.append(f)
        else:
            methods.append(
                {
                    "name": m["name"],
                    "tool": _tool_for(m),
                    "signature": _signature(m),
                    "doc": _short(m["doc"]),
                }
            )
    out: dict[str, Any] = {
        "target": name,
        "doc": _short(entry["doc"]),
        "fields": fields,
        "methods": methods,
    }
    for key in ("collection", "element", "key", "subtypes", "subtype_field", "construct"):
        if key in entry:
            out[key] = entry[key]
    subs = {
        t[len(name) + 1 :]: sorted(
            m["name"] for m in cat.members(t).values() if m["form"] == "property"
        )
        for t in cat.targets()
        if t.startswith(name + ".") and "." not in t[len(name) + 1 :]
    }
    if subs:
        out["subviews"] = subs
    if "collection" in entry:
        out["address"] = (
            f"get(kind='{name}', fields=[...]); inspect or call(target='{name}:<id>', ...); "
            f"sub-view fields as '<subview>.<field>'"
        )
    elif "construct" not in entry:
        out["address"] = f"get(kind='{name}', fields=[...]); inspect or call(target='{name}', ...)"
    return out


def _describe_overview(solver: Any) -> dict[str, Any]:
    targets = cat.targets()
    kinds = {}
    for name, entry in cat.element_kinds().items():
        info: dict[str, Any] = {"collection": entry["collection"]}
        if solver is not None:
            try:
                info["count"] = len(cat.resolve(solver, entry["collection"], None))
            except Exception:
                pass
        kinds[name] = info
    services = sorted(
        n
        for n, e in targets.items()
        if "collection" not in e and "construct" not in e and e.get("parent") in (None, "solver")
    )
    return {
        "element_kinds": kinds,
        "services": services,
        "standalone": {n: e["construct"]["args"] for n, e in targets.items() if "construct" in e},
        "functions": sorted(_FUNCTION_MODULES),
        "enums": sorted(cat.catalog()["enums"]),
        "how_to": (
            "describe('<kind or service>') lists fields and methods; get/set read and "
            "write fields of an element kind (sub-view fields as 'stats.max_depth') or "
            "of a service; inspect runs a listed method that only reads and call one that "
            "changes something or names a file (each method lists its tool), on a service "
            "('forcing'), an element ('node:J1', 'node:OUT1.outfall') or a standalone target; enum "
            "values are passed by name; describe('output') lists time-series variables."
        ),
    }


async def describe(ctx: Context, topic: str = "", session_id: str | None = None) -> dict:
    """Discover everything the engine exposes.

    "" lists element kinds, services, standalone targets and enums; "<kind>" or "<service>"
    (e.g. "node", "link", "groundwater2d", "forcing") lists fields and methods with
    type, units, read/write and lifecycle phases; "<target>.<member>" gives full detail;
    "enum:<Name>" lists enum members; "output" lists time-series variables;
    "capabilities" describes the engine build (features, threads, checkpoints). With
    session_id, units resolve to the model's unit system, element counts are shown and a
    service's current values are included ("options" lists every option).
    """
    session = await get_session(ctx, session_id) if session_id else None
    solver = session.solver if session else None

    def _run() -> dict:
        if not topic:
            return _describe_overview(solver)
        if topic.startswith("enum:"):
            name = topic[5:]
            if name not in cat.catalog()["enums"]:
                raise ToolError(
                    f"[{ErrorCode.VALIDATION_ERROR}] Unknown enum '{name}'."
                    f"{cat.suggest(name, cat.catalog()['enums'])}"
                )
            return {"enum": name, "members": cat.catalog()["enums"][name]}
        if topic == "output":
            return {
                kind: [m.lower() for m in cat.catalog()["enums"][enum]]
                for kind, enum in _OUTPUT_ENUMS.items()
            } | {"note": "Pollutant concentrations: variable 'quality:<pollutant id>'."}
        if topic == "capabilities":
            return capabilities()
        name = cat.canonical(topic)
        if name in cat.targets():
            out = _describe_target(name, solver)
            entry = cat.targets()[name]
            if solver is not None and "collection" not in entry and "construct" not in entry:
                try:
                    out["values"] = cat.service_values(solver, name)
                except Exception as exc:
                    out["values"] = f"unavailable: {type(exc).__name__}: {exc}"
            return out
        target, _, name = topic.rpartition(".")
        member = cat.member(target, name) if target else None
        if member is None:
            raise ToolError(
                f"[{ErrorCode.VALIDATION_ERROR}] Unknown topic '{topic}'."
                f"{cat.suggest(topic, cat.targets())}"
            )
        out = dict(member)
        if "units" in out:
            out["units"] = cat.unit_label(out["units"], *_units_context(solver))
        if "params" in out:
            out["signature"] = _signature(member)
        return out

    if session is None:
        return _run()
    return await session.call(_run)


# ---------------------------------------------------------------------------
# find / get / set
# ---------------------------------------------------------------------------
def _ids(solver: Any, kind: str) -> list[str]:
    collection = cat.resolve(solver, cat.require_kind(kind)["collection"], None)
    if len(collection) == 0:
        return []  # the bulk ID getters refuse a zero count
    ids = getattr(collection, "ids", None)
    if ids is not None and not callable(ids):
        return [str(i) for i in ids]
    return [str(e.id) for e in collection]


def _builder(session: SimSession) -> ModelBuilder:
    """The session's model builder, created on first use."""
    if session.builder is None:
        session.builder = ModelBuilder()
    return session.builder


def _owner(session: SimSession, target: str, key: str | None, base: Path | None = None) -> Any:
    """The live object behind a catalog target (the session's builder for ``builder``; for
    ``particle_tracker`` the session's tracking job over the 2D results file *key* names, or
    over its own 2D output)."""
    if target == "builder":
        return _builder(session)
    if target == "particle_tracker":
        return _particle_tracker(session, key, base or Path())
    return cat.resolve(session.require_solver(), target, key)


def _read(session: SimSession, member: dict, key: str | None, base: Path | None = None) -> Any:
    owner = _owner(session, member["target"], key, base)
    value = getattr(owner, member["name"])
    if member.get("type", "").startswith("ref:"):
        return getattr(value, "id", value)
    return value


def _parse_literal(text: str) -> Any:
    text = text.strip().strip("'\"")
    try:
        return float(text)
    except ValueError:
        return text


async def find(
    ctx: Context,
    session_id: str,
    kind: str,
    pattern: str | None = None,
    type: str | None = None,
    where: str | None = None,
    limit: int = 200,
    offset: int = 0,
) -> dict:
    """List object IDs of a kind, filtered by an ID regex, a subtype (e.g. "STORAGE", "PUMP"),
    and/or a field predicate such as "stats.max_depth > 2"."""
    session = await get_session(ctx, session_id)
    solver = session.require_solver()
    entry = cat.require_kind(kind)
    try:
        regex = re.compile(pattern) if pattern else None
    except re.error as exc:
        raise ToolError(f"[{ErrorCode.VALIDATION_ERROR}] Bad pattern '{pattern}': {exc}.") from None
    predicate = None
    if where:
        m = _WHERE.match(where)
        if not m:
            raise ToolError(
                f"[{ErrorCode.VALIDATION_ERROR}] where must look like "
                "'<field> <op> <value>' with op one of < <= > >= == !=."
            )
        predicate = (cat.field(kind, m.group(1)), _OPS[m.group(2)], _parse_literal(m.group(3)))
    subtype_member = (
        cat.members(kind).get(entry["subtype_field"]) if entry.get("subtype_field") else None
    )

    def _run() -> dict:
        matched, types = [], []
        for key in _ids(solver, kind):
            if regex and not regex.search(key):
                continue
            subtype = cat.to_json(_read(session, subtype_member, key)) if subtype_member else None
            if type and (subtype or "").upper() != type.upper():
                continue
            if predicate:
                member, op, value = predicate
                try:
                    current = cat.to_json(_read(session, member, key))
                    if current is None or not op(current, value):
                        continue
                except (TypeError, AttributeError):
                    continue
            matched.append(key)
            types.append(subtype)
        page = slice(offset, offset + limit)
        out: dict[str, Any] = {"kind": kind, "total": len(matched), "ids": matched[page]}
        if subtype_member:
            out["types"] = types[page]
        if offset + limit < len(matched):
            out["next_offset"] = offset + limit
        return out

    return await session.call(_run, context="find")


async def get(
    ctx: Context,
    session_id: str,
    kind: str,
    fields: list[str],
    ids: list[str] | None = None,
    limit: int | None = None,
    offset: int = 0,
) -> dict:
    """Read fields for objects of one kind as a table (one column per field).

    ids=None reads all objects using bulk reads. fields are catalog paths from `describe`,
    e.g. ["depth", "stats.max_depth", "storage.shape"]. A service such as "mass_balance" or
    "surface2d" is read the same way without ids. Values are in model units; units are
    returned alongside. limit caps the rows (default 200), or a service's arrays (default
    2,000); pass "next_offset" as offset to read on.
    """
    session = await get_session(ctx, session_id)
    solver = session.require_solver()
    base = get_session_manager(ctx).working_dir
    entry = cat.require_target(kind)
    members = {f: cat.field(kind, f) for f in fields}
    system, flow = await session.call(_units_context, solver)
    units = {
        f: cat.unit_label(m["units"], system, flow) for f, m in members.items() if "units" in m
    }

    if "collection" not in entry:

        def _service() -> dict:
            values, errors, more = {}, {}, []
            key = ids[0] if ids and kind == "particle_tracker" else None
            for f, m in members.items():
                try:
                    value, after = cat.page(
                        _read(session, m, key, base), offset, limit or cat.MAX_ARRAY
                    )
                    values[f] = cat.to_json(value, limit=max(limit or 0, cat.MAX_ARRAY))
                    more.append(after)
                except Exception as exc:
                    errors[f] = f"{type(exc).__name__}: {exc}"
            out = {"target": kind, "values": values, "units": units}
            if any(more):
                out["next_offset"] = max(filter(None, more))
            if errors:
                out["errors"] = errors
            return out

        return await session.call(_service, context="get")

    rows = limit or 200

    def _elements() -> dict:
        all_ids = _ids(solver, kind) if ids is None else list(ids)
        page = all_ids[offset : offset + rows]
        columns, errors = {}, {}
        for f, m in members.items():
            if ids is None and m.get("bulk"):
                bulk = cat.lookup_bulk(solver, m["bulk"])
                columns[f] = cat.to_json(bulk[offset : offset + rows], limit=rows)
                continue
            values = []
            for key in page:
                try:
                    values.append(cat.to_json(_read(session, m, key)))
                except Exception as exc:
                    values.append(None)
                    errors.setdefault(f, f"{type(exc).__name__}: {exc}")
            columns[f] = values
        out: dict[str, Any] = {
            "kind": kind,
            "ids": page,
            "columns": columns,
            "units": units,
            "total": len(all_ids),
        }
        if offset + rows < len(all_ids):
            out["next_offset"] = offset + rows
        if errors:
            out["errors"] = errors
        return out

    return await session.call(_elements, context="get")


async def set_fields(
    ctx: Context, session_id: str, kind: str, changes: list[dict[str, Any]]
) -> dict:
    """Write fields: changes = [{"id": "J1", "field": "max_depth", "value": 12.0}, ...].

    Omit "id" for a service such as "options.ext" or "climate". Each change is validated
    (writable, type, subtype, lifecycle state) and reported individually; valid changes
    apply even when others fail.
    """
    session = await get_session(ctx, session_id)
    tracker = kind == "particle_tracker"  # a job over results, not part of the model
    if not tracker:
        session.require_full("be changed")
    base = get_session_manager(ctx).working_dir
    cat.require_target(kind)

    def _run() -> dict:
        results = []
        if kind != "builder" and not tracker:
            session.edited(structure=False)
        for change in changes:
            key, name = change.get("id"), change.get("field", "")
            result: dict[str, Any] = {"id": key, "field": name}
            try:
                member = cat.field(kind, name)
                if member["access"] != "rw":
                    raise ToolError(f"[{ErrorCode.VALIDATION_ERROR}] '{kind}.{name}' is read-only.")
                owner = _owner(session, member["target"], key, base)
                value = change.get("value")
                current = (
                    getattr(owner, member["name"])
                    if member["type"] in cat.RECORD_ARGS and isinstance(value, dict)
                    else None
                )
                value = cat.coerce(value, member["type"], member["name"], base, current)
                setattr(owner, member["name"], value)
                result["ok"] = True
                result["value"] = cat.to_json(_read(session, member, key, base))
            except Exception as exc:
                result["ok"] = False
                result["error"] = (
                    str(exc) if isinstance(exc, ToolError) else f"{type(exc).__name__}: {exc}"
                )
            results.append(result)
        return {"kind": kind, "results": results, "applied": sum(1 for r in results if r["ok"])}

    return await session.call(_run, context="set")


# ---------------------------------------------------------------------------
# inspect / call
# ---------------------------------------------------------------------------
def _bind(member: dict, args: dict[str, Any], session: SimSession, base: Path) -> tuple[list, dict]:
    """Coerce JSON *args* to the catalog signature: positional up to the first gap."""
    params = member.get("params", [])
    known = {p["name"] for p in params}
    unknown = set(args) - known
    if unknown:
        raise ToolError(
            f"[{ErrorCode.VALIDATION_ERROR}] Unknown argument(s) {sorted(unknown)} for "
            f"{member['path']}{_signature(member)}."
        )
    positional, keywords, gap = [], {}, False
    for p in params:
        if "Solver" in p["type"] and "Callable" not in p["type"] and p["name"] not in args:
            value = session.require_solver()  # e.g. HotStart.apply(solver)
        elif p["name"] not in args:
            if p["required"]:
                raise ToolError(
                    f"[{ErrorCode.VALIDATION_ERROR}] Missing argument '{p['name']}' "
                    f"for {member['path']}{_signature(member)}."
                )
            gap = True
            continue
        else:
            if "Callable" in p["type"]:
                raise ToolError(
                    f"[{ErrorCode.NOT_SUPPORTED}] {member['path']} takes a Python callback "
                    f"('{p['name']}'), which cannot be passed over MCP."
                )
            # The reader's path names an HDF5 object; args.file selects the file.
            arg_base = (
                None if member.get("target") == "surface_output" and p["name"] == "path" else base
            )
            value = cat.coerce(args[p["name"]], p["type"], p["name"], arg_base)
        if gap or p.get("keyword_only"):
            keywords[p["name"]] = value
        else:
            positional.append(value)
    return positional, keywords


def _item(obj: Any, name: str, member: dict, args: dict[str, Any]) -> Any:
    params = member.get("params", [])
    for p in params:
        if p["required"] and p["name"] not in args:
            raise ToolError(
                f"[{ErrorCode.VALIDATION_ERROR}] Missing argument '{p['name']}' "
                f"for {member['path']}{_signature(member)}."
            )
    key_type = params[0]["type"] if params else ""
    if name == "items":
        return list(obj.items()) if hasattr(obj, "items") else list(enumerate(obj))
    key = cat.coerce(args.get("key"), key_type)
    if name == "get_item":
        return obj[key]
    if name == "set_item":
        obj[key] = cat.coerce(args.get("value"), member["params"][1]["type"])
        return obj[key]
    del obj[key]
    return None


_ROOT_CLASSES = {
    "output": OutputReader,
    "geopackage": GeoPackage,
    "hotstart": HotStart,
    "xsect": XSectionGeometry,
    "builder": ModelBuilder,
    "surface_output": Output2DReader,
    "trace": FlowTracer,
    "heat_snapshot": HeatSnapshot,
}
#: Adapters for targets only a newer engine has: each joins _ROOT_CLASSES when its class exists.
_NEWER_ROOTS = {"particle_tracker": ParticleTracker, "particle_trace": ParticleTrace}
_ROOT_CLASSES.update({name: cls for name, cls in _NEWER_ROOTS.items() if cls is not None})
# Roots that live only in the Python process that builds them.
_PROCESS_ONLY = {
    "split_frame": "Native split frames require in-process Python ownership and cannot be "
    "passed over MCP.",
    "refinement_forest": "A refinement forest lives only in the Python process that builds it "
    "and cannot be kept between MCP calls; build it with openswmm.engine.RefinementForest.",
}
# Objects the session caches and closes itself.
_CACHED = {"output", "geopackage", "builder", "surface_output"}
_US_FT_TO_M = 0.3048


def _surface_results(session: SimSession, file: Any, base: Path, arg: str = "file") -> str:
    """The path of a 2D results file: *file* (passed as args.*arg*), or the session's own
    2D output."""
    if file is None:
        if session.state != "ENDED":
            raise ToolError(
                f"[{ErrorCode.INVALID_STATE}] The session's 2D output is read after "
                f"run(until='end'); or pass args.{arg} with a 2D results path."
            )
        results = session.require_solver().open_results()
        try:
            if results.surface is None:
                raise ToolError(
                    f"[{ErrorCode.NOT_SUPPORTED}] The model writes no 2D output "
                    f"([2D_OPTIONS] OUTPUT_FILE); pass args.{arg} with a 2D results path."
                )
            file = results.surface.reader.path
        finally:
            results.close()
    return str(cat.coerce(file, "PathLike", "path", base))


def _surface_reader(session: SimSession, file: Any, base: Path) -> Output2DReader:
    """A cached reader of a 2D results file: *file*, or the session's own 2D output."""
    path = _surface_results(session, file, base)
    key = f"surface:{path}"
    if key not in session.readers:
        session.readers[key] = Output2DReader(path)
    return session.readers[key]


def _tracer(session: SimSession) -> FlowTracer:
    """A flow tracer over the session model's network (link lengths in meters)."""
    if "trace" not in session.readers:
        solver = session.require_solver()
        scale = _US_FT_TO_M if solver.unit_system == "US" else 1.0
        nodes = [TraceNode(n.id, NodeType(int(n.type))) for n in solver.nodes]
        links = [
            TraceLink(
                link.id,
                link.from_node.index,
                link.to_node.index,
                LinkType(int(link.type)),
                float(link.length) * scale,
            )
            for link in solver.links
        ]
        session.readers["trace"] = FlowTracer(nodes, links)
    return session.readers["trace"]


def _particle_key(session: SimSession, results: Any, base: Path) -> str:
    """Where the session keeps its tracking job over a 2D results file: *results*, or the
    session's own 2D output."""
    return f"particles:{_surface_results(session, results, base, 'results_path')}"


def _particle_tracker(session: SimSession, results: Any, base: Path) -> ParticleTracker:
    """The session's tracking job over a 2D results file. It keeps its sources, targets and
    last run between calls, until its ``close`` or the session's."""
    key = _particle_key(session, results, base)
    if key not in session.readers:
        session.readers[key] = ParticleTracker(key.removeprefix("particles:"))
    return session.readers[key]


def _particle_trace(session: SimSession, path: Any, base: Path) -> ParticleTrace:
    """A particle trace file, opened for one call: *path*, or the file the session's tracking
    job wrote (its newest job's, when it tracks several results files)."""
    if path is None:
        written = [
            job.run_info.output_path
            for job in session.readers.values()
            if isinstance(job, ParticleTracker) and job.run_info is not None
        ]
        if not written:
            raise ToolError(
                f"[{ErrorCode.INVALID_STATE}] No tracking job of this session has written a "
                "trace: call particle_tracker.run, or pass args.path with a trace file."
            )
        path = written[-1]
    return ParticleTrace(str(cat.coerce(path, "PathLike", "path", base)))


def _heat_snapshot(session: SimSession) -> HeatSnapshot:
    """The session's heat-state snapshot, taken on first use."""
    if "heat_snapshot" not in session.readers:
        session.readers["heat_snapshot"] = HeatSnapshot(session.require_solver())
    return session.readers["heat_snapshot"]


def _xsect(session: SimSession, args: dict[str, Any], base: Path) -> XSectionGeometry:
    """Build the section a kernel call works on: constructor args, or {"from": {...}}."""
    spec = args.pop("from", None)
    if spec is not None:
        spec = dict(spec)
        via = spec.pop("method", "")
        member = cat.members("xsect").get(via)
        if member is None or not member.get("static"):
            raise ToolError(
                f"[{ErrorCode.VALIDATION_ERROR}] 'from.method' must be one of "
                "from_curve, from_link, from_street, from_transect."
            )
        if via == "from_link":
            spec["link"] = session.require_solver().links[spec["link"]]
        positional, keywords = _bind(member, spec, session, base)
        return getattr(XSectionGeometry, via)(*positional, **keywords)
    missing = [a for a in ("shape", "geom1", "units") if a not in args]
    if missing:
        raise ToolError(
            f"[{ErrorCode.VALIDATION_ERROR}] xsect needs {missing} (or a "
            '\'from\' spec such as {"method": "from_street", ...}).'
        )
    shape = cat.coerce(args.pop("shape"), "XSectShape")
    geoms = [float(args.pop(g, 0.0)) for g in ("geom1", "geom2", "geom3", "geom4")]
    return XSectionGeometry(shape, *geoms, units=args.pop("units"))


def _standalone(
    session: SimSession, target: str, member: dict, args: dict[str, Any], base: Path
) -> Callable[[], Any]:
    """Take a standalone target's constructor arguments out of *args*; return a factory for
    the object its method runs on (constructed or cached), so the method's own arguments
    are checked before anything is opened."""
    if target not in _ROOT_CLASSES:

        def _unsupported() -> Any:
            reason = _PROCESS_ONLY.get(target, f"'{target}' has no MCP handler.")
            raise ToolError(f"[{ErrorCode.NOT_SUPPORTED}] {reason}")

        return _unsupported
    if member.get("static"):
        if target == "xsect" and isinstance(args.get("link"), str):
            args["link"] = session.require_solver().links[args["link"]]
        return lambda: _ROOT_CLASSES[target]
    if target in _CACHED and member["name"] == "close":
        raise ToolError(
            f"[{ErrorCode.NOT_SUPPORTED}] The session opens and closes '{target}' readers itself."
        )
    if target == "xsect":
        section = _xsect(session, args, base)
        return lambda: section
    if target == "builder":
        if member["name"] == "to_solver":
            raise ToolError(
                f"[{ErrorCode.NOT_SUPPORTED}] A built model cannot run in place: write it with "
                "call(target='builder', method='write', args={'path': ...}) and open_model it."
            )
        return lambda: _builder(session)
    if target == "surface_output":
        file = args.pop("file", None)  # a method argument may itself be named 'path'
        return lambda: _surface_reader(session, file, base)
    if target in ("trace", "heat_snapshot"):
        make = _tracer if target == "trace" else _heat_snapshot
        if member["name"] == "close":
            return lambda: _ClosingHandle(session, target, make)
        return lambda: make(session)
    if target == "particle_tracker":
        results = args.pop("results_path", None)
        if member["name"] == "close":
            return lambda: _ClosingHandle(session, _particle_key(session, results, base))
        return lambda: _particle_tracker(session, results, base)
    path = args.pop("path", None)
    if target == "particle_trace":
        return lambda: _particle_trace(session, path, base)
    if target == "output":
        return lambda: session.output_reader(
            str(cat.coerce(path, "PathLike", "path", base)) if path else None
        )
    if path is None:
        raise ToolError(f"[{ErrorCode.VALIDATION_ERROR}] '{target}' needs a 'path' argument.")
    path = str(cat.coerce(path, "PathLike", "path", base))
    if target == "geopackage":

        def _gpkg() -> GeoPackage:
            key = f"gpkg:{path}"
            if key not in session.readers:
                session.readers[key] = GeoPackage(path)
            return session.readers[key]

        return _gpkg
    return lambda: HotStart.open(path)  # the last of _ROOT_CLASSES


class _ClosingHandle:
    """``close`` on a session-cached handle: closes it and forgets it."""

    def __init__(self, session: SimSession, key: str, make: Callable[..., Any] | None = None):
        self._session, self._key, self._make = session, key, make

    def close(self) -> None:
        handle = self._session.readers.pop(self._key, None)
        if handle is not None:
            handle.close()


def _require_tool(tool: str, member: dict) -> None:
    """Refuse a method sent to the tool its effect does not belong to, naming the other."""
    right = _tool_for(member)
    if right != tool:
        why = "only reads" if right == "inspect" else f"has the effect '{member['effect']}'"
        raise ToolError(f"[{ErrorCode.NOT_SUPPORTED}] {member['path']} {why}: use {right}.")


def _page(result: Any, offset: int, limit: int) -> dict:
    """The page of a method's result as JSON; ``truncated`` when anything was left out."""
    cut: list[int] = []
    value, after = cat.page(result, offset, limit)
    out = {"result": cat.to_json(value, limit=max(limit, cat.MAX_ARRAY), cut=cut)}
    if cut or after:
        out["truncated"] = True
    if after:
        out["next_offset"] = after
    return out


async def _dispatch(
    ctx: Context,
    tool: str,
    session_id: str,
    target: str,
    method: str,
    args: dict[str, Any] | None,
    offset: int,
    limit: int,
) -> dict:
    session = await get_session(ctx, session_id)
    base = get_session_manager(ctx).working_dir
    args = dict(args or {})
    called = {"target": target, "method": method}
    if target in _FUNCTION_MODULES:
        functions = cat.catalog()["functions"].get(f"_{target}", {})
        if method not in functions:
            raise ToolError(
                f"[{ErrorCode.VALIDATION_ERROR}] Unknown function '{method}'."
                f"{cat.suggest(method, functions)}"
            )
        member = dict(functions[method], path=f"{target}.{method}")
        _require_tool(tool, member)
        positional, keywords = _bind(member, args, session, base)
        result = getattr(_FUNCTION_MODULES[target], method)(*positional, **keywords)
        return called | _page(result, offset, limit)

    name, key = cat.parse_target(target)
    entry = cat.require_target(name)
    name = cat.canonical(name)
    if name == "solver" and method in cat.SOLVER_DENY:
        raise ToolError(
            f"[{ErrorCode.NOT_SUPPORTED}] Use the open_model/run/session/save tools for "
            f"solver.{method}."
        )
    member = cat.member(name, method)
    if member is None or member["form"] == "property":
        methods = [m for m, e in cat.members(name).items() if e["form"] != "property"]
        hint = " It is a field: use get/set." if member else cat.suggest(method, methods)
        raise ToolError(
            f"[{ErrorCode.VALIDATION_ERROR}] '{method}' is not a method of '{name}'.{hint}"
        )
    _require_tool(tool, member)
    standalone, effect = "construct" in entry, member["effect"]
    if tool == "call" and not standalone:
        session.require_full("be changed or written")
    changes = effect in ("write", "structural") and not standalone and not args.get("dry_run")

    def _run() -> dict:
        if standalone:
            make = _standalone(session, name, member, args, base)
        else:
            solver = session.require_solver()
            make = lambda: cat.resolve(solver, name, key)  # noqa: E731
        if member["form"] == "item":
            result = _item(make(), method, member, args)
            if changes:
                session.edited(structure=effect == "structural")
            return _page(result, offset, limit)
        positional, keywords = _bind(member, args, session, base)
        obj = make()
        try:
            if changes:
                session.edited(structure=effect == "structural")
            return _page(getattr(obj, member["name"])(*positional, **keywords), offset, limit)
        finally:
            if name in ("hotstart", "particle_trace") and not member.get("static"):
                obj.close()

    return called | await session.call(_run, context=f"{target}.{method}")


async def inspect(
    ctx: Context,
    session_id: str,
    target: str,
    method: str,
    args: dict[str, Any] | None = None,
    offset: int = 0,
    limit: int = cat.MAX_ARRAY,
) -> dict:
    """Invoke an engine method that only reads: one `describe` lists with tool "inspect".

    It changes neither the model, the engine state nor any file. target and args are as for
    `call`, e.g. inspect("s", "spatial", "node_coords") or
    inspect("s", "xsect", "area", {"shape": "CIRCULAR", "geom1": 1.0, "units": "US", "depth": 0.5}).
    A method that changes something is refused and names `call`. Arrays are returned limit
    entries at a time: "truncated": true marks a cut one, "next_offset" where to read on.
    """
    return await _dispatch(ctx, "inspect", session_id, target, method, args, offset, limit)


async def call(
    ctx: Context,
    session_id: str,
    target: str,
    method: str,
    args: dict[str, Any] | None = None,
    offset: int = 0,
    limit: int = cat.MAX_ARRAY,
) -> dict:
    """Invoke an engine method that changes the model or engine state, or reads or writes a
    file: one `describe` lists with tool "call". A method that only reads runs through `inspect`.

    target is a service ("forcing", "tables", "controls", "surface2d", "reactions", ...),
    an element "<kind>:<id>[.<subview>]" such as "node:OUT1.outfall", a standalone target
    ("output", "xsect", "geopackage", "hotstart" with their constructor args; "builder" for a
    model authored from scratch, then write it and open_model it; "surface_output" for 2D
    results, args.file defaulting to the session's; "trace" for flow tracing over the
    session's network; "heat_snapshot"; "particle_tracker" for a particle tracking job over
    2D results, args.results_path defaulting to the session's; "particle_trace" for a trace
    file, args.path defaulting to the one that job wrote) or a function module
    ("datetime"). args are keyword arguments matching the catalog signature,
    e.g. call("s", "forcing", "node_lat_inflow", {"node": "J1", "value": 2.5, "persist": true}).
    """
    return await _dispatch(ctx, "call", session_id, target, method, args, offset, limit)
