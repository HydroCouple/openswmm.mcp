# Quick Start

This guide walks through a minimal workflow: opening a SWMM model, running a
simulation, and querying the results. All interactions happen through MCP
tools; the calls and results below are from a real session, shortened.

## Prerequisites

- The OpenSWMM MCP Server is installed and configured (see
  {doc}`installation` and {doc}`configuration`).
- You have a SWMM `.inp` model file in the server's working directory. The
  examples below use `site_drainage.inp`.

## Step 1: Open a Model

```text
open_model(path="site_drainage.inp", session_id="demo")
```

The server opens the file in the engine and returns object counts, key options,
the simulation window, file paths, and any warnings or input errors:

```json
{
  "session_id": "demo",
  "state": "OPENED",
  "counts": {"gage": 1, "link": 11, "node": 12, "pollutant": 1, "subcatchment": 7, "table": 1},
  "options": {"FLOW_UNITS": "CFS", "FLOW_ROUTING": "DYNWAVE", "ROUTING_STEP": "5"},
  "unit_system": "US",
  "start": "1998-01-01T00:00:00",
  "end": "1998-01-02T06:00:00"
}
```

## Step 2: Run the Simulation

```text
run(session_id="demo")
```

`run` reports progress while it works. When the simulation is finished it returns
the continuity errors and the files it wrote:

```json
{
  "session_id": "demo",
  "steps": 21647,
  "finished": true,
  "continuity_errors": {"runoff": -0.00111, "routing": 0.00026, "quality": {"TSS": -0.0192}},
  "continuity_note": "fractions: 0.001 means 0.1 %",
  "state": "ENDED"
}
```

## Step 3: Query Results

### Read fields

```text
get(session_id="demo", kind="node", fields=["invert_elev", "stats.max_depth"], ids=["J1", "J10"])
```

```json
{
  "ids": ["J1", "J10"],
  "columns": {"invert_elev": [4973.0, 4963.8], "stats.max_depth": [0.725, 1.760]},
  "units": {"invert_elev": "ft", "stats.max_depth": "ft"}
}
```

`describe(topic="node", session_id="demo")` lists every field that can be read.

### Summaries

```text
report(session_id="demo", name="flooding")
report(session_id="demo", name="mass_balance")
```

`flooding` ranks the flooded nodes by volume (none, in this model);
`mass_balance` gives volumes and continuity errors.

### Retrieve a time series

```text
timeseries(source="demo", kind="node", ids=["J1"], variable="depth")
```

Returns the depth at J1 at every report time, downsampled when the series is
long, with its peaks kept.

## Step 4: Close the Session

When you are done, close the session to release engine resources:

```text
session(action="close", session_id="demo")
```

## Next Steps

- Explore all available tools in the {doc}`../user-guide/tools` reference.
- Browse model data through `swmm://` resources described in
  {doc}`../user-guide/resources`.
- Use guided prompts for common workflows in {doc}`../user-guide/prompts`.
- Try a what-if scenario, build a model from scratch or keep design alternatives in
  one project with the examples in {doc}`../user-guide/examples`.
