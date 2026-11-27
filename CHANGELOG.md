# Changelog

All dates are ISO 8601 (UTC). Newest version at the top.

## Unreleased

- Pin jelk 0.1.0 with the skill at `skill/SKILL.md`.

- Keep all agent rules in `CLAUDE.md`, as in the Mini Code repository. Remove `GLOBAL_AGENTS.md` and `AGENTS.md`.

- Rename the copy state "locally modified" to "edited". Pin the new jelk page.

- Demo setup: remove CI; add registry-side manifests, optional tags, skill digests, the `page-state` and `self` commands; remove `client.json`.
- Rename the store page to "jelk page" and `store-state` to `page-state`.
- Add the packages `jelk` 0.1.0, `mini-code` 0.6.0 and `mini-spice` 0.1.0.
- Add the repository files (README, CLAUDE, NOTICE, CHANGELOG).
- Add the specification 0.1 (`docs/spec.md`), the schemas and the registry data files.
- Add `tools/jelk_core.py`, `jelk_entry.py`, `jelk_check.py` (C1 to C13, C15) and `jelk_client.py`.
- Add unit tests with fixture packages (`tests/test_jelk.py`).
- Apply the findings of the clean-subagent review (2026-11-27): `pull_request_target`, pipefail, skill frontmatter check, owner login check, more C12 scope, input validation.
- Add the CI workflow `.github/workflows/check.yml`. The checker runs from the base branch.
