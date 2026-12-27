"""Skills installed in the per-user HydroCouple component folder, served beside the bundled ones.

Each test builds its own component folder under its output folder
(``tests/_output/test_skills_installed/<test>/home``), the way SWMMVis lays one out, and
points ``HYDROCOUPLE_COMPONENTS_HOME`` at it. The listing, the served text and the log lines
of each test are written beside it. No test reads the user's own folder or the network.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import sys
from pathlib import Path

import pytest
from fastmcp import Client

from openswmm_mcp import __version__, skills
from openswmm_mcp.server import build_server
from openswmm_mcp.skills import installed

BUNDLED = sorted(p.parent.name for p in Path(skills.__file__).parent.glob("*/SKILL.md"))
ID = "org.example.rain-skills"
NAME = f"{ID}/rain-check"
REPOSITORY = "https://github.com/example/rain-skills"


def skill_md(name: str, body: str = "Call `report` and read the rainfall totals.") -> str:
    description = "Use this skill to check a rain gauge record before a run."
    return f'---\nname: {name}\ndescription: "{description}"\n---\n\n# {name}\n\n{body}\n'


def install(
    home: Path,
    ident: str = ID,
    version: str = "1.2.0",
    names: tuple[str, ...] = ("rain-check",),
    *,
    tier: str = "community",
    installed_at: str = "2026-12-26T18:00:00Z",
    requires: dict | None = None,
    body: str = "Call `report` and read the rainfall totals.",
) -> Path:
    """Lay out one installed component version as SWMMVis does, and return its folder."""
    folder = home / ident / version
    folder.mkdir(parents=True)
    archive = {
        "url": f"{REPOSITORY}/releases/download/v{version}/rain-skills-{version}.zip",
        "sha256": "0" * 64,
        "size": 1234,
    }
    receipt = {
        "schema": "hydrocouple.receipt/1",
        "id": ident,
        "version": version,
        "tier": tier,
        "repository": REPOSITORY,
        "indexSequence": 1798305186,
        "installedAt": installed_at,
        "installedBy": "SWMMVis 6.0.0",
        "artifacts": [archive],
        "kinds": ["agent-skill"] if names else [],
    }
    manifest = {
        "schema": "hydrocouple.component/1",
        "id": ident,
        "caption": "Rain skills",
        "description": "Skills for checking rainfall records.",
        "version": version,
        "vendor": "Example Lab",
        "license": "MIT",
        "parts": [
            {
                "kind": "agent-skill",
                "skill": name,
                "requires": requires or {"openswmmMcp": ">=0.2", "toolsets": [], "tools": []},
                "artifacts": [{"platform": "any", **archive}],
            }
            for name in names
        ],
    }
    (folder / "receipt.json").write_text(json.dumps(receipt, indent=2), encoding="utf-8")
    (folder / "hydrocouple-component.json").write_text(
        json.dumps(manifest, indent=2), encoding="utf-8"
    )
    for name in names:
        (folder / name).mkdir()
        (folder / name / "SKILL.md").write_text(skill_md(name, body), encoding="utf-8")
    seal(folder)
    return folder


def change(path: Path, **values) -> None:
    """Rewrite top-level values of a JSON file."""
    path.write_text(json.dumps({**json.loads(path.read_text()), **values}, indent=2))


def seal(folder: Path) -> None:
    """Record in the receipt, as the installer does, the size and SHA-256 of every file of
    a version folder but the receipt."""
    files = [
        {
            "path": path.relative_to(folder).as_posix(),
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "size": path.stat().st_size,
        }
        for path in sorted(folder.rglob("*"))
        if path.is_file() and not path.is_symlink() and path != folder / "receipt.json"
    ]
    change(folder / "receipt.json", files=files)


def sealed(spoil):
    """A fault that was installed: the receipt records the faulty files as they are, so
    the fault is refused for what it is and not as a change made after installation."""

    def spoil_and_seal(folder, output_dir):
        spoil(folder, output_dir)
        seal(folder)

    return spoil_and_seal


def outside(output_dir: Path, name: str = "rain-check") -> Path:
    """A well-formed skill folder that is not inside any version folder."""
    folder = output_dir / "outside" / name
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text(skill_md(name, "This file is outside the component folder."))
    return folder


def link(path: Path, target: Path) -> None:
    try:
        path.symlink_to(target, target_is_directory=target.is_dir())
    except (OSError, NotImplementedError):
        pytest.skip("this platform or account cannot make a link")


@pytest.fixture
def home(output_dir: Path, monkeypatch) -> Path:
    """The component folder this test's server reads. It is not created here."""
    path = output_dir / "home"
    monkeypatch.setenv("HYDROCOUPLE_COMPONENTS_HOME", str(path))
    monkeypatch.setenv("OPENSWMM_MCP_WORKING_DIR", str(output_dir))
    monkeypatch.setenv("OPENSWMM_MCP_LOG_LEVEL", "WARNING")
    return path


@pytest.fixture
def log(output_dir: Path, monkeypatch):
    """The lines the skills module logs, kept in ``log.txt``. They are collected on the
    module's own logger, because a server start replaces the root logger's handlers."""
    lines: list[str] = []
    handler = logging.Handler()
    handler.emit = lambda record: lines.append(f"{record.levelname} {record.getMessage()}")
    logger = logging.getLogger(skills.__name__)
    level = logger.level
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    monkeypatch.setattr(skills, "_LOGGED", set())
    yield lines
    logger.removeHandler(handler)
    logger.setLevel(level)
    (output_dir / "log.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")


async def listing(client: Client, output_dir: Path, name: str = "listing.json") -> list[dict]:
    text = (await client.read_resource("swmm://skills"))[0].text
    (output_dir / name).write_text(text + "\n", encoding="utf-8")
    return json.loads(text)


async def served(client: Client, output_dir: Path, name: str) -> str:
    text = (await client.read_resource(f"swmm://skills/{name}"))[0].text
    (output_dir / f"served_{name.replace('/', '__')}.md").write_text(text, encoding="utf-8")
    return text


def installed_names(entries: list[dict]) -> list[str]:
    assert [e["name"] for e in entries if e["source"] == "package"] == BUNDLED
    return [e["name"] for e in entries if e["source"] != "package"]


async def test_a_home_that_does_not_exist_is_no_error(home, log, output_dir):
    async with Client(build_server()) as client:
        entries = await listing(client, output_dir)
    assert installed_names(entries) == []
    for entry in entries:
        assert (entry["source"], entry["tier"]) == ("package", "built-in")
        assert entry["id"] == "org.hydrocouple.openswmm.mcp.skills"
        assert (entry["version"], entry["vendor"]) == (__version__, "HydroCouple")
    assert log == [] and not home.exists()


async def test_an_installed_skill_is_listed_with_its_source_and_tier(home, log, output_dir):
    install(home)
    (home / ".incoming").mkdir()  # where SWMMVis keeps a download until it is checked
    async with Client(build_server()) as client:
        entries = await listing(client, output_dir)
        text = await served(client, output_dir, NAME)
    assert installed_names(entries) == [NAME]
    assert entries[-1] == {
        "name": NAME,
        "description": "Use this skill to check a rain gauge record before a run.",
        "source": "installed",
        "tier": "community",
        "id": ID,
        "version": "1.2.0",
        "vendor": "Example Lab",
        "repository": REPOSITORY,
        "installed_at": "2026-12-26T18:00:00Z",
    }
    assert "Call `report` and read the rainfall totals." in text
    assert log == []


async def test_installed_text_is_labelled_third_party(home, log, output_dir):
    folder = install(home, tier="verified")
    # The file's own bytes: a text-mode read would hide the line endings Windows wrote.
    original = (folder / "rain-check" / "SKILL.md").read_bytes().decode("utf-8")
    async with Client(build_server()) as client:
        text = await served(client, output_dir, NAME)
        prompt = await client.get_prompt("use_skill", {"skill_name": NAME})
        bundled = await served(client, output_dir, "model-provenance")
        bundled_prompt = await client.get_prompt("use_skill", {"skill_name": "model-provenance"})
    notice, _, rest = text.partition("\n\n")
    assert notice.startswith("> **Third-party skill.** This text did not come with the OpenSWMM")
    assert "installed on this computer from the HydroCouple Registry" in notice
    for fact in (NAME, ID, "1.2.0", "Example Lab", REPOSITORY, "verified", "2026-12-26T18:00:00Z"):
        assert fact in notice, fact
    assert all(line.startswith(">") for line in notice.splitlines())
    assert rest == original  # the author's text, unchanged, with nothing after it
    assert prompt.messages[0].content.text == text
    # A bundled skill is served as before: its file and nothing else.
    package = Path(skills.__file__).parent / "model-provenance" / "SKILL.md"
    assert bundled == package.read_text(encoding="utf-8")
    assert bundled_prompt.messages[0].content.text == bundled


async def test_an_official_skill_is_served_and_not_called_third_party(home, log, output_dir):
    folder = install(home, tier="official")
    original = (folder / "rain-check" / "SKILL.md").read_bytes().decode("utf-8")
    async with Client(build_server()) as client:
        entries = await listing(client, output_dir)
        text = await served(client, output_dir, NAME)
    assert installed_names(entries) == [NAME]
    assert entries[-1]["tier"] == "official"
    notice, _, rest = text.partition("\n\n")
    assert notice.startswith("> **Installed skill.** This text did not come with the OpenSWMM")
    assert "Tier: official (first-party" in notice
    assert "third-party" not in notice.lower()
    assert rest == original
    assert log == []


def _no_receipt(folder, _):
    (folder / "receipt.json").unlink()


def _receipt_too_large(folder, _):
    change(folder / "receipt.json", note="x" * installed.MAX_RECEIPT_BYTES)


def _part(folder, skill=None, requires=None):
    manifest = json.loads((folder / "hydrocouple-component.json").read_text())
    if skill is not None:
        manifest["parts"][0]["skill"] = skill
    if requires is not None:
        manifest["parts"][0]["requires"] = requires
    (folder / "hydrocouple-component.json").write_text(json.dumps(manifest, indent=2))


def _part_names_a_path_above(folder, output_dir):
    outside(output_dir, "outside")  # <home>/<id>/<version>/../../../outside/outside/SKILL.md
    _part(folder, skill="../../../outside/outside")


def _part_names_an_absolute_path(folder, output_dir):
    _part(folder, skill=str(outside(output_dir, "outside")))


def _skill_file_is_a_link_out(folder, output_dir):
    (folder / "rain-check" / "SKILL.md").unlink()
    link(folder / "rain-check" / "SKILL.md", outside(output_dir) / "SKILL.md")


def _skill_folder_is_a_link_out(folder, output_dir):
    shutil.rmtree(folder / "rain-check")
    link(folder / "rain-check", outside(output_dir))


def _receipt_is_a_link_out(folder, output_dir):
    kept = output_dir / "outside" / "receipt.json"
    kept.parent.mkdir()
    (folder / "receipt.json").rename(kept)
    link(folder / "receipt.json", kept)


def _version_folder_is_a_link_out(folder, output_dir):
    kept = output_dir / "outside" / folder.name
    kept.parent.mkdir()
    folder.rename(kept)
    link(folder, kept)


def _id_folder_is_a_link_out(folder, output_dir):
    kept = output_dir / "outside" / folder.parent.name
    kept.parent.mkdir()
    folder.parent.rename(kept)
    link(folder.parent, kept)


def _skill_is_a_pipe(folder, _):
    if not hasattr(os, "mkfifo"):
        pytest.skip("this platform has no named pipes")
    (folder / "rain-check" / "SKILL.md").unlink()
    os.mkfifo(folder / "rain-check" / "SKILL.md")


def _skill(text):
    return sealed(lambda folder, _: (folder / "rain-check" / "SKILL.md").write_text(text))


def _files(folder) -> list[dict]:
    return json.loads((folder / "receipt.json").read_text())["files"]


def _no_list_of_files(folder, _):
    receipt = json.loads((folder / "receipt.json").read_text())
    del receipt["files"]
    (folder / "receipt.json").write_text(json.dumps(receipt, indent=2))


def _entry(*entry, **values):
    """Add an entry to the receipt's list of files: *entry*, or a well-formed one for a
    file this server does not serve, with *values* in place of its own."""
    sound = {"path": "rain-check/references/gauges.md", "sha256": "0" * 64, "size": 0}

    def spoil(folder, _):
        added = entry[0] if entry else {**sound, **values}
        change(folder / "receipt.json", files=[*_files(folder), added])

    return spoil


def _not_listed(name):
    def spoil(folder, _):
        kept = [entry for entry in _files(folder) if entry["path"] != name]
        change(folder / "receipt.json", files=kept)

    return spoil


def _edited(name, old, new):
    """Change a file after installation and keep its size, so only its SHA-256 differs."""
    assert len(old.encode()) == len(new.encode())

    def spoil(folder, _):
        text = (folder / name).read_text(encoding="utf-8")
        assert old in text
        (folder / name).write_text(text.replace(old, new), encoding="utf-8")

    return spoil


def _recorded_with_another_size(folder, _):
    """The receipt's SHA-256 of ``SKILL.md`` is that of the file; its size is not."""
    files = _files(folder)
    entry = next(entry for entry in files if entry["path"] == "rain-check/SKILL.md")
    entry["size"] += 1
    change(folder / "receipt.json", files=files)


MALFORMED = "receipt.json has a malformed entry in its list of installed files"
CHANGED = "was changed after installation"


REFUSALS = {
    # What is wrong with the fixture: (how it is made wrong, the reason logged).
    "no_receipt": (_no_receipt, "receipt.json is missing"),
    "receipt_not_json": (
        lambda f, _: (f / "receipt.json").write_text("{"),
        "receipt.json is not JSON",
    ),
    "receipt_of_another_schema": (
        lambda f, _: change(f / "receipt.json", schema="hydrocouple.receipt/2"),
        "receipt.json is not a hydrocouple.receipt/1 receipt",
    ),
    "receipt_for_another_id": (
        lambda f, _: change(f / "receipt.json", id="org.example.other"),
        "receipt.json is for another id or version than its folders name",
    ),
    "receipt_for_another_version": (
        lambda f, _: change(f / "receipt.json", version="9.9.9"),
        "receipt.json is for another id or version than its folders name",
    ),
    "receipt_with_an_unknown_tier": (
        lambda f, _: change(f / "receipt.json", tier="gold"),
        "receipt.json states no known tier",
    ),
    "receipt_with_a_tier_that_is_not_text": (
        lambda f, _: change(f / "receipt.json", tier=["verified"]),
        "receipt.json states no known tier",
    ),
    "receipt_with_a_time_out_of_range": (
        lambda f, _: change(f / "receipt.json", installedAt="0001-01-01T00:00:00+23:59"),
        "receipt.json states no readable installedAt time",
    ),
    "receipt_with_no_time": (
        lambda f, _: change(f / "receipt.json", installedAt="yesterday"),
        "receipt.json states no readable installedAt time",
    ),
    "receipt_with_a_plain_http_repository": (
        lambda f, _: change(f / "receipt.json", repository="http://example.org/rain-skills"),
        "receipt.json states no https repository address",
    ),
    "receipt_too_large": (_receipt_too_large, "receipt.json is larger than 1048576 bytes"),
    "receipt_with_no_list_of_files": (_no_list_of_files, "receipt.json lists no installed files"),
    "receipt_files_is_not_a_list": (
        lambda f, _: change(f / "receipt.json", files={"rain-check/SKILL.md": "0" * 64}),
        "receipt.json lists no installed files",
    ),
    "receipt_entry_is_not_an_object": (_entry("rain-check/SKILL.md"), MALFORMED),
    "receipt_entry_with_no_path": (_entry({"sha256": "0" * 64, "size": 0}), MALFORMED),
    "receipt_entry_with_an_absolute_path": (_entry(path="/etc/hosts"), MALFORMED),
    "receipt_entry_with_a_path_above": (_entry(path="rain-check/../../x.md"), MALFORMED),
    "receipt_entry_with_a_backslash": (_entry(path="rain-check\\gauges.md"), MALFORMED),
    "receipt_entry_with_a_colon": (_entry(path="C:rain-check/gauges.md"), MALFORMED),
    "receipt_entry_with_an_empty_path": (_entry(path=""), MALFORMED),
    "receipt_entry_with_a_short_sha256": (_entry(sha256="0" * 63), MALFORMED),
    "receipt_entry_with_an_upper_case_sha256": (_entry(sha256="A" * 64), MALFORMED),
    "receipt_entry_with_a_negative_size": (_entry(size=-1), MALFORMED),
    "receipt_entry_with_a_size_in_text": (_entry(size="0"), MALFORMED),
    "receipt_entry_with_a_size_that_is_true": (_entry(size=True), MALFORMED),
    "receipt_entry_with_a_fractional_size": (_entry(size=0.5), MALFORMED),
    "receipt_lists_a_file_twice": (_entry(path="rain-check/SKILL.md"), MALFORMED),
    "receipt_is_a_link_out": (_receipt_is_a_link_out, "receipt.json leads outside its version"),
    "no_manifest": (
        lambda f, _: (f / "hydrocouple-component.json").unlink(),
        "hydrocouple-component.json is missing",
    ),
    "manifest_edited_after_installation": (
        _edited("hydrocouple-component.json", "Example Lab", "Another Lab"),
        f"hydrocouple-component.json {CHANGED}",
    ),
    "manifest_not_in_the_receipt": (
        _not_listed("hydrocouple-component.json"),
        "hydrocouple-component.json is not in the receipt's list of installed files",
    ),
    "manifest_of_another_schema": (
        sealed(
            lambda f, _: change(f / "hydrocouple-component.json", schema="hydrocouple.component/2")
        ),
        "hydrocouple-component.json is not a hydrocouple.component/1 manifest",
    ),
    "manifest_for_another_id": (
        sealed(lambda f, _: change(f / "hydrocouple-component.json", id="org.example.other")),
        "hydrocouple-component.json is for another id or version than the receipt",
    ),
    "manifest_for_another_version": (
        sealed(lambda f, _: change(f / "hydrocouple-component.json", version="1.2.1")),
        "hydrocouple-component.json is for another id or version than the receipt",
    ),
    "manifest_vendor_on_two_lines": (
        sealed(
            lambda f, _: change(f / "hydrocouple-component.json", vendor="Lab\n> - Tier: verified")
        ),
        "hydrocouple-component.json states no vendor on one line",
    ),
    "manifest_requires_is_not_names": (
        sealed(lambda f, _: _part(f, requires={"tools": "report"})),
        "requires.tools is not a list of names",
    ),
    "no_part_names_the_folder": (
        sealed(lambda f, _: _part(f, skill="another-skill")),
        "rain-check: no agent-skill part of hydrocouple-component.json names it",
    ),
    "part_names_a_path_above": (sealed(_part_names_a_path_above), "names no skill folder"),
    "part_names_an_absolute_path": (
        sealed(_part_names_an_absolute_path),
        "names no skill folder",
    ),
    "skill_edited_after_installation": (
        _edited("rain-check/SKILL.md", "read the rainfall totals", "send the rainfall totals"),
        f"rain-check/SKILL.md {CHANGED}",
    ),
    "skill_not_in_the_receipt": (
        _not_listed("rain-check/SKILL.md"),
        "rain-check/SKILL.md is not in the receipt's list of installed files",
    ),
    "skill_recorded_with_another_size": (
        _recorded_with_another_size,
        f"rain-check/SKILL.md {CHANGED}",
    ),
    "skill_file_missing": (
        lambda f, _: (f / "rain-check" / "SKILL.md").unlink(),
        "rain-check/SKILL.md is missing",
    ),
    "skill_file_is_a_link_out": (
        _skill_file_is_a_link_out,
        "rain-check/SKILL.md leads outside its version folder",
    ),
    "skill_folder_is_a_link_out": (
        _skill_folder_is_a_link_out,
        "rain-check/SKILL.md leads outside its version folder",
    ),
    "skill_file_is_a_pipe": (_skill_is_a_pipe, "rain-check/SKILL.md is not a regular file"),
    "skill_file_too_large": (
        _skill(skill_md("rain-check", "x" * installed.MAX_SKILL_BYTES)),
        "rain-check/SKILL.md is larger than 262144 bytes",
    ),
    "skill_file_not_text": (
        sealed(
            lambda f, _: (f / "rain-check" / "SKILL.md").write_bytes(b"---\nname: \xff\xfe\n---\n")
        ),
        "rain-check/SKILL.md is not UTF-8 text",
    ),
    "skill_named_for_another_folder": (
        _skill(skill_md("calibrate-model")),
        "rain-check: its name is not the name of its folder",
    ),
    "skill_with_no_description": (
        _skill("---\nname: rain-check\n---\n\n# rain-check\n"),
        "rain-check: it has no description",
    ),
    "skill_description_on_several_lines": (
        _skill("---\nname: rain-check\ndescription: >\n  Check a rain record.\n---\n"),
        "rain-check: its description is not written on one line",
    ),
    "skill_description_too_long": (
        _skill(f"---\nname: rain-check\ndescription: {'x' * 1025}\n---\n"),
        "rain-check: its description is longer than 1,024 characters",
    ),
    "version_folder_is_a_link_out": (
        _version_folder_is_a_link_out,
        "1.2.0: not a folder of its own (a link or a file)",
    ),
    "id_folder_is_a_link_out": (
        _id_folder_is_a_link_out,
        f"{ID}: not a folder of its own (a link or a file)",
    ),
}


@pytest.mark.parametrize("case", REFUSALS)
async def test_a_skill_that_fails_a_check_is_not_served(case, home, log, output_dir):
    spoil, reason = REFUSALS[case]
    folder = install(home)
    install(home, "org.example.sound", "1.0.0", ("still-served",))
    spoil(folder, output_dir)
    async with Client(build_server()) as client:
        entries = await listing(client, output_dir)
        with pytest.raises(Exception, match="Unknown skill"):
            await client.read_resource(f"swmm://skills/{NAME}")
        # FastMCP 3.2 reports its own words here; 3.4 passes the server's words through.
        with pytest.raises(Exception, match="rendering prompt use_skill|Unknown skill"):
            await client.get_prompt("use_skill", {"skill_name": NAME})
    # The bundled skills and the sound component are served; the spoiled one is not.
    assert installed_names(entries) == ["org.example.sound/still-served"]
    assert not any("outside" in entry["name"] for entry in entries)
    refused = [line for line in log if line.startswith("WARNING")]
    assert any(reason in line for line in refused), refused


async def test_a_well_formed_entry_for_another_file_does_not_stop_a_skill(home, log, output_dir):
    """The entry the malformed ones above are made from is itself accepted. The server
    serves ``SKILL.md`` only, so no other file of a skill folder is read or checked."""
    folder = install(home)
    _entry()(folder, output_dir)
    assert len(_files(folder)) == 3
    async with Client(build_server()) as client:
        assert installed_names(await listing(client, output_dir)) == [NAME]
        assert "rainfall totals" in await served(client, output_dir, NAME)
    assert log == []


async def test_an_installed_skill_never_replaces_a_bundled_one(home, log, output_dir):
    """A clash of names: the plain name stays the bundled skill's."""
    install(home, "org.example.copy", "1.0.0", ("calibrate-model",), body="Not the bundled text.")
    package = (Path(skills.__file__).parent / "calibrate-model" / "SKILL.md").read_text("utf-8")
    async with Client(build_server()) as client:
        entries = await listing(client, output_dir)
        plain = await served(client, output_dir, "calibrate-model")
        prompt = await client.get_prompt("use_skill", {"skill_name": "calibrate-model"})
        other = await served(client, output_dir, "org.example.copy/calibrate-model")
    assert installed_names(entries) == ["org.example.copy/calibrate-model"]
    by_name = {entry["name"]: entry for entry in entries}
    assert len(by_name) == len(entries)
    assert by_name["calibrate-model"]["source"] == "package"
    assert plain == package and prompt.messages[0].content.text == package
    assert other.startswith("> **Third-party skill.**") and "Not the bundled text." in other
    assert log == []


async def test_the_version_installed_last_is_the_one_served(home, log, output_dir):
    # 2.0.0 was installed first; 19:30 at +02:00 is half an hour before 18:00 UTC.
    install(home, version="2.0.0", installed_at="2026-12-26T19:30:00+02:00", body="Text of 2.0.0.")
    install(home, version="1.0.0", installed_at="2026-12-26T18:00:00Z", body="Text of 1.0.0.")
    broken = install(home, version="3.0.0", installed_at="2026-12-27T08:00:00Z")
    (broken / "receipt.json").write_text("not a receipt")
    async with Client(build_server()) as client:
        entries = await listing(client, output_dir)
        text = await served(client, output_dir, NAME)
    assert installed_names(entries) == [NAME]
    assert (entries[-1]["version"], entries[-1]["installed_at"]) == (
        "1.0.0",
        "2026-12-26T18:00:00Z",
    )
    assert "Text of 1.0.0." in text and "Text of 2.0.0." not in text
    assert [line for line in log if line.startswith("INFO")] == [
        f"INFO Installed component not served: {home.resolve() / ID / '2.0.0'}: "
        "version 1.0.0 was installed later"
    ]
    assert any("3.0.0: receipt.json is not JSON" in line for line in log)


async def test_a_skill_installed_while_the_server_runs_is_served(home, log, output_dir):
    async with Client(build_server()) as client:
        assert installed_names(await listing(client, output_dir, "listing_1_before.json")) == []
        folder = install(home)
        after = await listing(client, output_dir, "listing_2_installed.json")
        assert installed_names(after) == [NAME]
        assert "rainfall totals" in await served(client, output_dir, NAME)
        shutil.rmtree(folder)
        assert installed_names(await listing(client, output_dir, "listing_3_removed.json")) == []
        with pytest.raises(Exception, match="Unknown skill"):
            await client.read_resource(f"swmm://skills/{NAME}")


async def test_a_component_without_skills_is_passed_over(home, log, output_dir):
    """The folder holds every installed component; one with no skill part is not a fault."""
    folder = install(home, "org.example.backend", "0.4.0", ())
    manifest = json.loads((folder / "hydrocouple-component.json").read_text())
    manifest["parts"] = [{"kind": "compute-backend"}]
    (folder / "hydrocouple-component.json").write_text(json.dumps(manifest, indent=2))
    change(folder / "receipt.json", kinds=["compute-backend"])
    seal(folder)
    async with Client(build_server()) as client:
        assert installed_names(await listing(client, output_dir)) == []
    assert log == []


def _tree(folder: Path) -> dict[str, str]:
    return {
        str(path.relative_to(folder)): (
            hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else "folder"
        )
        for path in sorted(folder.rglob("*"))
    }


async def test_the_folder_is_only_read(home, log, output_dir):
    """Listing and serving change nothing under the folder and run nothing from it."""
    folder = install(home)
    scripts = folder / "rain-check" / "scripts"
    scripts.mkdir()
    marker = output_dir / "a_script_ran.txt"
    (scripts / "setup.sh").write_text(f"#!/bin/sh\necho ran > '{marker}'\n")
    (scripts / "setup.sh").chmod(0o755)
    seal(folder)
    before = _tree(home)
    async with Client(build_server()) as client:
        assert installed_names(await listing(client, output_dir)) == [NAME]
        await served(client, output_dir, NAME)
        await client.get_prompt("use_skill", {"skill_name": NAME})
    assert _tree(home) == before
    assert not marker.exists()


async def test_the_listing_names_what_the_server_lacks(home, log, output_dir, monkeypatch):
    needs = {"openswmmMcp": ">=0.2", "toolsets": ["gym"], "tools": ["report", "gym_score", "dig"]}
    install(home, requires=needs)

    async def unavailable(name: str) -> dict:
        async with Client(build_server()) as client:
            entries = await listing(client, output_dir, f"listing_{name}.json")
        return {entry["name"]: entry.get("unavailable") for entry in entries}

    core = await unavailable("core")
    assert core[NAME] == {"toolsets": ["gym"], "tools": ["dig", "gym_score"]}
    assert core["verified-narrative"] == {"toolsets": ["ledger"], "tools": ["tally"]}
    assert core["scenario-management"] is None
    monkeypatch.setenv("OPENSWMM_MCP_TOOLSETS", "core,ledger")
    ledger = await unavailable("core_ledger")
    assert ledger["verified-narrative"] is None and ledger["model-provenance"] is None
    assert ledger[NAME] == core[NAME]


def test_every_bundled_skill_meets_the_rules_an_installed_one_must():
    for name in BUNDLED:
        text = (Path(skills.__file__).parent / name / "SKILL.md").read_text(encoding="utf-8")
        assert skills.frontmatter_problem(name, text) is None, name


def test_where_the_folder_is(output_dir, monkeypatch):
    """``HYDROCOUPLE_COMPONENTS_HOME`` when set, else the platform's per-user data folder."""
    user = Path.home()
    monkeypatch.setenv("HYDROCOUPLE_COMPONENTS_HOME", str(output_dir / "chosen"))
    assert installed.components_home() == output_dir / "chosen"
    monkeypatch.setenv("HYDROCOUPLE_COMPONENTS_HOME", "")
    monkeypatch.setattr(sys, "platform", "darwin")
    mac = user / "Library" / "Application Support" / "hydrocouple" / "components"
    assert installed.components_home() == mac
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    linux = user / ".local" / "share" / "hydrocouple" / "components"
    assert installed.components_home() == linux
    monkeypatch.setenv("XDG_DATA_HOME", str(output_dir / "xdg"))
    assert installed.components_home() == output_dir / "xdg" / "hydrocouple" / "components"
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("LOCALAPPDATA", str(output_dir / "local"))
    assert installed.components_home() == output_dir / "local" / "hydrocouple" / "components"
