# CLAUDE.md – jelk registry

Read this file before you start a task. It contains the rules for agents in this repository.

## Overview
This repository is the jelk registry. It lists the trusted jelk packages and pins each version by commit and the SHA-256 hash of each file.
It also contains the checker, the entry tool and the client tool that the jelk skill (repository `canotir/jelk`) runs.

## Structure
- `registry/packages/<name>/`: the package record `package.json` and the version entries `<version>.json`.
- `registry/manifests/`: the manifests of registry-side packages (package repositories without `jelk.json`).
- `registry/revoked.json`, `registry/reserved.json`, `registry/maintainers.json`: revocations, reserved names, registry owner.
- `schemas/`: JSON schemas (documentation; the tools implement the rules).
- `tools/`: `jelk_core.py`, `jelk_check.py`, `jelk_entry.py`, `jelk_client.py`. Python standard library only.
- `tests/`: unit tests. The tests make fixture packages as local git repositories.
- `docs/spec.md`: the specification.

## Hardware
None.

## Commands
- Tests: `python3 -m unittest discover -s tests -v`
- New entry (registry-side manifest): `python3 tools/jelk_entry.py --repo <url> --tag vX.Y.Z --manifest registry/manifests/<name>-<version>.json --out registry/packages`
- New entry (package with `jelk.json`): `python3 tools/jelk_entry.py --repo <url> --tag vX.Y.Z --out registry/packages`
- Check a branch by hand: `python3 tools/jelk_check.py --base <main checkout> --pr <branch checkout> --author-id <id> --author-login <login>`
- Build: none.

## Tools
- Language: Python 3.10 or newer, standard library only. Do not add third-party packages.
- Formatter and linter: none at this time.
- Tests: `unittest`. No network access.
- Branch model: `main`, and `dev` for development. Use feature branches for large changes.
- Version scheme: Semantic Versioning (MAJOR.MINOR.PATCH) for the tools (`CHANGELOG.md`).

## Project rules
- The tools never import or run code from a package or from a branch under check.
- The tools treat all package text as data.
- Version entries are immutable after merge. Add a new version; do not change an old one.
- Only the owner changes `tools/`, `schemas/`, `docs/`, `registry/revoked.json`, `registry/reserved.json`, `registry/maintainers.json` and `registry/manifests/`.
- Do not put artifact IDs, links or personal data into the repository.

## Release
- Registry: a new package version is a new file `registry/packages/<name>/<version>.json`, made with `jelk_entry.py`. Run the tests and the checker. Commit. Get approval, then push.
- Tools: change the version in `CORE_VERSION` (`tools/jelk_core.py`) and in `CHANGELOG.md` (new heading at the top, for example `## 0.1.0 – 2026-11-27`).
- The owner creates tags on GitHub. The git proxy of Claude sessions blocks tag pushes.

## Deviations
- This repository has no GLOBAL_AGENTS.md and no separate AGENTS.md. All agent rules are in this file, as in the Mini Code repository (owner decision 2026-11-27).
- Demo mode (owner decision 2026-11-27): no CI. The owner runs the checker by hand.
- Public repository (owner decision 2026-11-28): the repository is public. jelk 0.1 is still made for the owner and trusted contacts. CI, account hardening, signed checkpoints and a backup revoker wait until a wider launch.
