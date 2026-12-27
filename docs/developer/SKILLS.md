# Bundling skills with the MCP server

This document describes how predefined *skills* (Anthropic Agent Skills, the
`SKILL.md` format) are authored, where they live, and how they are distributed
so that they are discoverable.

## What a skill is (and what MCP is not)

A skill is a folder containing a `SKILL.md` file: YAML frontmatter (`name`,
`description`) plus a markdown body of instructions, optionally with supporting
`scripts/` and `references/`. Skills are consumed by the *agent runtime*
(Claude Code / Cowork), which reads `SKILL.md` from disk and decides when to
load it based on the `description`.

Important: **MCP has no native "skill" primitive.** The protocol exposes tools,
resources, and prompts only. An MCP server therefore cannot make a client
auto-load a skill over the wire. We support two distribution paths, and they
are complementary:

1. **Plugin bundling** — the native path for Claude Code / Cowork auto-discovery.
2. **MCP resource/prompt exposure** — lets *any* MCP client pull the skill text,
   even outside Claude Code.

## Where skills live (canonical location)

```
src/openswmm_mcp/skills/
  __init__.py                 # auto-discovery loader (build_skills_server)
  installed.py                # reads skills installed in the per-user component folder
  component.json              # the bundled skills as one registry component; the tools each names
  <skill-name>/
    SKILL.md                  # required: frontmatter + instructions
    scripts/                  # optional: helper scripts the skill references
    references/               # optional: long-form reference material
```

Skills live **inside the package** so they ship in the wheel as package data.
This is verified: a built wheel contains
`openswmm_mcp/skills/<skill-name>/SKILL.md`. No extra `pyproject.toml`
configuration is required — hatchling includes non-`.py` files under the
package automatically.

## Authoring a new skill

1. Create `src/openswmm_mcp/skills/<skill-name>/SKILL.md`.
2. Frontmatter must include `name` and a high-signal `description`. The
   description is the trigger: state when to use the skill *and* when not to,
   with concrete keywords. See `calibrate-model/SKILL.md` for the house style.
3. Write the body as an ordered, tool-driven workflow that references the
   actual MCP tool names (e.g. `open_model`,
   `compare`). Follow the project file-IO policy:
   intermediate outputs go to user-reviewable locations, not temp dirs.
4. Add the skill's row to `src/openswmm_mcp/skills/component.json`: the server
   tools it names and the optional toolsets they belong to (`gym`, `platform`,
   `ledger`). `tests/unit/test_skills_manifest.py` fails until the row matches the
   text. A tool counts as named where it stands in code font, called
   (`` `report(...)` ``) or alone (`` `report` ``); the same word in running
   prose does not.
5. Nothing else to wire up — the loader discovers it at import time.

## How skills are exposed over MCP

`src/openswmm_mcp/skills/__init__.py` builds a skills sub-server
(`build_skills_server`), mounted (no namespace) in `server.py`, which tells it
the tools and toolsets it registered. The package's `*/SKILL.md` are scanned
once at import. The sub-server exposes:

- Resource `swmm://skills` — JSON index. Every entry has `name`, `description`,
  `source`, `tier`, `id`, `version` and `vendor`. A bundled skill has `source`
  `package` and `tier` `built-in`. `unavailable` is added when a skill names
  tools or toolsets the running server does not have; the skill is still listed.
- Resource `swmm://skills/{skill_name}` — the full `SKILL.md` body.
- Prompt `use_skill(skill_name)` — injects a skill body into the conversation.

This makes skills discoverable from any MCP client (read the index resource,
then fetch a specific skill).

## Skills installed from the HydroCouple Registry

SWMMVis installs components from the
[HydroCouple Registry](https://github.com/HydroCouple/hydrocouple.registry)
into one per-user folder. The server reads that folder and serves the skills
it finds beside the bundled ones. It never downloads, updates, removes or runs
anything there.

The folder is `HYDROCOUPLE_COMPONENTS_HOME` when that variable is set, else:

| Platform | Folder |
|---|---|
| macOS | `~/Library/Application Support/hydrocouple/components` |
| Linux | `${XDG_DATA_HOME:-~/.local/share}/hydrocouple/components` |
| Windows | `%LOCALAPPDATA%\hydrocouple\components` |

```
<home>/<id>/<version>/receipt.json                 # written by the installer: id, version, tier, repository, installedAt,
                                                   # and files: the path, size and SHA-256 of every other file here
<home>/<id>/<version>/hydrocouple-component.json   # the component's manifest (hydrocouple.component/1)
<home>/<id>/<version>/<skill-name>/SKILL.md        # one folder per agent-skill part
```

A skill is served only when all of this holds; anything else is left out and
the reason is logged once:

- `receipt.json` and the manifest are there and readable, and the id and
  version in both equal the two folder names.
- The receipt states one of the registry's tiers, an `https` repository address
  and an `installedAt` time.
- The receipt has a `files` list and every entry in it is well formed: a
  relative `path` with `/` separators (no `..`, backslash or colon), a `sha256`
  of 64 lower-case hexadecimal digits and a `size` that is a whole number of
  bytes, zero or more. No path is listed twice.
- The manifest and each `SKILL.md` served are in that list, and the bytes read
  have the size and SHA-256 recorded for them. Each file is read once, and the
  bytes checked are the bytes served. A file that differs is refused as changed
  after installation; a file that is not in the list is refused as not in the
  receipt.
- The manifest has an `agent-skill` part that names the skill folder.
- `SKILL.md` meets the rules the bundled skills meet: `name` equals the folder
  name, and `description` is there, on one line, at most 1,024 characters.
- Every file read is a regular file inside its version folder once links are
  followed, and under a size limit (1 MiB for a receipt or a manifest,
  256 KiB for `SKILL.md`). Folder and skill names are checked against
  the registry's patterns, so `..` and absolute paths never reach the file system.

Other rules:

- **Names.** An installed skill is always named `<id>/<skill-name>` and read at
  `swmm://skills/<id>/<skill-name>`. A plain name is always a bundled skill, so
  an installed skill can never replace one, in this release or a later one.
- **Versions.** When a component has several version folders, the one whose
  receipt has the latest `installedAt` is served and the others are logged as
  ignored.
- **Label.** The text of an installed skill is served under a notice that says
  it was installed from the HydroCouple Registry, with its component id,
  version, author, source repository, tier and install time. The notice calls
  a `verified` or `community` skill third-party.
  Nothing is added after the text. Bundled skills are served unchanged.
- **Listing.** An installed entry has `source` `installed` and adds
  `repository` and `installed_at`; its `tier` and `repository` come from the
  receipt and its `vendor` from the manifest.
- **Timing.** The folder is read each time skills are listed or loaded, not at
  import. A skill installed, updated or removed while the server runs shows on
  the next request.

What the check against the receipt gives, and what it does not:

- It catches a manifest or a `SKILL.md` that was changed after installation by
  anything that did not also rewrite the receipt: an edit by hand, a damaged
  file, a tool that writes into the folder and does not know of the receipt.
  To change an installed skill, install a new version of it.
- The receipt itself is not signed and the folder is the user's own. So this is
  not a defence against a program that can write in the user's folder: it can
  change a file and the receipt together. For the same reason the tier shown is
  what the receipt says.
- The checks that tie an installed file to the registry (signed index, checksum
  of the download, consent) are SWMMVis's, at install.
- A skill folder's other files (`references/`, `scripts/`) are never read or
  served by this server, so it does not check them.

## The bundled skills in the registry

The registry lists the bundled skills as one component,
`org.hydrocouple.openswmm.mcp.skills`, from a manifest attached to a release:

```bash
python scripts/skills_manifest.py            # build/component-manifests/<id>.hydrocouple-component.json
python scripts/skills_manifest.py --output <folder>
```

The manifest has one `agent-skill` part per skill folder, with the tools and
toolsets from `component.json`, the package version and the licence from
`pyproject.toml`. It has no artifacts, because the skills ship in the wheel, and
no tier, because the registry sets that. On a tag, run it after
`scripts/release_version.py`. To check it with the registry's own validator,
run `tests/unit/test_skills_manifest.py` with `HYDROCOUPLE_REGISTRY` naming a
checkout of the registry.

## Native auto-discovery via a Claude Code / Cowork plugin

For Claude Code / Cowork to auto-load these skills (so the agent picks them up
by `description` without being told), package the server as a plugin and point
the plugin's `skills/` at this directory. A plugin bundles the MCP server and
the skills together:

```
openswmm-plugin/
  .claude-plugin/plugin.json   # manifest; declares the MCP server
  skills/ -> ../src/openswmm_mcp/skills   # same skills, one source of truth
```

Keep `src/openswmm_mcp/skills/` as the single source of truth and reference it
from the plugin (symlink or build step) rather than duplicating `SKILL.md`
files. Confirm the current plugin manifest schema and skills-path convention
against the Claude Code plugin documentation before publishing, as the format
evolves.

## Summary

- Author skills as folders under `src/openswmm_mcp/skills/`.
- They ship in the wheel automatically and are exposed over MCP as resources +
  a prompt.
- Skills installed from the HydroCouple Registry are read from the per-user
  component folder and served beside them, named `<id>/<skill-name>`, under a
  notice that says whose they are.
- For native agent auto-discovery, distribute the server as a plugin whose
  `skills/` points at the same directory.
