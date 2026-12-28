---
name: model-qa-check
description: "Use this skill to check a SWMM model for authoring errors before trusting it: 'check this model', 'QA this .inp', 'is this set up correctly', 'why won't this model run', or before starting another workflow on a model you have not seen. It covers input errors and warnings, isolated or unconnected parts, missing outfalls, adverse and nearly flat conduits, implausible parameters, and rain that misses the simulation period. Triggers include 'sanity check', 'QA/QC', 'validate', 'disconnected nodes', 'review before submission'. Do NOT use to interpret results such as flooding or capacity (use capacity-assessment), or to judge agreement with measurements (use calibrate-model)."
---

# Check a model before trusting it

## Overview

This is a check of the model definition. It reports; it changes nothing. Findings
come in two kinds that must not be mixed: **engine findings**, which are errors and
warnings the engine itself gives, and **review findings**, which are values you
judge unusual and an engineer may have good reasons for.

## Inputs you must confirm before starting

- Path to the model.
- Whether the user has a design standard with limits (minimum slope, cover,
  roughness by material). With none, use the ranges below and name them.

## Workflow

1. **Open leniently.** `open_model(path=..., session_id='qa', lenient=True)`. A strict
   open stops at the first error; a lenient one lists them. Read `errors` (each with
   its section and line), `error_count` and `warnings`;
   `session(action='state', session_id='qa', offset=...)` pages through the rest.
   → verify: the number of errors you list equals `error_count`.

2. **Try to start it.** Some faults appear only when a run starts: a model with no
   outfall opens without a word. If there were no errors,
   `session(action='clone', session_id='qa', new_session_id='qa-start')`,
   `run(session_id='qa-start', until='+10m')`, note any error, then
   `session(action='close', session_id='qa-start')`. With errors, the clone is
   refused; skip this step and say that it could not be done.

3. **Outfalls and connections.**
   - `find(session_id='qa', kind='node', type='OUTFALL')`: none is an error.
   - `find(session_id='qa', kind='node', where='degree == 0')`: nodes with no link.
   - `get(session_id='qa', kind='link', fields=['from_node', 'to_node'])`: walk the
     links in code, ignoring direction, from the outfalls. Every node you do not
     reach belongs to a part that cannot drain.

4. **Conduits.**
   `get(session_id='qa', kind='link', fields=['slope', 'length', 'roughness', 'xsect.shape', 'xsect.g1', 'barrels'])`.
   - *Adverse slope.* Under dynamic wave routing the engine turns an adverse conduit
     end for end as it opens the model, so `slope` is never negative here. Compare
     `from_node` and `to_node` with the conduit's row in the `[CONDUITS]` section of
     the file (`files.inp`): a conduit whose ends are swapped is adverse as drawn.
     If you cannot read the file, say that this check was not done.
   - *Nearly flat.* `find(session_id='qa', kind='link', type='CONDUIT', where='slope < 0.001')`.
   - *Roughness* outside 0.009 to 0.03 for a closed pipe, or to 0.15 for an open
     channel.
   - *A pipe smaller than the one that feeds it*, comparing `xsect.g1` across each
     node for the same shape.

5. **Subcatchments.**
   `get(session_id='qa', kind='subcatchment', fields=['outlet', 'gage', 'area', 'imperv_pct', 'width', 'slope'])`.
   Flag an empty `outlet` or `gage`, and an `area`, `width` or `slope` of zero or
   less. The engine cuts imperviousness to 0 to 100 %, so a typing error of 550
   reads as 100: list the ones at exactly 100.

6. **Rain.** `get(session_id='qa', kind='gage', fields=['data_source', 'rain_type', 'rain_interval', 'scale_factor', 'rainfall_series'])`.
   `rainfall_series` is the rain the engine will apply, as intensities. Flag a gage
   whose series is empty, whose times lie outside the simulation period (`start` and
   `end` in step 1), or whose total depth is implausible for the event.

7. **2D surface,** when `report(session_id='qa', name='2d')` says `active`: note the
   number of cells, and that this check does not cover the mesh.

## Reporting requirements

One table: kind (engine or review), severity (error, warning, look at), element,
what was found with its value, and where it came from (the engine's message, or the
range you used). Then one line: clean, warnings only, or errors. With errors, say
that results from this model should not be used until they are fixed. List the
checks you could not do.

## Guardrails

- Do not repair anything here. If the user wants a finding fixed, agree on the exact
  change first, then use `set` or `edit` and check again.
- A review finding is a question for the engineer. Tidal and backwater reaches are
  often flat or adverse on purpose.
- `crown_elev` of a node reads 0 until a run has started. Do not judge elevations by
  it.
- A clean check says the model is consistent. It does not say the model is right;
  only a comparison with measurements does.
