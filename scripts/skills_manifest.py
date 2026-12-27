"""Write the HydroCouple component manifest for the skills bundled with this package.

    python scripts/skills_manifest.py [--output FOLDER]

The HydroCouple Registry (https://github.com/HydroCouple/hydrocouple.registry) lists a
component from the manifest attached to its repository's release. The bundled skills are one
component, a skill pack: one ``agent-skill`` part for each ``SKILL.md`` folder, with no
artifacts, because the skills ship inside the wheel. The file is written to
``<FOLDER>/org.hydrocouple.openswmm.mcp.skills.hydrocouple-component.json``
(``build/component-manifests`` unless ``--output`` names another folder; not ``dist``, whose
every file is uploaded to PyPI). Schema: ``hydrocouple.component/1``.

What the manifest says comes from ``src/openswmm_mcp/skills/component.json`` (the id, the
texts, and the server tools and toolsets each skill names), the version every file declares
and the licence in ``pyproject.toml``. Nothing is read out of a skill's prose here;
``tests/unit/test_skills_manifest.py`` checks the declared tools against the server and
against each ``SKILL.md``. On a tag, run this after ``release_version.py`` has written the
tag's version in. Standard library only, like that script.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from release_version import declared

ROOT = Path(__file__).resolve().parents[1]
SUFFIX = ".hydrocouple-component.json"


def manifest(root: Path = ROOT) -> dict:
    """The manifest of the bundled skills, as the registry's schema orders it."""
    skills = root / "src" / "openswmm_mcp" / "skills"
    component = json.loads((skills / "component.json").read_text(encoding="utf-8"))
    folders = sorted(path.parent.name for path in skills.glob("*/SKILL.md"))
    if folders != sorted(component["skills"]):
        raise ValueError(
            f"component.json lists {sorted(component['skills'])}, the skill folders are {folders}"
        )
    pyproject = (root / "pyproject.toml").read_text(encoding="utf-8")
    version = declared(root)
    return {
        "schema": "hydrocouple.component/1",
        "id": component["id"],
        "caption": component["caption"],
        "description": component["description"],
        "version": version,
        "vendor": component["vendor"],
        "license": re.search(r'^license = "(.*)"$', pyproject, re.MULTILINE)[1],
        "parts": [
            {
                "kind": "agent-skill",
                "skill": name,
                "requires": {
                    "openswmmMcp": f"=={version}",
                    "toolsets": sorted(component["skills"][name]["toolsets"]),
                    "tools": sorted(component["skills"][name]["tools"]),
                },
            }
            for name in folders
        ],
    }


def write(folder: Path, root: Path = ROOT) -> Path:
    """Write the manifest into *folder* under the name the registry reads, and return it."""
    content = manifest(root)
    path = folder / (content["id"] + SUFFIX)
    folder.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(content, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--output", type=Path, default=ROOT / "build" / "component-manifests")
    print(f"Wrote {write(parser.parse_args().output)}")
