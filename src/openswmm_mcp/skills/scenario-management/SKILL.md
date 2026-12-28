---
name: scenario-management
description: "Use this skill to keep several versions of one SWMM model and the reasons for them: design alternatives, a record of what changed, undoing a change, or handing a change to someone as a patch. Triggers include 'save this as an alternative', 'commit this change', 'what changed since', 'go back to the version before', 'make a patch', 'apply this .swmmpatch', 'which version produced this run'. Needs a GeoPackage project (.gpkg); step 1 makes one from an .inp. Do NOT use to compare simulation results only (use compare on two sessions), or for a one-off trial that nobody needs to keep (use session clone)."
---

# Keep scenarios, revisions and patches of a model

## Overview

A model saved as a `.gpkg` project keeps its own history. A *revision* is a
committed model with a message and an author. A *scenario* is a named line of
revisions, such as a design alternative. A *milestone* is a name for one
revision that does not move. A *patch* (`.swmmpatch`) is a readable file of the
differences between two models that can be applied to another copy.

The project also holds one *working copy*: the model as last saved. A session
edits its own model in memory. Every `scenario` action that changes something
first saves the session's edits to the working copy.

## Workflow

1. **Open the project.** `open_model(path='model.gpkg', session_id='p')`. For an
   `.inp`, open it, then `save(session_id='default', path='model.gpkg')` and
   open the project in a new session. → verify: `files.project` names the file.

2. **Read where you are.** `scenario(session_id='p', action='status')` gives the
   current scenario, its base revision and how many objects differ from it;
   `changed_objects` names them, with the tables that changed and when, edits
   made in QGIS or a script included. `unsaved_edits` means the session holds
   edits the project does not.
   → verify: if `dirty` is true and you did not make those edits, ask before
   going on: someone else may be working in this file.

3. **Commit the starting point** if `base_revision_id` is empty:
   `scenario(action='commit', message='Existing system')`. → verify: `changed`
   is true and `status.dirty` is false.

4. **Start the alternative.** `scenario(action='create', name='upsized-trunk')`,
   then `scenario(action='switch', ref='upsized-trunk')`. → verify:
   `status.scenario` is the new name.

5. **Edit and commit.** Use `set` and `edit` (check that each change is `ok`), then
   `scenario(action='commit', message='Deepen C10 to 4 ft')`. One reason per
   commit, and say why in the message. → verify: `changed` is true, and
   `scenario(action='compare', ref='Baseline', to_ref='upsized-trunk')` lists
   only the fields you meant to change.

6. **Compare results.** Open each version in its own session and run it.
   `export(session_id='p', path='base.inp', format='inp_revision', ref='Baseline')`
   writes any revision as an `.inp` to open beside the project session. Then
   `compare(a='base', b='p', kind='node', variable='depth')`.

7. **Hand it over.** `scenario(action='patch_create', path='upsize.swmmpatch',
   ref='Baseline', to_ref='upsized-trunk')` writes the change as a patch;
   `scenario(action='patch_create_series', path='upsize-series', ref=<revision>)`
   writes one patch per revision after it into a folder, each keeping its message;
   `export(path='history.json', format='prov')` writes the history as PROV-JSON.

## Applying a patch

1. `scenario(action='check_patch', path=...)` reports every change as clean,
   already there or in conflict, and applies nothing.
2. With no conflicts, `scenario(action='apply_patch', path=..., message=...)`
   applies and commits it. Without `message` it is applied but not committed.
3. With conflicts, show the user each one (`expected`, `target` and `patch` are
   the patch's old value, the model's value and the patch's new value) and ask.
   Pass the answers as `resolutions={'<change number>': 'keep' or 'take'}` with
   `mode='interactive'`. → verify: `applied` is true and `refused` is null.
4. A folder of patches is a series: `check_patch_series` and `apply_patch_series`
   take `path=<folder>` and work as above, one revision per patch, all or nothing.
   Their `changes` are numbered as one list across the patches; answer by those
   numbers. → verify: `refused` is null and `written` counts the new revisions.
5. When the project names the patch's nodes and links otherwise (another export
   of the same network), add `match_tolerance=<distance in the project's units>`
   to find them where they lie, and `write_map='ids.csv'` to keep the matches for
   the user to review. Show any "ambiguous match" conflict to the user; never
   raise the tolerance to make one go away. → verify: each change's `matched_by`.

## Keeping an alternative on Baseline

`scenario(action='set_follow', name='upsized-trunk', ref='Baseline')` makes the
alternative follow Baseline: each Baseline commit (or revert, applied patch or
update) rebases it in the same call. Read the result's `follow`: tell the user
which followers moved, and show any `conflict` or `commit_first` follower, which
stayed where it was; `update_from` with `dry_run` lists its conflicts to answer.
`update_undo(ref=<follow's batch>)` takes the follow back. → verify: `refs` shows
`follows` for the alternative.

## Freeing space

`scenario(action='prune_check')` lists the stored models nothing needs, by
revision, and the runs off a head or milestone. Show the user the list and ask
before `prune`; pass `runs_older_than_days` only when they want runs deleted.
A pruned revision stays in the log but cannot be switched to. → verify: a second
`prune_check` reports no `snapshots`.

## Rules

- Never use `mode='force'` or `on_dirty='discard'` unless the user asked for it in
  those terms: both throw away values that exist nowhere else.
- To keep uncommitted edits without committing them where you are, create a
  scenario, switch to it (the edits come along) and commit there.
- `revert` adds a revision that takes another one's changes back out. It does not
  delete history; nothing here does.
- A `STALE_OBJECT` refusal means another program saved the project after this
  session read it. Keep the session's edits with `save(path='other.gpkg')`, then
  close and reopen the project. Do not work around it.
- Switching, reverting and applying a patch replace the session's model and its
  results. Run it again before reporting numbers.
- Commits name the server's user, not you. Do not put another name in a message.
