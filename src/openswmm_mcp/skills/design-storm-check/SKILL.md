---
name: design-storm-check
description: "Use this skill when the user wants a pass/fail answer for a SWMM model under a synthetic design storm: 'run the 10-year storm and tell me if it floods', 'check this against the 100-year event', 'does this development pass'. Triggers include 'design storm', 'return period', 'N-year storm', 'IDF curve', 'SCS / NRCS Type II', 'alternating block', 'hyetograph', 'development review check'. It builds the storm, replaces the rainfall in a copy of the model, runs it and gives a verdict. Do NOT use for a full capacity report on the model's own rainfall (use capacity-assessment), for calibration (use calibrate-model), or for 2D flood extent and hazard (use overland-flood-mapping)."
---

# Pass/fail check against a design storm

## Overview

One storm, one run, one verdict. The server has no design-storm generator: you
compute the hyetograph from a depth the user gives you and a named method, and
the engine shows you the rain it will apply before you run. The user's model is
never changed; the storm goes into a clone of the session.

## Inputs you must confirm before starting

- Path to the model (`open_model`).
- **The storm depth**, with its return period and duration, or a full
  depth-duration table for that return period. It comes from the user or from a
  source they name (NOAA Atlas 14, a local IDF curve, the drainage manual). Never
  supply one from memory: without a depth, stop and ask.
- **The temporal distribution** the reviewing authority requires. If the user has
  no requirement, use NRCS (SCS) Type II for 24 h, or alternating blocks when they
  gave a depth-duration table, and say that you chose it. Type II was drawn up for
  most of the interior United States; other regions, and authorities that adopted
  NOAA Atlas 14 distributions, use other curves, which the user must supply.
- **What counts as a failure.** Default: any node floods, or any conduit runs full
  (`max_filling` of 1). Many authorities allow surcharge in the larger storms, so
  ask, and report the two results separately in any case.

## Workflow

1. **Open and clone.** `open_model(path=..., session_id='base')`, then
   `session(action='clone', session_id='base', new_session_id='storm')`. Use one
   clone per return period. → verify: the clone is `OPENED`.

2. **Read the rainfall you replace.**
   `get(session_id='storm', kind='gage', fields=['data_source', 'timeseries', 'rain_type', 'rain_interval', 'scale_factor'])`
   and `get(session_id='storm', kind='subcatchment', fields=['gage'])`. Every gage
   that a subcatchment uses gets the storm. Note `unit_system` from step 1: rain is
   in inches for `US` and millimeters for `SI`.

3. **Compute the hyetograph** in code, as intensities (depth per hour) over a fixed
   step.
   - *Type II, 24 h*: interpolate the cumulative fractions below at a 6-minute
     step, multiply by the depth, take differences and divide by 0.1 h. The peak
     is 1.37 times the depth, per hour.
   - *Alternating blocks*: read the cumulative depth at each multiple of the step
     from the depth-duration table, take differences, sort them from largest to
     smallest, put the largest in the middle and the rest alternately after and
     before it.
   → verify: the increments sum to the design depth.

4. **Put it in the model.**
   - `call(session_id='storm', target='tables', method='add_timeseries', args={'ts_id': 'DESIGN'})`
   - `call(session_id='storm', target='table:DESIGN', method='replace_points', args={'points': [[t, i], ...]})`.
     `t` is the start of the step in days since 1899-12-30 (1998-01-01 00:00 is
     35796.0), `i` its intensity. End with a zero at the end of the storm.
   - `set(session_id='storm', kind='gage', changes=[{'id': 'RG1', 'field': 'rain_type', 'value': 'INTENSITY'}, {'id': 'RG1', 'field': 'rain_interval', 'value': 360}, {'id': 'RG1', 'field': 'scale_factor', 'value': 1.0}])`,
     with the interval in seconds and equal to the step.
   - `call(session_id='storm', target='gage:RG1', method='set_timeseries', args={'ts_id': 'DESIGN'})`
   → verify: every change is `ok`.

5. **Fit the simulation window** to the storm and the time the system needs to
   drain, half a day or more after the rain:
   `set(session_id='storm', kind='options', changes=[{'field': 'start_datetime', 'value': '1998-01-01T00:00:00'}, {'field': 'report_start_datetime', 'value': '1998-01-01T00:00:00'}, {'field': 'end_datetime', 'value': '1998-01-02T12:00:00'}])`.

6. **Check the rain before running.**
   `get(session_id='storm', kind='gage', fields=['rainfall_series'])` is the
   rainfall the engine will apply, as intensities. → verify: value times step sums
   to the design depth, the peak is the one you computed, and the first and last
   times lie inside the window. If not, fix it now; do not run.

7. **Run.** `run(session_id='storm', until='end')`. → verify: `finished` is true and
   the continuity errors are small. Above 5 % the verdict is not reliable; say so
   before you give it.

8. **Judge.** `report(session_id='storm', name='flooding', top=<number of nodes>)`
   lists the nodes that flooded, with volume and duration;
   `report(session_id='storm', name='capacity', top=<number of links>)` gives
   `max_filling` and `surcharge_time` per conduit. The model passes only when no
   asset fails the agreed test.

9. **Save only when asked,** to a new file:
   `save(session_id='storm', path='model_10yr_24h.inp')`.

## NRCS Type II, 24 h: cumulative fraction of the depth

| h | fraction | h | fraction | h | fraction |
|---|---|---|---|---|---|
| 0 | 0.000 | 10.5 | 0.204 | 12.2 | 0.699 |
| 2 | 0.022 | 11.0 | 0.235 | 12.5 | 0.735 |
| 4 | 0.048 | 11.5 | 0.283 | 13.0 | 0.772 |
| 6 | 0.080 | 11.6 | 0.307 | 13.5 | 0.799 |
| 7 | 0.099 | 11.7 | 0.354 | 14.0 | 0.820 |
| 8 | 0.120 | 11.8 | 0.431 | 16.0 | 0.880 |
| 8.5 | 0.132 | 11.9 | 0.568 | 18.0 | 0.921 |
| 9 | 0.147 | 12.0 | 0.663 | 20.0 | 0.952 |
| 9.5 | 0.163 | 12.1 | 0.682 | 22.0 | 0.977 |
| 10 | 0.181 | | | 24.0 | 1.000 |

Source: WSDOT Highway Runoff Manual M 31-16.04 (2014), Appendix 4C, Table 4C-4,
thinned where the curve is nearly straight.

## Reporting requirements

- The storm so that it can be repeated: return period, duration, depth and where
  the depth came from, distribution, step, peak intensity.
- The verdict, with flooding and surcharge apart, and the failing assets with
  value and limit.
- The continuity errors, and a warning when they are large.
- Which gages were changed, that the original model was not, and that the model's
  other inflows (dry weather, external, groundwater) stayed as they were.

## Guardrails

- Changing the distribution or the step changes the peak and can change the
  verdict. Name both beside it.
- `max_filling` of 1 is a full pipe, not water in the street. Keep "surcharged" and
  "flooded" apart.
- A pass holds for this storm and this model only. It is not an approval; the
  engineer of record decides.
