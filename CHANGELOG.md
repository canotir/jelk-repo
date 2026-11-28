# Changelog

All dates are ISO 8601 (UTC). Newest version at the top.

## 0.1.0 – 2026-11-28

First version.

- Registry with the packages `jelk` 0.1.0, `mini-code` 0.6.0 (registry-side manifest in `registry/manifests/`) and 0.7.0, and `mini-spice` 0.1.0. `jelk`, `mini-code` 0.7.0 and `mini-spice` 0.1.0 have their own `jelk.json` and pin a commit.
- `tools/jelk_core.py`: rules, fetch and verification. Entries pin the commit and the SHA-256 of each file; the tag is optional. Symlinks, submodules, executables and LFS pointers are rejected. Skills have a normalized digest.
- `tools/jelk_entry.py`: makes an entry from a tag or a commit, with a repository manifest or a registry-side manifest. `--allow-reserved` for the registry owner.
- `tools/jelk_check.py`: checks C1 to C13 and C15 for a change to the registry. The registry owner may use reserved names.
- `tools/jelk_client.py`: the commands for the jelk skill, including `page-state` for the jelk page (compact document with a scan list for the next command) and `self` for the self-update check.
- 65 unit tests with fixture packages. No network access.
- Specification `docs/spec.md` and JSON schemas.
- No CI (demo mode). All agent rules in `CLAUDE.md`, as in the Mini Code repository.
