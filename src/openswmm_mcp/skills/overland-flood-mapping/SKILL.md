---
name: overland-flood-mapping
description: "Use this skill to describe surface flooding from a SWMM model's 2D mesh: flood extent, depths and velocities, flood hazard classes, and where the worst places are. Triggers include '2D results', 'flood extent', 'inundation map', 'overland flow', 'depth x velocity', 'flood hazard', 'H1 to H6', 'how deep and how far does it spread'. Needs a model with a 2D surface ([2D_*] sections). Do NOT use for a 1D-only model or for pipe capacity and manhole flooding (use capacity-assessment), or to build a mesh."
---

# Flood extent and hazard from the 2D surface

## Overview

The 2D solver keeps, for every cell, the largest depth and the largest velocity of
the whole run, and writes them to the model's 2D results file. This skill turns
them into an extent and a hazard map. The two maxima need not happen at the same
moment, so their product is an upper bound: classify with it first, then settle the
cells where it matters with the time series.

All 2D results are in SI (m, m/s, m²), whatever the model's flow units. So are the
cell positions: for a model drawn in feet, divide them by 0.3048 to get back to map
coordinates.

## Inputs you must confirm before starting

- Path to the model.
- The hazard classification. Default: H1 to H6 of the Australian Disaster Resilience
  Guideline 7-3 (table below). Ask whether the user's authority prescribes another.
- The smallest depth to map as flooded. Default 0.05 m. With rain falling on the
  mesh every cell is wet, so the extent depends on this number.
- The output folder, one the user can open.

## Workflow

1. **Is there a 2D surface?** `open_model`, then `report(session_id=..., name='2d')`.
   `active: false` means there is none: stop, and offer capacity-assessment.
   → verify: note `n_cells`.

2. **Run** with `run(until='end')`, unless `session(action='state')` says `ENDED`.
   → verify: `finished` is true.

3. **Continuity first.** `report(name='2d')` gives the surface's
   `continuity_error` and `run` the 1D ones, all as fractions (0.01 is 1 %). Above
   5 %, say that the map is unreliable before you show it.

4. **Read the maxima** from the results file, one value per cell, in cell order:
   `call(session_id=..., target='surface_output', method='read', args={'path': '/Mesh2_face_max_depth'})`,
   and the same for `/Mesh2_face_max_velocity`, `/Mesh2_face_area`, `/Mesh2_face_x`,
   `/Mesh2_face_y` and `/Mesh2_face_time_max_depth` (hours from the start). A long
   array comes in pages: pass `next_offset` as `offset`, or a larger `limit`. If you
   can run code beside the model, read a large mesh from the `.h5` file itself.
   → verify: every array has `n_cells` values.

   *No 2D results file?* The model lacks `OUTPUT_FILE` in `[2D_OPTIONS]`. Add it to
   a copy and run that, or stop the run one step before its end,
   `run(until=<that time>)`, and read the same values from the running solver:
   `inspect(target='surface2d', method='get_stat_max_depths')`,
   `get_stat_max_velocities`, and per cell `get_triangle_area` and
   `get_triangle_centroid`. They are gone once the run has ended.

5. **Classify the upper bound.** For each cell at or above the mapping depth take
   D = maximum depth, V = maximum velocity and D × V, and give it the lowest class
   whose three limits it meets.

6. **Settle the cells that matter:** the worst ones, and those where a lower D × V
   would change the class. `timeseries(source=..., kind='cell', ids=['12', '40'], variable='depth', max_points=100000)`,
   and again for `vx` and `vy`. The largest value of depth × √(vx² + vy²) over the
   report times is a lower bound. When both bounds give one class, it is settled.
   When they differ, report the range: a shorter report step narrows it.

7. **Extent.** Add up the cell areas per class, in m² and as a share of the mesh.

8. **What feeds it.** `report(name='flooding', top=...)` lists the nodes that spilled.
   Name the ones near the worst cells.

## Hazard classes

| Class | D × V (m²/s) | D (m) | V (m/s) | Meaning |
|---|---|---|---|---|
| H1 | ≤ 0.3 | ≤ 0.3 | ≤ 2.0 | Generally safe for vehicles, people and buildings |
| H2 | ≤ 0.6 | ≤ 0.5 | ≤ 2.0 | Unsafe for small vehicles |
| H3 | ≤ 0.6 | ≤ 1.2 | ≤ 2.0 | Unsafe for vehicles, children and the elderly |
| H4 | ≤ 1.0 | ≤ 2.0 | ≤ 2.0 | Unsafe for vehicles and people |
| H5 | ≤ 4.0 | ≤ 4.0 | ≤ 4.0 | Unsafe for vehicles and people; buildings vulnerable to structural damage |
| H6 | > 4.0 | | | Unsafe for vehicles and people; all building types vulnerable to failure |

A cell beyond any H5 limit is H6. Source: Australian Institute for Disaster
Resilience, Guideline 7-3 Flood Hazard (2017), Tables 1 and 2.

## Reporting requirements

- The classification and the mapping depth used, beside every map and total.
- Flooded area per class, in m² and as a share of the mesh.
- The worst cells: number, position, maximum depth and its time, maximum velocity,
  D × V as a range (step 6), class.
- The spilling nodes near them, and the continuity errors.
- The cell table as CSV in the output folder, so that the map can be redrawn.

## Guardrails

- Say "largest during the run", never "at the peak": the maxima of depth and
  velocity can be hours apart.
- Do not rebuild maxima from the time series. Report steps miss the peaks between
  them; the stored maxima do not.
- A value of `null` in a velocity array means that no velocity was available there.
  Report such cells apart; do not count them as zero.
- The mesh decides what can be seen: a curb or a wall narrower than a cell is not in
  the result unless it was modeled.
- Hazard classes describe the water only. Evacuation, warning time and access are
  not in them.
