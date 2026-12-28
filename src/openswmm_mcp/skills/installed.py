"""Skills installed in the per-user HydroCouple component folder.

SWMMVis installs a component from the HydroCouple Registry into one folder per version::

    <home>/<id>/<version>/receipt.json                 what was installed, from where, its tier,
                                                       and each installed file's size and SHA-256
    <home>/<id>/<version>/hydrocouple-component.json   the component's manifest
    <home>/<id>/<version>/<skill-name>/SKILL.md        one folder per ``agent-skill`` part

This module only reads that folder. It never downloads, updates, removes or runs anything in
it. Every file there is someone else's input: each is read through :func:`_read`, which
follows links first and refuses a file outside its version folder, a file that is not a
regular file and a file over a size limit; names taken from a file are checked against the
registry's patterns before they are used.

The manifest and every ``SKILL.md`` served must have the size and SHA-256 the receipt records
for them, checked on the very bytes that are served. That catches a file changed after
installation by anything that did not also rewrite the receipt. The receipt itself is not
signed, so this is no defence against a program that can write in the user's own folder: it
can rewrite the receipt as well. A skill folder's other files (``references/``, ``scripts/``)
are never read or served by this server, so they are not checked here.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import sys
from datetime import datetime, timezone
from pathlib import Path

HOME_VARIABLE = "HYDROCOUPLE_COMPONENTS_HOME"
RECEIPT = "receipt.json"
MANIFEST = "hydrocouple-component.json"
RECEIPT_SCHEMA = "hydrocouple.receipt/1"
MANIFEST_SCHEMA = "hydrocouple.component/1"
#: The registry's tiers (``[tiers]`` in its ``categories.toml``) and what each says of a skill.
TIERS = {
    "built-in": "part of the engine or SWMMVis",
    "bundled": "first-party, shipped with the installers",
    "official": "first-party; HydroCouple releases it on its own",
    "verified": "third-party; the registry checked this version",
    "community": "third-party; the registry lists it and did not check its text",
}
#: The tiers of third-party components. The notice above such a skill's text says so.
THIRD_PARTY = ("verified", "community")
MAX_RECEIPT_BYTES = 1 << 20  # it lists every installed file of the component
MAX_MANIFEST_BYTES = 1 << 20  # the registry's own limit for a manifest
MAX_SKILL_BYTES = 256 * 1024

# The patterns and lengths of the registry's manifest schema (component-1.schema.json).
_ID = re.compile(r"[A-Za-z][A-Za-z0-9_.-]{0,127}")
_VERSION = re.compile(r"[0-9][A-Za-z0-9.+-]{0,63}")
_SKILL = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")  # at most 64 characters
_URL = re.compile(r"https://\S+")
# A receipt's record of one file: a relative path with "/" separators, and a SHA-256.
_PATH = re.compile(r"[^/\\:][^\\:]*")
_SHA256 = re.compile(r"[0-9a-f]{64}")
#: The receipt's record of the installed files: each path's SHA-256 and size.
Listed = dict[str, tuple[str, int]]


class _Refused(Exception):
    """Why a file or a version folder is not used."""


def components_home() -> Path:
    """The per-user component folder: ``HYDROCOUPLE_COMPONENTS_HOME`` when it is set, else
    the folder SWMMVis installs into on this platform."""
    override = os.environ.get(HOME_VARIABLE)
    if override:
        return Path(override)
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "hydrocouple" / "components"
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local"
    else:
        base = os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share"
    return Path(base) / "hydrocouple" / "components"


def _read(path: Path, folder: Path, limit: int, listed: Listed | None) -> str:
    """The text of *path*: a regular file of at most *limit* bytes that, with every link
    followed, lies inside *folder*.

    *listed* is the receipt's record of the installed files (``None`` to read the receipt
    itself). The file is read once, and the bytes returned are the bytes checked: they must
    have the size and SHA-256 the receipt records for *path*.
    """
    name = path.relative_to(folder).as_posix()
    try:
        real = path.resolve(strict=True)
        if not real.is_relative_to(folder):
            raise _Refused(f"{name} leads outside its version folder")
        info = real.stat()
        if not stat.S_ISREG(info.st_mode):
            raise _Refused(f"{name} is not a regular file")
        if info.st_size > limit:
            raise _Refused(f"{name} is larger than {limit} bytes")
        with real.open("rb") as stream:
            data = stream.read(limit + 1)
    except FileNotFoundError as exc:
        raise _Refused(f"{name} is missing") from exc
    except (OSError, RuntimeError) as exc:  # RuntimeError: links in a loop, before Python 3.13
        raise _Refused(f"{name} cannot be read ({type(exc).__name__})") from exc
    if len(data) > limit:
        raise _Refused(f"{name} is larger than {limit} bytes")
    if listed is not None:
        if name not in listed:
            raise _Refused(f"{name} is not in the receipt's list of installed files")
        if listed[name] != (hashlib.sha256(data).hexdigest(), len(data)):
            raise _Refused(
                f"{name} was changed after installation: "
                "its size or SHA-256 is not what the receipt records"
            )
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise _Refused(f"{name} is not UTF-8 text") from exc


def _object(folder: Path, name: str, limit: int, listed: Listed | None) -> dict:
    try:
        value = json.loads(_read(folder / name, folder, limit, listed))
    except (ValueError, RecursionError) as exc:
        raise _Refused(f"{name} is not JSON") from exc
    if not isinstance(value, dict):
        raise _Refused(f"{name} is not a JSON object")
    return value


def _line(value, limit: int) -> bool:
    """Whether *value* is text that can be shown on one line: no control characters."""
    return isinstance(value, str) and 0 < len(value) <= limit and value.isprintable()


def _time(value) -> datetime | None:
    """An ISO 8601 time as UTC (which a time with no offset is taken to be)."""
    if not isinstance(value, str) or len(value) > 40:
        return None
    try:
        moment = datetime.fromisoformat(value[:-1] + "+00:00" if value.endswith("Z") else value)
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        return moment.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        return None


def _listed(receipt: dict) -> Listed:
    """A receipt's list of the installed files, by path."""
    files = receipt.get("files")
    if not isinstance(files, list):
        raise _Refused(f"{RECEIPT} lists no installed files")
    listed: Listed = {}
    for entry in files:
        entry = entry if isinstance(entry, dict) else {}
        path, digest, size = entry.get("path"), entry.get("sha256"), entry.get("size")
        well_formed = (
            isinstance(path, str)
            and _PATH.fullmatch(path)  # relative: no leading "/", no backslash, no colon
            and ".." not in path.split("/")
            and isinstance(digest, str)
            and _SHA256.fullmatch(digest)
            and isinstance(size, int)
            and not isinstance(size, bool)
            and size >= 0
        )
        if not well_formed or path in listed:
            raise _Refused(f"{RECEIPT} has a malformed entry in its list of installed files")
        listed[path] = (digest, size)
    return listed


def _receipt(folder: Path, ident: str, version: str) -> dict:
    """The facts this server uses from a version folder's receipt."""
    receipt = _object(folder, RECEIPT, MAX_RECEIPT_BYTES, None)
    if receipt.get("schema") != RECEIPT_SCHEMA:
        raise _Refused(f"{RECEIPT} is not a {RECEIPT_SCHEMA} receipt")
    if receipt.get("id") != ident or receipt.get("version") != version:
        raise _Refused(f"{RECEIPT} is for another id or version than its folders name")
    tier = receipt.get("tier")
    if not isinstance(tier, str) or tier not in TIERS:
        raise _Refused(f"{RECEIPT} states no known tier")
    repository = receipt.get("repository")
    if not _line(repository, 512) or not _URL.fullmatch(repository):
        raise _Refused(f"{RECEIPT} states no https repository address")
    installed_at = _time(receipt.get("installedAt"))
    if installed_at is None:
        raise _Refused(f"{RECEIPT} states no readable installedAt time")
    return {
        "tier": tier,
        "repository": repository,
        "installed_at": installed_at,
        "files": _listed(receipt),
    }


def _names(requires: dict, key: str) -> list[str]:
    names = requires.get(key, [])
    if not isinstance(names, list) or len(names) > 64 or not all(_line(n, 64) for n in names):
        raise _Refused(f"{MANIFEST} has a part whose requires.{key} is not a list of names")
    return names


def _parts(folder: Path, ident: str, version: str, listed: Listed) -> tuple[str, dict[str, dict]]:
    """The vendor a version folder's manifest states and its ``agent-skill`` parts: each
    skill folder's name with the tools and toolsets the part requires."""
    manifest = _object(folder, MANIFEST, MAX_MANIFEST_BYTES, listed)
    if manifest.get("schema") != MANIFEST_SCHEMA:
        raise _Refused(f"{MANIFEST} is not a {MANIFEST_SCHEMA} manifest")
    if manifest.get("id") != ident or manifest.get("version") != version:
        raise _Refused(f"{MANIFEST} is for another id or version than the receipt and folders")
    if not _line(manifest.get("vendor"), 120):
        raise _Refused(f"{MANIFEST} states no vendor on one line")
    parts = manifest.get("parts")
    if not isinstance(parts, list) or not all(isinstance(part, dict) for part in parts):
        raise _Refused(f"{MANIFEST} has no list of parts")
    skills: dict[str, dict] = {}
    for part in parts:
        if part.get("kind") != "agent-skill":
            continue
        skill, requires = part.get("skill"), part.get("requires", {})
        if not isinstance(skill, str) or len(skill) > 64 or not _SKILL.fullmatch(skill):
            raise _Refused(f"{MANIFEST} has an agent-skill part that names no skill folder")
        if not isinstance(requires, dict):
            raise _Refused(f"{MANIFEST} has a part whose requires is not an object")
        requires = {key: _names(requires, key) for key in ("toolsets", "tools")}
        skills.setdefault(skill, requires)
    return manifest["vendor"], skills


def _folders(parent: Path, pattern: re.Pattern[str], what: str, refused: list[str]) -> list[Path]:
    """The real folders in *parent* whose names match *pattern*. Hidden entries (``.incoming``,
    where a download is kept until it is checked) are passed over without a note."""
    found = []
    for entry in sorted(parent.iterdir()):
        if entry.name.startswith("."):
            continue
        if not pattern.fullmatch(entry.name):
            refused.append(f"{entry}: its name is not {what}")
        elif entry.is_symlink() or not entry.is_dir():
            refused.append(f"{entry}: not a folder of its own (a link or a file)")
        else:
            found.append(entry)
    return found


def _latest(id_dir: Path, refused: list[str], ignored: list[str]) -> tuple[Path, dict] | None:
    """The version folder of one component with the latest ``installedAt``, and its receipt."""
    versions = []
    for folder in _folders(id_dir, _VERSION, "a version", refused):
        try:
            receipt = _receipt(folder, id_dir.name, folder.name)
        except _Refused as reason:
            refused.append(f"{folder}: {reason}")
        else:
            versions.append((receipt["installed_at"], folder.name, folder, receipt))
    if not versions:
        return None
    versions.sort(key=lambda item: item[:2])
    *older, (_, _, folder, receipt) = versions
    ignored += [f"{item[2]}: version {folder.name} was installed later" for item in older]
    return folder, receipt


def _component(id_dir: Path, refused: list[str], ignored: list[str]) -> list[dict]:
    """The skills of the component installed in *id_dir*, from its latest version."""
    latest = _latest(id_dir, refused, ignored)
    if latest is None:
        return []
    folder, receipt = latest
    try:
        vendor, parts = _parts(folder, id_dir.name, folder.name, receipt["files"])
    except _Refused as reason:
        refused.append(f"{folder}: {reason}")
        return []
    for entry in sorted(folder.iterdir()):
        if entry.name not in parts and os.path.lexists(entry / "SKILL.md"):
            refused.append(f"{entry}: no agent-skill part of {MANIFEST} names it")
    skills = []
    for skill, requires in parts.items():
        # SKILL.md is the one file of a skill folder that is read, here or anywhere in this
        # server, so it is the one file of it that is checked against the receipt.
        try:
            text = _read(folder / skill / "SKILL.md", folder, MAX_SKILL_BYTES, receipt["files"])
        except _Refused as reason:
            refused.append(f"{folder}: {reason}")
            continue
        skills.append(
            {
                "skill": skill,
                "folder": folder / skill,
                "text": text,
                "id": id_dir.name,
                "version": folder.name,
                "vendor": vendor,
                "repository": receipt["repository"],
                "tier": receipt["tier"],
                "installed_at": receipt["installed_at"].strftime("%Y-%m-%dT%H:%M:%SZ"),
                "requires": requires,
            }
        )
    return skills


def scan(home: Path | None = None) -> tuple[list[dict], list[str], list[str]]:
    """Read the skills installed under *home* (default: :func:`components_home`).

    Returns the skills found, what was refused and what was ignored, the last two as one line
    of text each. A skill is a dict with ``skill`` (its folder's name), ``folder``, ``text``
    (its ``SKILL.md`` as read; its frontmatter is not checked here), ``id``, ``version``,
    ``vendor``, ``repository``, ``tier``, ``installed_at`` and ``requires``. A component with
    several versions gives the one whose receipt has the latest ``installedAt``. A home that
    does not exist gives nothing.
    """
    skills: list[dict] = []
    refused: list[str] = []
    ignored: list[str] = []
    home = home or components_home()
    try:
        id_dirs = _folders(home.resolve(strict=True), _ID, "a component id", refused)
    except FileNotFoundError:
        return skills, refused, ignored
    except (OSError, RuntimeError) as exc:
        return skills, [f"{home}: cannot be read ({type(exc).__name__})"], ignored
    for id_dir in id_dirs:
        try:
            skills += _component(id_dir, refused, ignored)
        except OSError as exc:
            refused.append(f"{id_dir}: cannot be read ({type(exc).__name__})")
    return skills, refused, ignored
