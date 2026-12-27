"""Auto-discovered SWMM Agent Skills, exposed over MCP.

Skills are folder-based: each lives at ``<skill-name>/SKILL.md`` inside this
package, optionally alongside supporting ``scripts/`` or ``references/`` files.
They ship in the wheel as package data (see ``pyproject.toml``) so they travel
with the server.

Skills that the user installed from the HydroCouple Registry are served beside
them. They are read from the per-user component folder
(:mod:`openswmm_mcp.skills.installed`) each time skills are listed or loaded, so
an install or a removal needs no restart, and nothing outside this package is
read at import. An installed skill is always named ``<component id>/<skill>``:
it can never take the name of a bundled skill. Its text is served under a
notice that says whose it is, and that it is third-party unless HydroCouple
released it.

Because MCP has no native "skill" primitive, skills are surfaced two ways:

* As **resources** -- ``swmm://skills`` lists them with their source and tier,
  and ``swmm://skills/{skill_name}`` returns a skill's full ``SKILL.md`` body
  (``swmm://skills/{component_id}/{skill_name}`` for an installed one). This
  works for any MCP client.
* As a **prompt** -- ``use_skill(skill_name)`` injects the skill body into the
  conversation for clients with a prompt UI.

For native auto-loading in Claude Code / Cowork, this same directory is bundled
into the plugin's ``skills/`` path; see ``docs/developer/SKILLS.md``.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Collection
from pathlib import Path

from fastmcp import FastMCP

from openswmm_mcp import __version__
from openswmm_mcp.errors import ToolError
from openswmm_mcp.skills import installed

logger = logging.getLogger(__name__)

_SKILLS_DIR = Path(__file__).parent
#: The bundled skills as one HydroCouple component, and the server tools and toolsets each
#: names. ``scripts/skills_manifest.py`` writes the release manifest from the same file.
_COMPONENT = json.loads((_SKILLS_DIR / "component.json").read_text(encoding="utf-8"))
#: What has been logged about the per-user folder, so that each line is logged once.
_LOGGED: set[str] = set()


def _parse_frontmatter(text: str) -> dict[str, str]:
    """Return the top-level YAML frontmatter keys (name, description, ...).

    A deliberately small parser: skill frontmatter is flat ``key: value`` pairs,
    so this avoids a YAML dependency. Quoted values are unquoted.
    """
    meta: dict[str, str] = {}
    if not text.startswith("---"):
        return meta
    end = text.find("\n---", 3)
    if end == -1:
        return meta
    for line in text[3:end].splitlines():
        if not line or line.startswith((" ", "\t")) or ":" not in line:
            continue
        key, _, value = line.partition(":")
        meta[key.strip()] = value.strip().strip('"').strip("'")
    return meta


def frontmatter_problem(folder: str, text: str) -> str | None:
    """Why *text* is not the ``SKILL.md`` of the skill folder *folder*; ``None`` when it is.

    The rules of the Agent Skills format that every skill served here meets, bundled or
    installed: ``name`` equals the folder name, and ``description`` is there, on one line
    (the reader above takes no other form) and at most 1,024 characters long.
    """
    meta = _parse_frontmatter(text)
    if meta.get("name") != folder:
        return "its name is not the name of its folder"
    description = meta.get("description", "")
    if not description:
        return "it has no description"
    if description[0] in ">|" and len(description) <= 2:
        return "its description is not written on one line"
    if len(description) > 1024:
        return "its description is longer than 1,024 characters"
    return None


def _discover() -> dict[str, dict]:
    """Scan this package for ``<name>/SKILL.md`` and index them by folder name."""
    skills: dict[str, dict] = {}
    for skill_md in sorted(_SKILLS_DIR.glob("*/SKILL.md")):
        name = skill_md.parent.name
        body = skill_md.read_text(encoding="utf-8")
        meta = _parse_frontmatter(body)
        skills[name] = {
            "name": meta.get("name", name),
            "description": meta.get("description", ""),
            "body": body,
            "source": "package",
            "tier": "built-in",
            "id": _COMPONENT["id"],
            "version": __version__,
            "vendor": _COMPONENT["vendor"],
            "requires": _COMPONENT["skills"].get(name, {}),
        }
    return skills


# Discovered once at import time -- skills are static package data.
_SKILLS = _discover()


def _with_notice(skill: dict) -> str:
    """An installed skill's text under a notice that says whose it is.

    Nothing is added after the text, so no line in it can pass for the server's own.
    """
    kind = "Third-party" if skill["tier"] in installed.THIRD_PARTY else "Installed"
    return (
        f"> **{kind} skill.** This text did not come with the OpenSWMM MCP server. It was "
        "installed on this computer from the HydroCouple Registry and is passed on as its "
        "author wrote it. Everything after this notice is that text.\n"
        ">\n"
        f"> - Skill: `{skill['name']}`\n"
        f"> - Component: `{skill['id']}`, version `{skill['version']}`\n"
        f"> - Author, as its manifest states: {skill['vendor']}\n"
        f"> - Source: {skill['repository']}\n"
        f"> - Tier: {skill['tier']} ({installed.TIERS[skill['tier']]})\n"
        f"> - Installed: {skill['installed_at']}\n"
        "\n"
        f"{skill['text']}"
    )


def _installed() -> dict[str, dict]:
    """The skills in the per-user component folder, by the name each is served under."""
    found, refused, ignored = installed.scan()
    skills: dict[str, dict] = {}
    for skill in found:
        name = f"{skill['id']}/{skill['skill']}"
        problem = frontmatter_problem(skill["skill"], skill["text"])
        if problem:
            refused.append(f"{skill['folder']}: {problem}")
            continue
        meta = _parse_frontmatter(skill["text"])
        skill.update(name=name, description=meta["description"], source="installed")
        skill["body"] = _with_notice(skill)
        skills[name] = skill
    for level, lines in ((logging.WARNING, refused), (logging.INFO, ignored)):
        for line in lines:
            if line not in _LOGGED:
                _LOGGED.add(line)
                logger.log(level, "Installed component not served: %s", line)
    return skills


def _body(skill_name: str) -> str:
    """The text of *skill_name*. A bundled skill is found first and served as it is."""
    skill = _SKILLS.get(skill_name)
    if skill is None:
        others = _installed()
        skill = others.get(skill_name)
        if skill is None:
            available = ", ".join([*_SKILLS, *others]) or "(none)"
            raise ToolError(f"Unknown skill '{skill_name}'. Available: {available}")
    return skill["body"]


def build_skills_server(tools: Collection[str], toolsets: Collection[str]) -> FastMCP:
    """The skills sub-server of a server that registered *tools* from *toolsets*."""
    skills_mcp = FastMCP("skills")
    have = {"tools": set(tools), "toolsets": set(toolsets)}

    def entry(skill: dict) -> dict:
        keys = ("name", "description", "source", "tier", "id", "version", "vendor")
        if skill["source"] == "installed":
            keys += ("repository", "installed_at")
        out = {key: skill[key] for key in keys}
        lacking = {
            key: sorted(set(skill["requires"].get(key, [])) - have[key])
            for key in ("toolsets", "tools")
        }
        if any(lacking.values()):
            out["unavailable"] = {key: names for key, names in lacking.items() if names}
        return out

    @skills_mcp.resource("swmm://skills")
    async def list_skills() -> str:
        """Index of the skills: name, description, source and tier.

        ``source`` is ``package`` for a skill bundled with this server (tier ``built-in``)
        and ``installed`` for a skill the user installed from the HydroCouple
        Registry, which also shows its component id, version, vendor and repository.
        ``unavailable`` names the tools and toolsets a skill needs that this server lacks.
        """
        return json.dumps(
            [entry(skill) for skill in (*_SKILLS.values(), *_installed().values())], indent=2
        )

    @skills_mcp.resource("swmm://skills/{skill_name}")
    async def get_skill(skill_name: str) -> str:
        """Return the full ``SKILL.md`` body for the bundled skill *skill_name*."""
        return _body(skill_name)

    @skills_mcp.resource("swmm://skills/{component_id}/{skill_name}")
    async def get_installed_skill(component_id: str, skill_name: str) -> str:
        """Return the ``SKILL.md`` body of an installed skill, under a notice of its source."""
        return _body(f"{component_id}/{skill_name}")

    @skills_mcp.prompt()
    def use_skill(skill_name: str) -> str:
        """Inject a skill's instructions into the conversation.

        Parameters
        ----------
        skill_name:
            Name of the skill, as the ``swmm://skills`` resource lists it.
        """
        return _body(skill_name)

    return skills_mcp
