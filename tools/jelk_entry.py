#!/usr/bin/env python3
"""Make a jelk version entry from a tagged package release.

Usage:
    python3 tools/jelk_entry.py --repo https://github.com/<owner>/<repo> --tag vX.Y.Z [--out registry/packages]

The tool fetches the tag commit, reads jelk.json from the git objects,
hashes every file that the entry must list and computes the flags.
It prints the entry as JSON. With --out, it also writes
<out>/<name>/<version>.json. It never overwrites an existing entry.

Exit codes: 0 = entry made, 1 = rule violation or fetch failure, 2 = usage error.
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import jelk_core as core  # noqa: E402


def build_entry(repo: str, tag: str, reserved: dict | None = None, allow_local: bool = False) -> dict:
    """Return a version entry for repo at tag. Raise core.JelkError."""
    if not tag.startswith("v") or core.parse_semver(tag[1:]) is None:
        raise core.JelkError("tag must be v + SemVer")
    commit = core.remote_tag_commit(repo, tag, allow_local)
    with tempfile.TemporaryDirectory(prefix="jelk-entry-") as temp:
        git_dir = Path(temp) / "git"
        core.fetch_commit(repo, commit, git_dir, allow_local)
        manifest = core.parse_json_bytes(core.read_blob(git_dir, commit, "jelk.json"), "jelk.json")
        core.validate_manifest(manifest, reserved)
        if "v" + manifest["version"] != tag:
            raise core.JelkError("jelk.json version does not match the tag")
        blobs = {path: core.read_blob(git_dir, commit, path) for path in core.manifest_paths(manifest)}
    total = sum(len(data) for data in blobs.values())
    if total > core.MAX_TOTAL_SIZE_BYTES:
        raise core.JelkError(f"files are larger than {core.MAX_TOTAL_SIZE_BYTES} bytes in total")
    core.check_parts(manifest, blobs)
    blocks = core.text_blocks(manifest, blobs)
    if blocks:
        raise core.JelkError("C12 blocks: " + "; ".join(blocks))
    entry = {
        "name": manifest["name"],
        "version": manifest["version"],
        "repo": repo,
        "tag": tag,
        "commit": commit,
        "files": {path: core.sha256_hex(data) for path, data in sorted(blobs.items())},
    }
    entry.update(core.entry_fields_from_manifest(manifest))
    entry["flags"] = core.compute_flags(manifest, blobs)
    core.validate_entry(entry, allow_local_repos=allow_local)
    return entry


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Make a jelk version entry from a tag.")
    parser.add_argument("--repo", required=True, help="https://github.com/<owner>/<repo>")
    parser.add_argument("--tag", required=True, help="release tag vX.Y.Z")
    parser.add_argument("--out", help="folder registry/packages; write <name>/<version>.json there")
    parser.add_argument("--reserved", help="path of reserved.json (default: registry/reserved.json next to tools/)")
    args = parser.parse_args(argv)
    reserved_path = Path(args.reserved) if args.reserved else Path(__file__).resolve().parent.parent / "registry" / "reserved.json"
    try:
        reserved = core.load_json_file(reserved_path) if reserved_path.exists() else None
        entry = build_entry(args.repo, args.tag, reserved)
    except core.JelkError as error:
        print(json.dumps({"ok": False, "kind": error.kind, "error": str(error)}), file=sys.stderr)
        return 1
    text = json.dumps(entry, indent=2, ensure_ascii=False) + "\n"
    if args.out:
        target = Path(args.out) / entry["name"] / f"{entry['version']}.json"
        if target.exists():
            print(json.dumps({"ok": False, "error": f"{target} exists. Entries are immutable."}), file=sys.stderr)
            return 1
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
