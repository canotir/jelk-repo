# jelk-repo – the jelk registry

> This content was generated with AI support (Claude, Anthropic) and subsequently checked and, where necessary, revised by a human. Examine it before use.

## Purpose

jelk is a package manager for Claude. It runs as a Claude skill in a claude.ai chat.
A jelk package can contain an artifact (a page), a skill, automations (scheduled task templates), or a bundle of these parts.

This repository is the registry. It lists the trusted packages.
Each version entry pins the package repository, the tag, the commit and the SHA-256 hash of each file.
The jelk skill lives in the repository `canotir/jelk`. The file `registry/client.json` pins the skill release.

Status: private. Only the owner and invited contacts use it.

## Setup

1. Install Python 3.10 or newer. The tools use only the standard library.
2. Install git 2.30 or newer.
3. Clone this repository.

## Use

Make a version entry for a tagged package release:

```sh
python3 tools/jelk_entry.py --repo https://github.com/<owner>/<repo> --tag v1.2.3 --out registry/packages
```

Check a pull request checkout against the base branch:

```sh
python3 base/tools/jelk_check.py --base base --pr pr
```

Add a package version:

1. Create the tag `vX.Y.Z` in the package repository.
2. Run `jelk_entry.py` for that tag.
3. Open a pull request with the new files in `registry/packages/<name>/`.
4. Wait for the CI check and the Claude review.
5. The owner merges the pull request.

See `docs/spec.md` for the full specification.

## CI

The workflow `.github/workflows/check.yml` runs the checker from the base branch with a read-only token.

- Bootstrap: the first pull request that adds `tools/` fails, because `main` has no checker yet. The owner merges that pull request after a local test run.
- Make the check `jelk-check` required in the branch ruleset of `main`.
- Package repositories must be readable by the workflow token. For a private package repository, this needs an extra read token. This is not solved yet.

## Tests

```sh
python3 -m unittest discover -s tests -v
```

The tests build fixture packages as local git repositories in a temporary folder. They need no network.

## License

MIT. See `LICENSE`. External resources: see `NOTICE.md`.

## AI disclosure

Claude (Anthropic) wrote the first version of the specification, the tools, the tests and the documentation.
The owner examines all AI output before use. Commits with AI support carry the trailer `Assisted-by: Claude (Anthropic)`.
