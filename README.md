# jelk-repo – the jelk registry

> This content was generated with AI support (Claude, Anthropic) and subsequently checked and, where necessary, revised by a human. Examine it before use.

jelk is a package manager for Claude. It runs as a Claude skill in a claude.ai chat. A jelk package has a page (an artifact), a skill, or both.

This repository is the registry. It lists the trusted packages and pins each version by commit and the SHA-256 hash of each file. It also holds the tools that the jelk skill runs to verify a package before Claude uses it.

The jelk skill and the jelk page are in the repository `canotir/jelk`. To install jelk, use the one-prompt installer in the README of that repository.

Status: demo. The repository is public. jelk 0.1 is made for the owner and trusted contacts (see `docs/spec.md`, section 8 "Later").

## Packages

| Package | Version | Parts | Source |
|---|---|---|---|
| `jelk` | 0.1.0 | page, skill | `canotir/jelk` (has `jelk.json`) |
| `mini-code` | 0.6.0, 0.7.0 | page, skill | `canotir/mini-code-editor`: 0.6.0 tag `v0.6.0`, 0.7.0 commit `ed24d84` (has `jelk.json`) |
| `mini-spice` | 0.1.0 | page, skill | `canotir/mini-spice-editor`, commit `6858847` (has `jelk.json`) |
| `mini-ui` | 0.1.0 | page, skill | `canotir/mini-ui-designer`, tag `v0.1.0`, commit `867a07d` (has `jelk.json`) |

`mini-code` 0.6.0 is a registry-side entry: its manifest is in `registry/manifests/`. From 0.7.0, `mini-code` has its own `jelk.json`. `jelk` has its own `jelk.json` and distributes itself. Entries without a tag pin the commit; the tag is optional.

## Structure

| Path | Content |
|---|---|
| `registry/packages/<name>/` | `package.json` (owner, repository, status) and one `<version>.json` for each version. |
| `registry/manifests/` | Manifests of registry-side packages. |
| `registry/revoked.json` | Revoked packages and versions. jelk reads this file on each command. |
| `registry/reserved.json`, `registry/maintainers.json` | Reserved names, registry owner. |
| `tools/` | `jelk_core.py` (rules, fetch, verification), `jelk_entry.py` (make an entry), `jelk_check.py` (check a change), `jelk_client.py` (commands for the skill). |
| `schemas/` | JSON schemas. They document the formats; the tools implement the rules. |
| `tests/` | Unit tests. |
| `docs/spec.md` | The specification. |

## Setup

1. Install Python 3.10 or newer. The tools use only the standard library.
2. Install git 2.30 or newer.
3. Clone this repository.

## Add a package version

1. Write the manifest to `registry/manifests/<name>-<version>.json` (registry-side package), or add `jelk.json` to the package repository.
2. Make the entry. Use the tag of the release, or the commit if the release has no tag:

   ```sh
   python3 tools/jelk_entry.py --repo https://github.com/<owner>/<repo> --tag vX.Y.Z \
       --manifest registry/manifests/<name>-<version>.json --out registry/packages
   python3 tools/jelk_entry.py --repo https://github.com/<owner>/<repo> --commit <sha> \
       --manifest registry/manifests/<name>-<version>.json --out registry/packages
   ```

   For a package with `jelk.json`, leave out `--manifest`. A new package also needs `registry/packages/<name>/package.json`.
3. Examine the `flags` in the new entry. Each flag is a risk to examine.
4. Run the tests and the checker on a checkout of `main` and a checkout of your branch:

   ```sh
   python3 -m unittest discover -s tests -v
   python3 tools/jelk_check.py --base <main checkout> --pr <branch checkout> --author-id <id> --author-login <login>
   ```

5. Commit. The owner merges into `main`. jelk reads only `main`.

Do not change an entry after the merge. Add a new version instead.

## Revoke a version

Add an item to `registry/revoked.json` (`name`, `version` or `*`, `reason`, `date`, `remove`) and merge into `main`. jelk reports the revocation on the next command and does not install the version.

## Tests

```sh
python3 -m unittest discover -s tests -v
```

The tests make fixture packages as local git repositories in a temporary folder. They need no network.

## License

MIT. See `LICENSE`. External resources: see `NOTICE.md`.

## AI disclosure

Claude (Anthropic) wrote the first version of the specification, the tools, the tests and the documentation.
The owner examines all AI output before use. Commits with AI support carry the trailer `Assisted-by: Claude (Anthropic)`.
