#!/usr/bin/env python3
"""Deterministic checks C1 to C15 for a change to the registry (docs/spec.md section 6).

Usage:
    python3 tools/jelk_check.py --base <main checkout> --pr <branch checkout> \
        --author-id <numeric GitHub id> --author-login <login>

`base` is a checkout of `main`. Run this file from a trusted checkout.
`pr` is a checkout of the branch to check. The checker reads it only as data:
it never imports, installs or runs anything from `pr` or from a package.

Output: a JSON report on stdout and a short text on stderr.
Exit codes: 0 = no block, 1 = at least one block, 2 = usage error.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tempfile
from pathlib import Path

# Bytecode files would change the base tree that the checker compares.
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import jelk_core as core  # noqa: E402

PACKAGES_DIR = "registry/packages/"
REVOKED_PATH = "registry/revoked.json"
MAINTAINERS_PATH = "registry/maintainers.json"
RESERVED_PATH = "registry/reserved.json"
VERSION_FILE_RE = re.compile(r"^(.+)\.json$")
MAX_TREE_FILES = 20000


class Report:
    def __init__(self):
        self.blocks: list[str] = []
        self.flags: list[str] = []
        self.notes: list[str] = []

    def block(self, check: str, text: str):
        self.blocks.append(f"{check}: {text}")

    def flag(self, check: str, text: str):
        self.flags.append(f"{check}: {text}")

    def as_dict(self):
        return {"ok": not self.blocks, "blocks": self.blocks, "flags": self.flags, "notes": self.notes}


def tree_files(root: Path) -> dict[str, bytes]:
    """Map relative POSIX path to bytes for every file below root, without .git."""
    files = {}
    for path in root.rglob("*"):
        relative = path.relative_to(root).as_posix()
        if relative == ".git" or relative.startswith(".git/"):
            continue
        if path.is_symlink():
            files[relative] = b"<symlink>"
        elif path.is_file():
            files[relative] = path.read_bytes()
        if len(files) > MAX_TREE_FILES:
            raise core.JelkError("too many files in the checkout")
    return files


def load_from(files: dict, path: str, label: str):
    data = files[path]
    if len(data) > core.MAX_REGISTRY_JSON_BYTES:
        raise core.JelkError(f"{label}: file is too large")
    return core.parse_json_bytes(data, label)


def check(base: Path, pr: Path, author_id: int, author_login: str, allow_local: bool = False) -> Report:
    report = Report()
    base_files = tree_files(base)
    pr_files = tree_files(pr)
    changed = sorted(path for path in set(base_files) | set(pr_files) if base_files.get(path) != pr_files.get(path))
    if not changed:
        report.notes.append("no changes")
        return report

    maintainers = load_from(base_files, MAINTAINERS_PATH, "maintainers.json")
    core.validate_maintainers(maintainers)
    is_owner = author_id == maintainers.get("ownerId")
    reserved = load_from(base_files, RESERVED_PATH, "reserved.json")

    owner_paths = [path for path in changed if not path.startswith(PACKAGES_DIR)]
    if owner_paths and not is_owner:
        report.block("C2", f"only the registry owner may change {owner_paths}")

    if REVOKED_PATH in changed:
        try:
            core.validate_revoked(load_from(pr_files, REVOKED_PATH, "revoked.json"))
        except (core.JelkError, KeyError) as error:
            report.block("C1", f"revoked.json: {error}")
    if changed == [REVOKED_PATH]:
        report.notes.append("revocation fast path: package fetches skipped")
        return report
    validators = {RESERVED_PATH: core.validate_reserved, MAINTAINERS_PATH: core.validate_maintainers}
    for path, validator in validators.items():
        if path in changed:
            try:
                validator(load_from(pr_files, path, path))
            except (core.JelkError, KeyError) as error:
                report.block("C1", f"{path}: {error}")

    package_paths = [path for path in changed if path.startswith(PACKAGES_DIR)]
    names = sorted({path[len(PACKAGES_DIR):].split("/", 1)[0] for path in package_paths})
    if len(names) > 1:
        report.block("C2", f"one package per pull request; this one changes {names}")
        return report
    if names:
        check_package(names[0], package_paths, base_files, pr_files, author_id, author_login, is_owner, reserved,
                      report, allow_local)
    return report


def check_package(name, paths, base_files, pr_files, author_id, author_login, is_owner, reserved, report,
                  allow_local):
    prefix = f"{PACKAGES_DIR}{name}/"
    record_path = prefix + "package.json"
    for path in paths:
        rest = path[len(prefix):]
        if path in pr_files and pr_files[path] == b"<symlink>":
            report.block("C2", f"{path}: symlinks are not allowed")
            return
        if path == prefix.rstrip("/") or "/" in rest or not rest.endswith(".json"):
            report.block("C2", f"{path}: only package.json and <version>.json are allowed in a package folder")
            return
        if path in base_files and rest != "package.json":
            report.block("C3", f"{path}: merged version entries are immutable")
    if report.blocks:
        return
    if record_path not in pr_files:
        report.block("C1", f"{record_path} is missing")
        return
    try:
        record = load_from(pr_files, record_path, "package.json")
        core.validate_record(record, allow_local_repos=allow_local)
    except core.JelkError as error:
        report.block("C1", str(error))
        return
    if record["name"] != name:
        report.block("C1", "package.json name does not match the folder")
        return

    base_record = load_from(base_files, record_path, "package.json") if record_path in base_files else None
    if base_record is None:
        # The registry owner may use reserved names (for example the package "jelk").
        problem = core.name_problem(name, None if is_owner else reserved)
        if problem:
            report.block("C10", problem)
            return
        check_similar_names(name, base_files, reserved, report)
        if record["ownerId"] != author_id or record["ownerLogin"] != author_login:
            report.block("C4", "a new package record must name the pull request author (id and login) as owner")
    else:
        if record_path in paths and not is_owner:
            report.block("C2", "only the registry owner may change a package record")
        if base_record["ownerId"] != author_id and not is_owner:
            report.block("C4", "the pull request author is not the package owner")
    if report.blocks:
        return

    new_versions = [path for path in paths if path != record_path and path in pr_files]
    for path in new_versions:
        check_version(name, path, record, base_files, pr_files, None if is_owner else reserved, report, allow_local)


def check_similar_names(name, base_files, reserved, report):
    known = {path[len(PACKAGES_DIR):].split("/", 1)[0] for path in base_files if path.startswith(PACKAGES_DIR)}
    known.discard(".gitkeep")
    known.update(reserved.get("names", []))
    for other in sorted(known):
        if other != name and core.edit_distance(name, other) <= core.SIMILAR_NAME_MAX_DISTANCE:
            report.flag("C10", f"name '{name}' is similar to '{other}'")
        elif other != name and re.sub(r"[-0-9]", "", name) == re.sub(r"[-0-9]", "", other):
            report.flag("C10", f"name '{name}' differs from '{other}' only by hyphens or digits")


def base_entries(base_files) -> list[dict]:
    entries = []
    for path, data in base_files.items():
        if path.startswith(PACKAGES_DIR) and path.endswith(".json") and not path.endswith("/package.json"):
            try:
                entries.append(core.parse_json_bytes(data, path))
            except core.JelkError:
                continue
    return entries


def check_version(name, path, record, base_files, pr_files, reserved, report, allow_local):
    version = VERSION_FILE_RE.match(path.rsplit("/", 1)[1]).group(1)
    try:
        entry = load_from(pr_files, path, path)
        core.validate_entry(entry, allow_local_repos=allow_local)
    except core.JelkError as error:
        report.block("C1", f"{path}: {error}")
        return
    if entry["name"] != name or entry["version"] != version:
        report.block("C1", f"{path}: name or version does not match the file path")
        return
    if entry["repo"] != record["repo"]:
        report.block("C1", f"{path}: repo does not match package.json")
        return
    if entry["license"] not in core.ALLOWED_LICENSES:
        report.block("C6", f"{path}: license is not on the allowed list")
        return
    if entry["capabilities"] != {} and "artifact" not in entry["kinds"]:
        report.block("C1", f"{path}: capabilities without an artifact part")

    with tempfile.TemporaryDirectory(prefix="jelk-check-") as temp:
        try:
            result = core.fetch_and_verify(entry, Path(temp), reserved, allow_local)
        except core.JelkError as error:
            check_id = "C7" if "(C7)" in str(error) else "C11" if "(C11)" in str(error) else \
                "C9" if "(C9)" in str(error) else "C5"
            report.block(check_id, f"{path}: {error}")
            return
        manifest = result["manifest"]
        blobs = {file: (Path(result["verified"]) / file).read_bytes() for file in entry["files"]}
        core.remove_tree(Path(result["dir"]))

    for finding in core.text_blocks(manifest, blobs):
        report.block("C12", finding)
    flags = core.compute_flags(manifest, blobs)
    if flags != entry["flags"]:
        report.block("C8", f"{path}: entry flags {entry['flags']} do not match the computed flags {flags}")
    for flag in flags:
        report.flag("C8" if flag.startswith("page:") else "C13", flag)

    others = [other for other in base_entries(base_files) if other.get("name") != name]
    if "skill" in entry:
        skill_name = entry["skill"]["name"]
        taken = {other.get("skill", {}).get("name") for other in others} | {other.get("name") for other in others}
        if skill_name in taken:
            report.block("C11", f"skill name '{skill_name}' is used by another package")
    own_previous = [other for other in base_entries(base_files) if other.get("name") == name
                    and core.parse_semver(other.get("version")) is not None
                    and core.parse_semver(other["version"]) < core.parse_semver(version)]
    if own_previous:
        previous = max(own_previous, key=lambda other: core.parse_semver(other["version"]))
        if "skill" in entry["kinds"] and "skill" not in previous.get("kinds", []):
            report.flag("C15", f"version {version} adds a skill part")
    else:
        report.notes.append(f"{name}@{version} is the first version of this package")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Check a jelk registry pull request.")
    parser.add_argument("--base", required=True, help="checkout of the base branch")
    parser.add_argument("--pr", required=True, help="checkout of the pull request (data only)")
    parser.add_argument("--author-id", required=True, type=int, help="numeric GitHub id of the PR author")
    parser.add_argument("--author-login", required=True, help="GitHub login of the PR author")
    parser.add_argument("--test-allow-local", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    try:
        report = check(Path(args.base), Path(args.pr), args.author_id, args.author_login, args.test_allow_local)
    except (core.JelkError, KeyError, OSError) as error:
        report = Report()
        report.block("C1", f"checker stopped: {error}")
    result = report.as_dict()
    print(json.dumps(result, indent=2, ensure_ascii=False))
    for line in result["blocks"]:
        print(f"BLOCK {line}", file=sys.stderr)
    for line in result["flags"]:
        print(f"FLAG  {line}", file=sys.stderr)
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
