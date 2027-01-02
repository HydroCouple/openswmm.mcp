# Changelog

All notable changes to **openswmm.mcp** are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

A clean break from the v1 tool surface. v1 registered 663 tools (about 143k
tokens of definitions), more than MCP clients such as Claude Desktop load.
v2 registers 16 core tools (about 19k characters) that reach every property
and method of the engine's Python API through the engine catalog.
`docs/user-guide/tools.md` maps every v1 namespace to its v2 tool. The package
version is now `0.2.0.dev0`.

### Removed

- **All 663 v1 tools** (`lifecycle_*`, `query_*`, `nodes_*`, `links_*`,
  `forcing_*`, `twod_*`, `hotstart_*`, `analysis_*`, `gym_*`, ...). No aliases
  are kept.
- **The SWMM 5 (legacy) backend.** Every session runs the handle-based
  OpenSWMM 6 engine. `save(profile="SWMM5")` still writes a SWMM 5 compatible
  `.inp`.
- The `engine` optional extra: `openswmm>=6.0.0a4.dev5` is now a required
  dependency, and the server needs an engine catalog of revision 2 or later
  (`openswmm.engine.catalog`).
- `openswmm_mcp.gym_support.config`, `.registry` and `.envs`: the environment
  spec layer moved to `openswmm_gymnasium.spec`, and the `gym` extra now
  installs `openswmm.gymnasium[spec]`.

### Added

- **Three skills**, contributed by @razaali10 in #2 and rewritten for the v2 tools:
  `model-qa-check` (input errors, a trial start, isolated and unconnected parts, adverse and
  nearly flat conduits, rain outside the simulation period), `design-storm-check` (a
  synthetic storm put into a clone of the model, checked before it runs, and a pass/fail
  verdict) and `overland-flood-mapping` (extent and H1 to H6 hazard classes from the 2D
  results file, with bounds on depth times velocity).
- **Skills installed from the HydroCouple Registry.** The server reads the per-user
  component folder that SWMMVis installs into (`HYDROCOUPLE_COMPONENTS_HOME`, or the
  platform's per-user data folder) and serves the skills in it beside the bundled ones. An
  installed skill is named `<id>/<skill-name>`, so it can never replace a bundled skill, and
  its text comes under a notice with its author, source and tier, which calls it
  third-party unless HydroCouple released it (tier `official` or `bundled`). It is served
  only when its receipt, manifest and `SKILL.md` pass the server's checks, among them that the manifest and `SKILL.md` still have the size and SHA-256 the receipt
  records for them; anything else is left out and the reason is logged. The server only
  reads the folder.
- `swmm://skills` shows each skill's `source`, `tier`, `id`, `version` and `vendor`, and
  `unavailable` when a skill names tools or toolsets the running server does not have.
- `scripts/skills_manifest.py` writes the HydroCouple component manifest that lists the
  bundled skills as one skill pack, `org.hydrocouple.openswmm.mcp.skills`. The tools and
  toolsets each skill names are declared in `src/openswmm_mcp/skills/component.json`.
- **Merging and updating scenarios.** `scenario` gains `merge` and `resolve` (combine another
  revision into the model three ways and answer its conflicts, then `commit`), `update_from`
  and `update_undo` (carry a scenario's new revisions into the scenarios built on it, by
  rebase or merge, with a dry run, and take an update back), `attach` and `attachments` (text
  kept with a revision, such as a map view) and `journal` (a revision's journal entries one
  by one). `check_patch` and `apply_patch` take the `three_way` mode. On an engine whose
  history lacks one of these the action answers `NOT_SUPPORTED`. The arguments they add take
  the budget for every tool definition together from 40,000 to 42,000 characters.
- **2D rainfall by region and in bulk** (HydroCouple/openswmm.engine#411).
  `surface2d.rainfall_tags` reads and edits the `[2D_RAINFALL]` rows, and
  `surface2d.force_rainfall_bulk` forces many cells in one call. The gym toolset lists
  openswmm.gymnasium's `surface_rainfall` and `region_rainfall_factor` where it has them.
- `call` runs `Solver.set_run_controller`, which names what drives a run, and
  `Solver.set_run_series`, which adds the RDII or land use series to the next run without
  changing the model. Call it after any edits: a run that rebuilds an edited model forgets it.
- **One detailed LID report file** (HydroCouple/openswmm.engine#127). The engine pin moves to
  e9f0a267. `describe('enum:FilePathRole')` lists `LID_REPORT_ALL`, the one file that
  `[REPORT] LID_REPORT` names for every LID unit: it is the option `RPT_LID_REPORT`, and
  `get_file_path` and `set_file_path` take its role. `SERIES LID` now holds the twelve values of
  a detailed report row, which the output's `report_series` lists. `call` also reaches
  `geopackage.run_surface_file`.
- **Particle tracking over 2D results.** `call` reaches the engine's `particle_tracker` and
  `particle_trace` targets. The tracker is a job the session keeps between calls: add
  sources (a `ParticleSource` is passed as JSON, e.g. `{"kind": "POINT", "points": [[x, y]]}`)
  and arrival targets, then `run` writes the trace file; it tracks the session's own 2D
  output unless `results_path` names another file, and `close` discards it. The trace
  reader opens the file the job wrote, or the one `path` names. Needs an engine with
  `openswmm_particle_tracking.h`. The tracker's fields are read with `get` and its `settings`
  (numerics) and `schedule` (release) are changed with `set`, on kind `particle_tracker`: the
  value is an object naming the fields to change, e.g.
  `{"field": "schedule", "value": {"particle_count": 200}}`, and the rest keep their values.
  They address the job over the session's 2D output, or over the results file `id` (`ids` for
  `get`) names. Setting them needs no full session and does not mark the model as edited. The
  fields of the other standalone targets are still not reachable through `get`/`set`.
- Development releases: a tag such as `v0.2.0.dev1` publishes that version to PyPI
  without a version commit. Every tag must now fit the committed version
  (`scripts/release_version.py`) and pass the whole test suite before it publishes.
- **Scenarios, revisions and patches** (16 core tools). `open_model` opens a `.gpkg` project,
  and the new `scenario` tool keeps its history: commit, create, switch, compare, revert and
  tag, and write, check and apply `.swmmpatch` files. Commits and runs record the server's
  user, the journal and this client, never a name the caller gives. An edit another program
  saved to the project is not overwritten. `save(format="swmmpatch")` writes the uncommitted
  changes; `export(format="inp_revision")` writes any revision as `.inp` and
  `export(format="prov")` the history as PROV-JSON. A `manage_scenarios` prompt and a
  `scenario-management` skill walk through it.
- **`edit(action="change_units")`** restates a model in other flow units, or keeps its numbers
  (`convert=false`); `dry_run=true` only reports.
- **Input errors with their section and line**, in `open_model` and, page by page, in
  `session(action="state")`.
- **`open_model(mode="metadata" | "period")`** reads only part of a large `.inp`. Such a
  session answers questions and refuses to be run, changed or written.
- **Long results in pages**: `inspect`, `call` and a service read with `get` take `offset` and
  `limit` and return `next_offset`, so nothing past 2,000 entries is out of reach.
- **Calibration with uncertainty, and searches over storms.** `gym_score(action="behavioural")`
  keeps a finished calibration's accepted evaluations by the study's acceptance rule (or a
  given `rule`) and writes `behavioural-set.json`; `gym_score(action="bands")` runs them and
  writes the 5, 50 and 95 % quantiles of simulated series at every report time under
  `bands/`. The `calibrate-model` skill now samples a study scored by `fit_to_observed`
  terms, then takes the behavioral set, its bands and the chosen member;
  `operational-optimization` searches over an event set. A platform study's `derive`
  records the values a discrete dimension chose. openswmm.gymnasium `>=0.1.0.dev2`.
- **Sidecar files on the platform.** `platform_model(action="upload", files=[...])` packages
  files in the model's folder that the model does not reference (observations, storm rain)
  with the revision; `derive` carries the ones the study's env config names into the
  derived revision.
- **`compare` uses openswmm.gymnasium's fit metrics** (`rewards.fit`), the one implementation calibration objectives use, and adds the Kling-Gupta efficiency; its other numbers are unchanged. `openswmm.gymnasium>=0.1.0.dev1` is now a core dependency (its base install adds only gymnasium and numpy).
- **`platform_model(action="derive")`**: a platform study's evaluation becomes a revision
  that names its base revision, study, evaluation and design. `gym_score(action="apply_design")`
  now writes every design kind through the job's own factories with the values the evaluation
  used (a `link_diameter` rescales the whole section, as it was scored, instead of setting
  `geom1`).
- **Local runs can leave platform-format manifests** (opt-in, `OPENSWMM_MCP_LOCAL_MANIFESTS=true`,
  with the `platform` extra): a `run` that starts from an opened model writes `<session>/local/<run id>/` with the model as it ran
  (edits included) packaged with its revision manifest, and an `attempt/` folder
  (`attempt.json`, `run.json`, `summary.json`, `model.rpt`, `model.out`) whose actor names
  the journal and the call that started the run. Without the platform toolset the journal
  names itself as the session and the operating-system login as the person. The water
  ontology loads both like a platform run.
- **`platform_finding`** (extra `ontology`): records an answer as a water-ontology
  `AgentFinding` over rows built from the cited runs' manifests and this session's journal,
  and returns the verifier's verdict for every number it cites.
- **Tool-call journal**: one JSON line per tool call under `<working_dir>/journal/`, with the
  call's effect, argument and result checksums, times and tool call id; `platform_run` sends
  that id to the platform. **Resource** `swmm://ontology/context`: the water ontology's
  agent context, vendored.
- **Platform toolset** (`OPENSWMM_MCP_TOOLSETS=core,platform`, extra `platform`): seven
  tools over `hydrocouple_platform.client.PlatformClient` that list targets and workflows,
  package and upload a model as a revision, estimate, submit, follow and read runs.
  `platform_results` returns provenance first and reads the run summary by checksum,
  without downloading the report or the binary output. The server signs in with an agent
  session credential and refuses a person's token.
- **`inspect` beside `call`** (15 core tools). A cataloged method runs through `inspect`
  when the engine catalog gives it the effect `read`, and through `call` otherwise; each
  refuses the other's methods and names the right tool. `describe` lists the tool of every
  method. Read calls that used `call` (for example `spatial.node_coords`) move to `inspect`.
- **Tool annotations**: `describe`, `find`, `get`, `inspect`, `timeseries`, `report` and
  `compare` carry the MCP read-only hint; `set`, `call` and `edit` the destructive hint, so a
  client can approve reads without approving changes.
- `inspect` and `call` add `"truncated": true` when an array was cut.
- The server requires engine catalog schema 2 (every method carries an effect).
- **Optional ledger toolset** (`OPENSWMM_MCP_TOOLSETS=core,ledger`): one `tally`
  tool commits a finished run's facts to a salted hash tree, lists them for
  citation, verifies claims and narratives claim by claim, and discloses single
  facts to a reviewer. A `verified-narrative` skill and prompt walk a writer through
  citing every number. Reviewers can check a disclosed fact offline with
  `python -m openswmm_mcp.ledger verify-proof`, given only the root and fact count.
  Standard library only; see `docs/user-guide/ledger.md`.
- **Provenance ledger** (`core,ledger`): `sources` registers the files a
  model was built from (GeoJSON, `.md`/`.txt`, `.csv`, `.inp`, with `.gpkg`/`.shp`
  and PDF as file-only or pypdf-gated), links source features to model elements by
  `id_match`, `nearest` or `manual` rules, reports lineage and document mentions,
  and retires sources. `locate` returns the elements, features, mentions and
  exclusions within a buffer of an element or point, as of and as known at a time.
  Sources in an incompatible CRS are listed and left out, never reprojected by guess.
  `tally` also commits a `sources_root` over the linked sources.
- **`model-provenance` skill** for tracing a model element or location back to its
  sources.
- **`ledger` optional extra** (`pip install 'openswmm.mcp[ledger]'`: `shapely`,
  `pyproj`) for buffer search, `nearest` links and reprojection.
- **14 core tools**: `open_model`, `run`, `session`, `save`, `describe`,
  `find`, `get`, `set`, `call`, `edit`, `timeseries`, `report`, `compare`,
  `export`. `describe`, `find`, `get`, `set` and `call` are driven by the
  engine catalog, so new engine capabilities need no new tool code.
- **5 gym tools** (`gym_describe`, `gym_config`, `gym_env`, `gym_job`,
  `gym_score`), registered with `OPENSWMM_MCP_TOOLSETS=core,gym`. Environment
  specs can observe any numeric engine field (`observations.fields`) or
  per-cell 2D quantity (`observations.cell_fields`) and actuate any writable
  field (`field_setpoint`). Spec errors keep their error code.
- **`builder` target** for `call`, `get` and `set`: author a model from
  scratch in a session-cached `ModelBuilder`, write it, then `open_model` it.
- **`run_python`** (opt-in, stdio only, `OPENSWMM_MCP_ENABLE_PYTHON=true`):
  Python with the session's Solver in scope.
- Resources `swmm://catalog`, `swmm://catalog/{target}`, `swmm://sessions` and
  `swmm://session/{id}/summary`; the workflow prompts and skills are rewritten
  for the new tools.
- Structural edits (`edit`, editor methods through `call`) are rebuilt on the
  next `run`: the model is written to `<name>_edited.inp`, test-opened and
  reopened, so a model the engine refuses leaves the session unchanged.
- `session(action="clone")` continues from the source's time and hydraulic
  state; `session(action="reset")` keeps earlier edits.
- CI tests every cataloged field and service against real models
  (`test_catalog_contract.py`), calls every cataloged method with the
  catalog's signature (`test_method_contract.py`), walks each bundled skill's
  tool sequence end to end (`test_skill_walkthroughs.py`), launches the server
  over stdio the way Claude Desktop does, and caps the tool count and
  definition size (`test_server_budget.py`).
- Unit labels come from the engine catalog (`openswmm.engine.catalog.unit_label`),
  shared with openswmm.gymnasium.
- **`describe("capabilities")`** reports the engine build
  (`openswmm.engine.capabilities()`). `describe` resolves shared-view names to
  their canonical target (`surface2d.groundwater` is `groundwater2d`), and with
  a `session_id` returns a service's current values: `describe("options")`
  lists every option through the engine's own key enumeration.
- **2D and live results.** `timeseries`, `compare` and `export` read 2D cell and
  edge series (`kind="cell"` / `"edge"`, ids `"12"` / `"12:3"`) and species,
  and `timeseries(live=True)` reads a running session's 1D output.
- **`call` reaches flow tracing (`trace`), the 2D results reader
  (`surface_output`) and heat snapshots.** Methods that take a Python callback
  are refused, naming the method.
- **Optimization jobs run on `openswmm_gymnasium.optimize`.** `gym_job` evaluates
  each population in parallel on local worker processes
  (`optimization.workers`, default all but one CPU, at most 8). An engine
  crash fails only its candidate (`optimization.on_failure`: `"fail"` or
  `"penalty"`) instead of the server.
- The tool budget test reserves room for the 7 `platform_*` tools of the cloud
  execution platform plan (core + gym + platform ≤ 26 tools, 40k characters).
  The server instructions and `open_model` mark text read from model and result
  files as data, not instructions.

### Fixed

- The package asks for `fastmcp`, not `fastmcp[auth]`: fastmcp 3 has no such extra, so pip
  warned about it on every install. The authentication providers come with fastmcp itself.
  Reported by @razaali10 in #2.
- The server tells clients its own version; it gave FastMCP's.
- **Deleting a curve, series or pattern still in use** names the objects that use it and goes
  on with the other ids, instead of failing the whole call with "Unknown error". A property
  refused while adding an object no longer hides the ones that were set.
- **What rebuilds the model before a run** comes from the engine catalog's effect rather than
  from the method's name: a `dry_run` or a new plugin search path no longer does, and a rename
  does, through `call` and `edit` alike.
- A GeoPackage results file records who started the run.
- `call` refuses `solver.advance_to`, `open_metadata`, `open_simulation_period` and
  `open_results`, which left the session out of step with its solver.
- Catalog paths the engine renamed, and views shared by two paths, work in every tool and not
  only in `describe`. A plugin can be named by its id where a file is also accepted.
- The model builder survives a session reset.
- The README and examples set a conduit's size through `xsect`; `xsect.g1` is read-only.
- `report(name="groundwater")` raised `KeyError` on every meshed model: the
  catalog target is now `groundwater2d`.
- `set` on a cross-section changed nothing: its geometry fields are read-only.
  `link.xsect` now takes `[shape, g1, g2, g3, g4]` or a mapping.
- `find` and `get` on an element kind the model has none of (subcatchments in a
  2D-only model) returned an engine error; they now return no rows.
- `get_item`, `set_item` and `delete_item` through `call` name a missing `key`
  or `value` instead of failing inside the engine.
- A refused tool call (a missing argument, a lifecycle phase) is logged as one
  line. FastMCP logged each refusal with a full traceback, about 0.1 s apiece.
- `python -m openswmm_mcp` (and the `openswmm.mcp` script) now honor
  `OPENSWMM_MCP_TRANSPORT` and `OPENSWMM_MCP_HTTP_PORT`, and the HTTP/SSE
  transports apply the configured JWT/OAuth verifier (`create_auth` was never
  wired into the server).
