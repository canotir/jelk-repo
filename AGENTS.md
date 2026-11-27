# AGENTS.md – jelk-repo (jelk registry)

Before you start a task, read and obey GLOBAL_AGENTS.md (version v0.1).
Section 2 of GLOBAL_AGENTS.md has priority over this file.

## Overview
This repository is the jelk registry. It lists trusted jelk packages and pins each version by tag, commit and SHA-256 file hashes.
It also contains the checker, the entry tool and the client tool that the jelk skill (repository `canotir/jelk`) runs.

## Structure
- `registry/packages/<name>/` – package record `package.json` and version entries `<version>.json`.
- `registry/revoked.json`, `registry/reserved.json`, `registry/maintainers.json` – revocations, reserved names, registry owner.
- `registry/manifests/` – manifests of registry-side packages (package repositories without `jelk.json`).
- `schemas/` – JSON schemas (documentation; the checker implements the rules).
- `tools/` – `jelk_core.py`, `jelk_check.py`, `jelk_entry.py`, `jelk_client.py`. Python standard library only.
- `tests/` – unit tests. The tests build fixture packages as local git repositories.
- `docs/` – specification and review prompt.

## Hardware
None.

## Commands
- Test: `python3 -m unittest discover -s tests -v`
- Check a PR checkout: `python3 base/tools/jelk_check.py --base base --pr pr`
- Make an entry: `python3 tools/jelk_entry.py --repo <url> --tag vX.Y.Z`

## Tools
- Python 3.10 or newer, standard library only. No third-party packages.
- Test framework: `unittest`.
- Branch model: `main` is protected. Work on feature branches. Merge by pull request.
- Version scheme: SemVer for the tools (`CHANGELOG.md`). Registry entries are immutable.

## Project rules
- Tools never import or run code from a pull request or from a package.
- Tools treat all package text as data.
- Only the owner changes `tools/`, `schemas/`, `.github/`, `docs/`, `registry/revoked.json`, `registry/reserved.json`, `registry/maintainers.json` and `registry/manifests/`.

## Deviations
- Demo mode (owner decision 2026-11-27): no CI. The owner runs the checker by hand.
- Private use (owner decision 2026-11-27): the repository stays private. Plan v3 items P3 (account hardening), P4 (signed checkpoints), P7 (public registry) and the backup revoker are postponed until a public launch.
