# Resources

Resources give read-only access to the engine catalog, open sessions and the
skills, using the `swmm://` URI scheme. Reading a resource costs no
tool definition.

| URI | Contents |
|---|---|
| `swmm://catalog` | Every target the engine exposes (element kinds, sub-views, services, standalone targets) with its class and a one-line description |
| `swmm://catalog/{target}` | Full catalog entries for one target, e.g. `swmm://catalog/node` or `swmm://catalog/forcing`: each field's type, units, access and lifecycle phases, each method's parameters |
| `swmm://sessions` | Open sessions with their state and input file |
| `swmm://session/{session_id}/summary` | Object counts, key options, simulation window and file paths for one session |
| `swmm://skills` | Index of the skills: `name`, `description`, `source`, `tier`, `id`, `version`, `vendor`, and `unavailable` when a skill names tools or toolsets this server does not have |
| `swmm://skills/{skill_name}` | A bundled skill's full `SKILL.md` body |
| `swmm://skills/{component_id}/{skill_name}` | The `SKILL.md` body of a skill installed from the HydroCouple Registry, under a notice that says whose it is |
| `swmm://ontology/context` | The water ontology's agent context: classes, relations and enumerations in brief, for grounding names. Vendored from water-ontology; `src/openswmm_mcp/ontology/SOURCE.yaml` names the commit |

The `describe` tool returns the same catalog information, filtered and with
units resolved to a session's unit system.

## Inspecting a session

```mermaid
flowchart TD
    accTitle: Choosing a session resource or a catalog lookup
    task["Choose a resource"] --> scope{"What do you need?"}
    scope -->|Field definitions| catalog["Read swmm://catalog/node"]
    scope -->|Model inventory| sessions["Read swmm://sessions"]
    sessions --> summary["Read the selected session summary"]
    scope -->|Session units| describe["Call describe for the session"]
```

For field types and lifecycle phases, read the catalog directly. For an open model, use its session identifier in the summary URI. Use the session-aware tool for quantities in model units.

## Bundled and installed skills

`swmm://skills` lists two kinds of skill. A skill with `source` `package` is
bundled with the server; its tier is `built-in`. A skill with `source`
`installed` was installed on this computer from the HydroCouple Registry, by
SWMMVis, into the per-user component folder (see
[Configuration](../getting-started/configuration.md)). It is third-party unless its
tier is `official` or `bundled`. The entry shows its component `id`, `version`,
`vendor`, `repository` and `tier`, and its name is `<id>/<skill-name>`, so it can never take the name of a bundled
skill. The server only reads that folder. It does not download, update or
remove a skill.
