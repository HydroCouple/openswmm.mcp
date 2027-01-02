"""Each bundled skill's tool sequence, run end to end against a real model.

The skills (``src/openswmm_mcp/skills/*/SKILL.md``) tell an agent which tools
to call and what each step must verify. These tests follow those steps in
order through an MCP client, so a renamed tool, a changed argument or a
result that no longer carries what a step reads fails here rather than in a
user's session. The static check that skills only name real tools and fields
is ``test_code_and_resources.py``.
"""

from __future__ import annotations

import asyncio
import csv
import json
import shutil
from pathlib import Path

import numpy as np
import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError

from .conftest import Tools


@pytest.fixture
async def gym_tools(output_dir: Path, monkeypatch):
    """A client to a server with the gym toolset, as operational-optimization needs."""
    pytest.importorskip("openswmm_gymnasium")
    monkeypatch.setenv("OPENSWMM_MCP_WORKING_DIR", str(output_dir))
    monkeypatch.setenv("OPENSWMM_MCP_LOG_LEVEL", "WARNING")
    monkeypatch.setenv("OPENSWMM_MCP_TOOLSETS", "core,gym")
    from openswmm_mcp.server import build_server

    async with Client(build_server()) as client:
        yield Tools(client)


@pytest.fixture
async def ledger_tools(output_dir: Path, monkeypatch):
    """A client to a server with the ledger toolset, as verified-narrative needs."""
    monkeypatch.setenv("OPENSWMM_MCP_WORKING_DIR", str(output_dir))
    monkeypatch.setenv("OPENSWMM_MCP_LOG_LEVEL", "WARNING")
    monkeypatch.setenv("OPENSWMM_MCP_TOOLSETS", "core,ledger")
    from openswmm_mcp.server import build_server

    async with Client(build_server()) as client:
        yield Tools(client)


async def _results(tools, session_id: str) -> None:
    """Skill step 0: reuse ENDED results, otherwise run to the end."""
    state = await tools("session", action="state", session_id=session_id)
    if state["state"] != "ENDED":
        await tools("run", session_id=session_id, until="end")
    state = await tools("session", action="state", session_id=session_id)
    assert state["state"] == "ENDED"


async def _finished(tools, job_id: str) -> dict:
    """Poll a gym job until it ends."""
    for _ in range(1200):
        status = await tools("gym_job", action="status", job_id=job_id)
        if status["state"] in ("done", "failed", "cancelled"):
            break
        await asyncio.sleep(0.2)
    assert status["state"] == "done", status
    return status


def _log(status: dict) -> list[dict]:
    path = Path(status["output_dir"]) / "evaluations.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()]


async def test_calibrate_model(gym_tools, inp_path, output_dir):
    pytest.importorskip("scipy.stats")  # Latin hypercube: openswmm.gymnasium[sampling]
    tools = gym_tools
    model = Path(inp_path)
    original = model.read_bytes()
    # 1. Open and snapshot.
    await tools("open_model", path=inp_path, session_id="cal")
    summary = await tools("report", session_id="cal", name="summary")
    assert summary
    params = await tools(
        "get", session_id="cal", kind="subcatchment", fields=["width", "imperv_pct"]
    )
    baseline_width = params["columns"]["width"][0]
    sub = params["ids"][0]

    # 2. Baseline fit against observations (synthetic: baseline flow +10%) kept in the
    # model's folder, where a study names them and a revision carries them.
    await tools("run", session_id="cal")
    series = await tools(
        "timeseries", source="cal", kind="link", ids=["C1"], variable="flow", max_points=100000
    )
    observed = model.parent / "data" / "observed.csv"
    observed.parent.mkdir()
    with observed.open("w", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["time", "C1"])
        for t, v in zip(series["series"]["C1"]["times"], series["series"]["C1"]["values"]):
            writer.writerow([t, 1.1 * v])
    fit = await tools("compare", a=str(observed), b="cal", kind="link", variable="flow")
    baseline = fit["rows"][0]
    assert {"nse", "kge", "rmse", "volume_a", "volume_b"} <= set(baseline)
    (output_dir / "metrics.json").write_text(json.dumps({"baseline": baseline}, indent=2))

    # 3-4. The parameters as design factories; fit terms as the objective and metrics.
    fit_term = {"path": "link.flow", "element_id": "C1", "observed": "data/observed.csv"}
    spec = {
        "env_type": "cip",
        "inp_path": inp_path,
        "observations": {"node_depths": ["J1"]},
        "design_factories": [
            {
                "kind": "field_design",
                "params": {
                    "path": "subcatchment.width",
                    "ids": [sub],
                    "low": 0.5 * baseline_width,
                    "high": 2.0 * baseline_width,
                },
            }
        ],
        "reward_terms": [
            {"kind": "fit_to_observed", "params": fit_term | {"metric": m}}
            for m in ("nse", "kge", "rmse")
        ],
        "objectives": ["nse_C1"],
    }
    await tools("gym_config", action="create", name="calibration", spec=spec)
    validated = await tools("gym_config", action="validate", name="calibration")
    assert validated["valid"], validated

    # 5. Sample, with the acceptance rule in the study.
    rule = {
        "thresholds": [{"metric": "nse_C1", "at_least": 0.5}, {"metric": "kge_C1", "at_least": 0.5}]
    }
    job = await tools(
        "gym_job",
        action="start",
        config="calibration",
        optimization={"algorithm": "lhs", "budget": 8, "seed": 2, "acceptance": rule},
    )
    status = await _finished(tools, job["job_id"])
    assert all(set(r["metrics"]) == {"nse_C1", "kge_C1", "rmse_C1"} for r in _log(status))

    # 6. Behavioral set.
    accepted = await tools("gym_score", action="behavioural", job_id=job["job_id"])
    assert accepted["members"] and Path(accepted["path"]).is_file()
    assert all(m["metrics"]["nse_C1"] >= 0.5 for m in accepted["members"])

    # 7. Prediction bands.
    bands = await tools("gym_score", action="bands", job_id=job["job_id"], series=["link.flow:C1"])
    with Path(bands["files"]["link.flow:C1"]).open() as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == bands["report_times"] > 0
    assert all(float(r["q0.05"]) <= float(r["q0.5"]) <= float(r["q0.95"]) for r in rows)

    # 8. Write the chosen member to a new model; its fit is the member's.
    chosen = max(accepted["members"], key=lambda m: m["metrics"]["nse_C1"])
    await tools("open_model", path=inp_path, session_id="chosen")
    await tools(
        "gym_score",
        action="apply_design",
        job_id=job["job_id"],
        evaluation=chosen["evaluation"],
        session_id="chosen",
    )
    saved = await tools("save", session_id="chosen", path="calibrated.inp")
    await tools("open_model", path=saved["path"], session_id="check")
    await tools("run", session_id="check")
    again = await tools("compare", a=str(observed), b="check", kind="link", variable="flow")
    assert again["rows"][0]["nse"] == pytest.approx(chosen["metrics"]["nse_C1"], rel=1e-3)
    assert model.read_bytes() == original


async def test_capacity_assessment(tools, inp_path, output_dir):
    # 0. Results exist.
    await tools("open_model", path=inp_path, session_id="cap")
    await _results(tools, "cap")
    counts = (await tools("describe", session_id="cap"))["element_kinds"]
    n_links, n_nodes = counts["link"]["count"], counts["node"]["count"]

    # 1. Macro assessment.
    balance = await tools("report", session_id="cap", name="mass_balance")
    assert balance
    for name in ("storage", "pumps"):
        await tools("report", session_id="cap", name=name)

    # 2. Granular assessment and geometry.
    capacity = await tools("report", session_id="cap", name="capacity", top=n_links)
    assert "max_filling" in json.dumps(capacity)
    flooding = await tools("report", session_id="cap", name="flooding", top=n_nodes)
    assert flooding is not None
    coords = await tools("inspect", session_id="cap", target="spatial", method="node_coords")
    assert coords["result"]
    spatial = await tools("describe", topic="spatial")
    assert {"link_vertices", "subcatchment_polygon"} <= set(json.dumps(spatial).split('"'))
    await tools(
        "inspect", session_id="cap", target="spatial", method="link_vertices", args={"link": "C1"}
    )
    await tools(
        "inspect",
        session_id="cap",
        target="spatial",
        method="subcatchment_polygon",
        args={"sub": 0},
    )
    xsect = await tools("get", session_id="cap", kind="link", fields=["xsect.shape", "xsect.g1"])
    assert len(xsect["ids"]) == n_links

    # 3. Temporal analysis.
    system = await tools("timeseries", source="cap", kind="system", ids=[], variable="flooding")
    assert system["series"]["system"]["times"]
    await tools("timeseries", source="cap", kind="node", ids=["J1"], variable="depth")
    await tools("timeseries", source="cap", kind="link", ids=["C1"], variable="flow")

    # Uncontrolled discharge: outfalls and their treatment tags.
    outfalls = await tools("find", session_id="cap", kind="node", type="OUTFALL")
    ids = [row["id"] if isinstance(row, dict) else row for row in outfalls["ids"]]
    assert ids
    await tools("get", session_id="cap", kind="node", fields=["tag"])
    detail = await tools(
        "get", session_id="cap", kind="node", ids=ids, fields=["outfall.type", "outfall.route_to"]
    )
    assert detail["ids"] == ids

    # 4. Deliverable tables.
    exported = await tools(
        "export",
        session_id="cap",
        path="links.csv",
        kind="link",
        fields=["stats.max_filling", "stats.max_flow"],
    )
    assert exported["rows"] == n_links


@pytest.mark.integration
def _storms(folder: Path) -> list[dict]:
    """Three storms on the twin-tank gage, written beside the model."""
    (folder / "rain").mkdir()
    storms = []
    for day, (name, peak) in enumerate((("short", 6.0), ("long", 3.0), ("burst", 12.0)), start=2):
        start = f"2024-01-{day:02d}T00:00:00"
        rows = "".join(
            f"2024-01-{day:02d}T00:{10 * (i + 1):02d}:00,{peak * f}\n"
            for i, f in enumerate((0.3, 1.0, 0.6, 0.2))
        )
        (folder / "rain" / f"{name}.csv").write_text("time,rain\n" + rows)
        storms.append(
            {
                "name": name,
                "series": f"rain/{name}.csv",
                "gage": "RG",
                "start": start,
                "end": f"2024-01-{day:02d}T04:00:00",
            }
        )
    return storms


async def test_operational_optimization(gym_tools, output_dir):
    pytest.importorskip("platypus")
    from openswmm_gymnasium.benchmarks.b01_twin_tank import SCENARIO_INP

    tools = gym_tools
    inp = output_dir / "twin_tank.inp"
    shutil.copy(SCENARIO_INP, inp)

    # 0. Baseline.
    await tools("open_model", path=str(inp), session_id="base")
    await _results(tools, "base")
    baseline = await tools("report", session_id="base", name="mass_balance")
    (output_dir / "baseline_objectives.json").write_text(json.dumps(baseline, indent=2))

    # 1. Resolve the controllable structures.
    orifices = await tools("find", session_id="base", kind="link", type="ORIFICE")
    assert orifices["ids"]

    # 2. Reactive control loop, one control interval per iteration.
    await tools("open_model", path=str(inp), session_id="rtc")
    finished, steps = False, 0
    while not finished:
        advanced = await tools("run", session_id="rtc", until="+15m")
        finished = advanced["finished"]
        state = await tools("get", session_id="rtc", kind="node", fields=["depth", "volume"])
        await tools("get", session_id="rtc", kind="link", fields=["depth", "flow"])
        if finished:
            break
        t1 = state["columns"]["depth"][state["ids"].index("T1")]
        setting = 1.0 if t1 > 4.0 else 0.25
        changes = [{"id": "ORIF", "field": "target_setting", "value": setting}]
        result = await tools("set", session_id="rtc", kind="link", changes=changes)
        assert all(r["ok"] for r in result["results"]), result
        steps += 1
        assert steps < 100
    assert steps >= 10  # a 4 h event at 15 min intervals

    # 3. Open-loop schedule search, then apply the chosen design.
    described = await tools("gym_describe")
    assert "schedule" in json.dumps(described)
    spec = {
        "env_type": "schedule",
        "inp_path": str(inp),
        "structure_ids": ["ORIF"],
        "n_points": 4,
        "control_interval_seconds": 900,
        "observations": {"node_depths": ["T1", "T2"]},
        "reward_terms": [
            {"kind": "uncontrolled_discharge", "params": {"link_ids": ["OUT"]}},
            {"kind": "storage_underutilization", "params": {"node_ids": ["T1", "T2"]}},
        ],
        # Three storms in the model's folder, each run in its own window; the worst counts.
        "events": _storms(inp.parent),
        "event_aggregation": "max",
    }
    await tools("gym_config", action="create", name="twin", spec=spec)
    validated = await tools("gym_config", action="validate", name="twin")
    assert validated["valid"], validated
    job = await tools(
        "gym_job",
        action="start",
        config="twin",
        optimization={"algorithm": "nsga2", "budget": 8, "population_size": 4, "seed": 3},
    )
    status = await _finished(tools, job["job_id"])
    for record in _log(status):
        for term in ("uncontrolled_discharge", "storage_underutilization"):
            per_event = [record["metrics"][f"{term}@{e['name']}"] for e in spec["events"]]
            assert record["metrics"][term] == max(per_event)
    pareto = await tools("gym_score", action="pareto", job_id=job["job_id"])
    assert pareto["front"]
    front = pareto["front"]
    reference = [max(row[k] for row in front) * 1.1 + 1.0 for k in range(len(front[0]))]
    scored = await tools(
        "gym_score",
        action="score",
        job_id=job["job_id"],
        indicators=["hypervolume"],
        reference_point=reference,
    )
    assert scored
    applied = await tools("gym_score", action="apply_design", job_id=job["job_id"])
    written = json.loads(Path(applied["schedule_path"]).read_text())
    assert len(written["schedule"]["ORIF"]) == 4


async def test_verified_narrative(ledger_tools, inp_path):
    tools = ledger_tools
    # 1. Run to the end.
    await tools("open_model", path=inp_path, session_id="vn")
    await _results(tools, "vn")

    # 2. Commit.
    committed = await tools("tally", action="commit", session_id="vn")
    tally_id, root = committed["tally_id"], committed["root"]
    assert tally_id.startswith("vn/") and root

    # 3. List the facts.
    listing = await tools("tally", action="facts", tally_id=tally_id)
    facts = listing["facts"]
    assert facts

    # 4-5. Narrative from the facts, citing every material diagnostic; claims from citations.
    def material(f):
        return (f["scope"] == "diagnostic" and f["value"] != 0) or f["attr"].endswith(
            "continuity_error_pct"
        )

    cited = [f for f in facts if material(f)]
    assert any(f["attr"].endswith("continuity_error_pct") for f in cited)
    extra = [f for f in facts if f["id"].startswith("f:link:") and f["scope"] == "output"][:1]
    sentences = []
    claims = []
    for f in [*extra, *cited]:
        unit = f" {f['unit']}" if f["unit"] else ""
        sentences.append(f"{f['entity']} {f['attr']} is {f['value']}{unit} [{f['id']}].")
        claims.append({"fact_id": f["id"], "value": f["value"]})
    narrative = " ".join(sentences)

    # 6. Verify.
    result = await tools(
        "tally", action="verify", tally_id=tally_id, claims=claims, narrative=narrative
    )
    assert result["summary"]["status"] == "verified", result
    assert result["coverage"]["uncited"] == [] and result["bare"] == []

    # 7. Footer from the results.
    footer = (
        f"verified against tally {tally_id}, {len(claims)} claims, "
        f"coverage {result['summary']['coverage']} (root {root})"
    )
    assert footer.startswith("verified against tally vn/") and "coverage 1.0" in footer


async def test_model_provenance(ledger_tools, inp_path, output_dir):
    tools = ledger_tools
    await tools("open_model", path=inp_path, session_id="mp")
    await _results(tools, "mp")

    layer = output_dir / "pipes.geojson"
    features = [
        {
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [float(i), 0.0]},
            "properties": {"FACILITYID": fid},
        }
        for i, fid in enumerate(["C2", "J2", "J11"])
    ]
    layer.write_text(json.dumps({"type": "FeatureCollection", "features": features}))
    note = output_dir / "inspection.md"
    note.write_text("# Inspection\n\nConduit C2 shows root intrusion near the outlet.\n")

    reg = await tools("sources", action="register", path=str(layer), role="network",
                      crs="local:feet")  # fmt: skip
    await tools("sources", action="register", path=str(note), role="document", crs="local:feet")
    source_id = reg["source"]["source_id"]
    await tools("sources", action="link", session_id="mp", source_id=source_id,
                rule="id_match", params={"key": "FACILITYID"})  # fmt: skip

    # 1. List the sources.
    listing = await tools("sources", action="list")
    assert {s["role"] for s in listing["sources"]} >= {"network", "document"}

    # 2. Lineage.
    lineage = await tools("sources", action="lineage", session_id="mp",
                          element_kind="link", element_id="C2")  # fmt: skip
    assert lineage["count"] >= 1
    edge = lineage["edges"][0]
    assert edge["source_id"] == source_id and edge["feature_key"] and edge["rule"] == "id_match"

    # 3. Locate.
    found = await tools("locate", session_id="mp", element_kind="link", element_id="C2")
    query = found["query"]
    assert query["buffer_unit"] == "ft" and query["crs"] == "local:feet"
    assert query["buffer"] == 25.0
    c2 = next(e for e in found["elements"] if e["id"] == "C2")
    assert any(x["source_id"] == source_id for x in c2["lineage"])
    assert any("C2" in m["text"] for m in found["mentions"])
    assert found["excluded"]["crs_incompatible"] == []
    assert {"outside_buffer", "not_yet_valid", "retired"} <= set(found["excluded"])

    # 4. The provenance block, verbatim.
    prov = found["provenance"]
    for key in ("buffer", "buffer_unit", "crs", "spatial", "sources", "model_sha256",
                "as_of", "as_known", "ledger_path"):  # fmt: skip
        assert key in prov
    assert {s["id"] for s in prov["sources"]} >= {source_id}


async def test_scenario_management(tools, inp_path, output_dir):
    """scenario-management: open a project, branch, commit, compare, run, hand over a patch."""
    await tools("open_model", path=inp_path)
    await tools("save", session_id="default", path="model.gpkg")
    opened = await tools("open_model", path="model.gpkg", session_id="p")
    assert opened["files"]["project"].endswith("model.gpkg")

    async def scenario(action, **arguments) -> dict:
        return await tools("scenario", session_id="p", action=action, **arguments)

    assert (await scenario("status"))["status"]["base_revision_id"] == ""
    first = await scenario("commit", message="Existing system")
    assert first["changed"] and not first["status"]["dirty"]
    assert first["status"]["scenario"] == "Baseline"
    await scenario("create", name="upsized-trunk")
    assert (await scenario("switch", ref="upsized-trunk"))["status"]["scenario"] == "upsized-trunk"
    change = {"id": "C10", "field": "xsect", "value": ["TRAPEZOIDAL", 4.0, 5, 5, 5]}
    done = await tools("set", session_id="p", kind="link", changes=[change])
    assert done["results"][0]["ok"], done
    assert (await scenario("commit", message="Deepen C10 to 4 ft"))["changed"]
    span = {"ref": "Baseline", "to_ref": "upsized-trunk"}
    assert {c["object_id"] for c in (await scenario("compare", **span))["items"]} == {"C10"}

    base = await tools(
        "export", session_id="p", path="base.inp", format="inp_revision", ref="Baseline"
    )
    await tools("open_model", path=base["path"], session_id="base")
    for session_id in ("base", "p"):
        await _results(tools, session_id)
    assert await tools("compare", a="base", b="p", kind="node", variable="depth")

    patch = await scenario("patch_create", path="upsize.swmmpatch", **span)
    await tools("export", session_id="p", path="history.json", format="prov")
    await scenario("switch", ref="Baseline")
    check = await scenario("check_patch", path=patch["path"])
    assert (check["conflicts"], check["applied"]) == (0, False)
    applied = await scenario("apply_patch", path=patch["path"], message="Take the upsizing")
    assert applied["applied"] and applied["refused"] is None and applied["revision_id"]


def _section_row(text: str, section: str, row: str) -> str:
    """*text* with *row* added at the top of an ``.inp`` section."""
    head = f"[{section}]\n"
    assert text.count(head) == 1, section
    return text.replace(head, head + row + "\n")


async def test_model_qa_check(tools, inp_path, output_dir):
    """model-qa-check: what the engine reports, and what the skill has to look for itself."""
    good = Path(inp_path).read_text(encoding="utf-8")

    async def opened(name: str, text: str) -> dict:
        path = output_dir / f"{name}.inp"
        path.write_text(text, encoding="utf-8")
        return await tools("open_model", path=str(path), session_id=name, lenient=True)

    async def find(session_id: str, **where) -> list[str]:
        return (await tools("find", session_id=session_id, **where))["ids"]

    async def start(session_id: str) -> dict:
        clone = f"{session_id}-start"
        await tools("session", action="clone", session_id=session_id, new_session_id=clone)
        try:
            return await tools("run", session_id=clone, until="+10m")
        finally:
            await tools("session", action="close", session_id=clone)

    # 1. A lenient open lists the errors; 2. a model with errors cannot be cloned.
    bad = await opened("bad", _section_row(good, "SUBCATCHMENTS", "SX RainGage NOPE 1 550 100 2 0"))
    assert bad["error_count"] == len(bad["errors"]) == 1
    assert bad["errors"][0]["section"] == "SUBCATCHMENTS" and bad["errors"][0]["line"]
    state = await tools("session", action="state", session_id="bad", offset=0)
    assert state["errors"] == bad["errors"]
    with pytest.raises(ToolError, match="ERROR 209"):
        await start("bad")
    # 5. No outlet, and an imperviousness of 550 % that reads as 100.
    subs = await tools(
        "get",
        session_id="bad",
        kind="subcatchment",
        fields=["outlet", "gage", "area", "imperv_pct", "width", "slope"],
    )
    row = subs["ids"].index("SX")
    assert subs["columns"]["outlet"][row] is None and subs["columns"]["imperv_pct"][row] == 100

    # 2-3. Without an outfall the model opens cleanly; only the start refuses it.
    lines = good.splitlines()
    ends = [i for i, line in enumerate(lines) if line.strip() == "[OUTFALLS]"]
    close = next(i for i in range(ends[0] + 1, len(lines)) if lines[i].startswith("["))
    kept = [line for line in lines[: ends[0]] + lines[close:] if line.split()[:1] != ["C11"]]
    dry = await opened("dry", "\n".join(kept) + "\n")
    assert not dry.get("errors") and await find("dry", kind="node", type="OUTFALL") == []
    with pytest.raises(ToolError, match="ERROR 145"):
        await start("dry")

    async def turned(session_id: str, path: str) -> list[str]:
        """The conduits whose ends in the model are the reverse of those in the file."""
        links = await tools(
            "get", session_id=session_id, kind="link", fields=["from_node", "to_node"]
        )
        columns = links["columns"]
        ends = dict(zip(links["ids"], zip(columns["from_node"], columns["to_node"])))
        source = Path(path).read_text(encoding="utf-8")
        rows = source[source.index("[CONDUITS]\n") :].split("\n[", 1)[0].splitlines()[1:]
        drawn = [row.split()[:3] for row in rows if row.strip() and not row.startswith(";")]
        return [link for link, a, b in drawn if ends[link] == (b, a)]

    # 3-4. Isolated and adverse parts: the engine says nothing about any of them. With J11
    # raised by 3 ft, C10 is adverse, and so is C2, which enters J11 4 ft above its invert.
    plain = await opened("plain", good)
    assert await turned("plain", plain["files"]["inp"]) == []
    odd = _section_row(good, "JUNCTIONS", "JX 4970 5 0 0 0")
    raised = [
        line.replace("4963 ", "4966 ") if line.split()[:2] == ["J11", "4963"] else line
        for line in odd.splitlines()
    ]
    result = await opened("odd", "\n".join(raised) + "\n")
    assert not result.get("errors") and (await start("odd"))["state"] == "RUNNING"
    assert await find("odd", kind="node", where="degree == 0") == ["JX"]
    fields = ["slope", "length", "roughness", "xsect.shape", "xsect.g1", "barrels"]
    links = await tools(
        "get", session_id="odd", kind="link", fields=["from_node", "to_node", *fields]
    )
    pairs = list(zip(links["columns"]["from_node"], links["columns"]["to_node"]))
    assert await find("odd", kind="link", type="CONDUIT", where="slope < 0") == []
    assert await turned("odd", result["files"]["inp"]) == ["C2", "C10"]
    reached, todo = set(), await find("odd", kind="node", type="OUTFALL")
    while todo:
        node = todo.pop()
        reached.add(node)
        todo += [b if a == node else a for a, b in pairs if node in (a, b)]
        todo = [n for n in todo if n not in reached]
    assert set(await find("odd", kind="node")) - reached == {"JX"}
    assert await find("odd", kind="link", type="CONDUIT", where="slope < 0.001") == []
    assert await find("odd", kind="link", type="CONDUIT", where="slope < 0.002") == ["C2"]

    # 6. The rain the engine will apply lies in the simulation period.
    gage = await tools(
        "get",
        session_id="odd",
        kind="gage",
        fields=["data_source", "rain_type", "rain_interval", "scale_factor", "rainfall_series"],
    )
    series = gage["columns"]["rainfall_series"][0]
    assert result["start"] <= series[0]["time"] <= series[-1]["time"] <= result["end"]
    # 7. No 2D surface.
    assert (await tools("report", session_id="odd", name="2d"))["active"] is False


#: The Type II table of the design-storm-check skill, read from the skill itself.
def _type_ii() -> list[tuple[float, float]]:
    from openswmm_mcp.skills import __file__ as package

    text = (Path(package).parent / "design-storm-check" / "SKILL.md").read_text(encoding="utf-8")
    table = text[text.index("## NRCS Type II") :].split("Source:")[0]
    cells = [
        [c.strip() for c in line.strip("|").split("|")]
        for line in table.splitlines()
        if line.startswith("| ") and "fraction" not in line
    ]
    pairs = [(row[i], row[i + 1]) for row in cells for i in (0, 2, 4) if row[i]]
    return sorted((float(h), float(f)) for h, f in pairs)


async def test_design_storm_check(tools, inp_path, output_dir):
    """design-storm-check: a 4 in, 24 h Type II storm in a clone; the model stays as it was."""
    depth, step_h = 4.0, 0.1
    original = Path(inp_path).read_bytes()
    # 1-2. Open, clone, and see what the storm replaces.
    await tools("open_model", path=inp_path, session_id="base")
    clone = await tools("session", action="clone", session_id="base", new_session_id="storm")
    assert clone["state"] == "OPENED" and clone["unit_system"] == "US"
    gages = await tools(
        "get",
        session_id="storm",
        kind="gage",
        fields=["data_source", "timeseries", "rain_type", "rain_interval", "scale_factor"],
    )
    used = await tools("get", session_id="storm", kind="subcatchment", fields=["gage"])
    gage = gages["ids"][0]
    assert set(used["columns"]["gage"]) == {gage}

    # 3. The hyetograph, from the skill's own table.
    curve = _type_ii()
    assert curve[0] == (0.0, 0.0) and curve[-1] == (24.0, 1.0)
    assert all(a[1] < b[1] for a, b in zip(curve, curve[1:]))
    hours, fractions = zip(*curve)
    steps = round(24 / step_h)
    total = depth * np.interp(np.arange(steps + 1) * step_h, hours, fractions)
    rate = np.diff(total) / step_h
    assert rate.sum() * step_h == pytest.approx(depth)
    assert rate.max() == pytest.approx(1.37 * depth)

    # 4-5. Into the clone, at the start of its simulation, with the window to match.
    day = 35796.0  # 1998-01-01, in days since 1899-12-30
    points = [[day + i * step_h / 24, float(v)] for i, v in enumerate(rate)] + [[day + 1, 0.0]]
    added = {"target": "tables", "method": "add_timeseries", "args": {"ts_id": "DESIGN"}}
    await tools("call", session_id="storm", **added)
    await tools(
        "call",
        session_id="storm",
        target="table:DESIGN",
        method="replace_points",
        args={"points": points},
    )
    changes = [
        {"id": gage, "field": "rain_type", "value": "INTENSITY"},
        {"id": gage, "field": "rain_interval", "value": 360},
        {"id": gage, "field": "scale_factor", "value": 1.0},
    ]
    done = await tools("set", session_id="storm", kind="gage", changes=changes)
    assert all(r["ok"] for r in done["results"]), done
    await tools(
        "call",
        session_id="storm",
        target=f"gage:{gage}",
        method="set_timeseries",
        args={"ts_id": "DESIGN"},
    )
    window = {
        "start_datetime": "1998-01-01T00:00:00",
        "report_start_datetime": "1998-01-01T00:00:00",
        "end_datetime": "1998-01-02T12:00:00",
    }
    changes = [{"field": field, "value": value} for field, value in window.items()]
    done = await tools("set", session_id="storm", kind="options", changes=changes)
    assert all(r["ok"] for r in done["results"]), done

    # 6. The rain the engine will apply is the storm.
    applied = await tools("get", session_id="storm", kind="gage", fields=["rainfall_series"])
    series = applied["columns"]["rainfall_series"][0]
    assert sum(p["value"] for p in series) * step_h == pytest.approx(depth, rel=1e-6)
    assert max(p["value"] for p in series) == pytest.approx(1.37 * depth, rel=1e-6)
    assert window["start_datetime"] <= series[0]["time"]
    assert series[-1]["time"] <= window["end_datetime"]

    # 7-8. Run and judge; what fell on the model is the design depth over its area.
    ran = await tools("run", session_id="storm", until="end")
    assert ran["finished"] and abs(ran["continuity_errors"]["routing"]) < 0.05
    areas = await tools("get", session_id="storm", kind="subcatchment", fields=["area"])
    fell = await tools("report", session_id="storm", name="subcatchments", top=100)
    acres = sum(areas["columns"]["area"])
    volume = sum(row["total_precip"] for row in fell["rows"])  # ft3
    assert volume == pytest.approx(acres * 43560 * depth / 12, rel=1e-3)
    flooding = await tools("report", session_id="storm", name="flooding", top=12)
    capacity = await tools("report", session_id="storm", name="capacity", top=11)
    assert flooding["total"] == len(flooding["rows"])
    assert all({"max_filling", "surcharge_time"} <= set(row) for row in capacity["rows"])

    # 9. Saved to a new file, the storm travels with it; the original is untouched.
    saved = await tools("save", session_id="storm", path="model_10yr_24h.inp")
    await tools("open_model", path=saved["path"], session_id="again")
    again = await tools("get", session_id="again", kind="gage", fields=["timeseries"])
    assert again["columns"]["timeseries"] == ["DESIGN"]
    assert Path(inp_path).read_bytes() == original


def _hazard(d: float, v: float, dv: float) -> int:
    """The lowest class of the overland-flood-mapping skill whose three limits hold."""
    limits = [(0.3, 0.3, 2.0), (0.6, 0.5, 2.0), (0.6, 1.2, 2.0), (1.0, 2.0, 2.0), (4.0, 4.0, 4.0)]
    for number, (product, depth, velocity) in enumerate(limits, start=1):
        if dv <= product and d <= depth and v <= velocity:
            return number
    return 6


async def test_overland_flood_mapping(tools, inp_path, output_dir):
    """overland-flood-mapping: maxima from the results file, bounds on depth x velocity."""
    # 1. A 1D model has no surface; the meshed one does.
    await tools("open_model", path=inp_path, session_id="flat")
    assert (await tools("report", session_id="flat", name="2d"))["active"] is False
    source = Path(__file__).parent / "data" / "twod_example.inp"
    inp = output_dir / source.name
    shutil.copy(source, inp)
    await tools("open_model", path=str(inp), session_id="s")
    surface = await tools("report", session_id="s", name="2d")
    n_cells = surface["values"]["n_cells"]
    assert surface["active"] and n_cells == 8

    # 2-3. Run, then continuity.
    await _results(tools, "s")
    after = await tools("report", session_id="s", name="2d")
    assert abs(after["values"]["continuity_error"]) < 0.05

    # 4. The maxima, one value per cell, all SI; a long array comes in pages.
    async def read(name: str, **page) -> dict:
        path = {"path": f"/Mesh2_face_{name}"}
        where = {"session_id": "s", "target": "surface_output"}
        return await tools("call", **where, method="read", args=path, **page)

    names = ("max_depth", "max_velocity", "area", "x", "y", "time_max_depth")
    cells = {name: (await read(name))["result"] for name in names}
    assert {len(values) for values in cells.values()} == {n_cells}
    first = await read("max_depth", limit=5)
    rest = await read("max_depth", offset=first["next_offset"], limit=5)
    assert first["result"] + rest["result"] == cells["max_depth"]
    for name, unit in (("max_depth", "m"), ("max_velocity", "m s-1"), ("area", "m2")):
        about = await tools(
            "call",
            session_id="s",
            target="surface_output",
            method="attributes",
            args={"path": f"/Mesh2_face_{name}"},
        )
        assert about["result"]["units"] == unit

    # 5-6. The product of the maxima bounds the product at every report time from above, to 0.2 %:
    # the engine samples the maxima about every 30 s, so a report time can fall on a higher value.
    ids = [str(i) for i in range(n_cells)]
    series = {}
    for variable in ("depth", "vx", "vy"):
        out = await tools(
            "timeseries", source="s", kind="cell", ids=ids, variable=variable, max_points=100000
        )
        series[variable] = [np.array(out["series"][i]["values"], dtype=float) for i in ids]
    classes = {}
    for i in range(n_cells):
        d, v = cells["max_depth"][i], cells["max_velocity"][i]
        if d < 0.05:
            continue
        speed = np.hypot(series["vx"][i], series["vy"][i])
        lower = float(np.nanmax(series["depth"][i] * speed))
        assert lower <= d * v * (1 + 2e-3)
        assert _hazard(d, v, lower) <= _hazard(d, v, d * v)
        classes[i] = _hazard(d, v, d * v)
    assert classes and max(classes.values()) >= 4  # 0.78 m deep at up to 3.8 m/s

    # 7-8. Extent, and what feeds it: rain and the boundary. J1 fills to its rim and spills nothing.
    flooded = sum(cells["area"][i] for i in classes)
    assert 0 < flooded <= sum(cells["area"]) == pytest.approx(400.0)
    assert (await tools("report", session_id="s", name="flooding", top=4))["rows"] == []

    # Step 4's other way, for a model without a results file: stop short of the end.
    text = inp.read_text(encoding="utf-8")
    lines = [line for line in text.splitlines() if not line.startswith("OUTPUT_FILE")]
    bare = output_dir / "no_results_file.inp"
    bare.write_text("\n".join(lines) + "\n", encoding="utf-8")
    await tools("open_model", path=str(bare), session_id="bare")
    await tools("run", session_id="bare", until="2024-01-01T05:59:30")

    async def live(method: str, **args):
        where = {"session_id": "bare", "target": "surface2d"}
        return (await tools("inspect", **where, method=method, args=args))["result"]

    assert await live("get_stat_max_depths") == pytest.approx(cells["max_depth"], rel=1e-3)
    assert await live("get_stat_max_velocities") == pytest.approx(cells["max_velocity"], rel=1e-3)
    assert await live("get_triangle_area", idx=0) == pytest.approx(cells["area"][0])
    centroid = await live("get_triangle_centroid", idx=0)
    assert centroid[:2] == pytest.approx([cells["x"][0], cells["y"][0]])
    await tools("run", session_id="bare", until="end")
    with pytest.raises(ToolError):
        await live("get_stat_max_depths")
    with pytest.raises(ToolError, match="OUTPUT_FILE"):
        await tools("timeseries", source="bare", kind="cell", ids=["0"], variable="depth")


def test_every_skill_has_a_walkthrough():
    from openswmm_mcp.skills import __file__ as package

    skills = {p.parent.name.replace("-", "_") for p in Path(package).parent.glob("*/SKILL.md")}
    assert {name for name in skills if f"test_{name}" not in globals()} == set()
