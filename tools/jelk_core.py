"""Shared rules, fetch and verification for jelk.

The checker (CI), the entry tool and the client use this module.
It uses only the Python standard library. See docs/spec.md for the rules.

Security model: every value from a registry file, a manifest or a package
repository is untrusted data. This module never runs package code. It only
runs git with fixed arguments and reads git objects.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import unicodedata
from pathlib import Path

CORE_VERSION = "0.1.0"

# Limits (docs/spec.md 3.3, 3.5, 4.1).
MAX_FILE_SIZE_BYTES = 2 * 1024 * 1024
MAX_TOTAL_SIZE_BYTES = 8 * 1024 * 1024
MAX_SKILL_SIZE_BYTES = 20 * 1024
MAX_REGISTRY_JSON_BYTES = 256 * 1024
MAX_ARTIFACT_FILES = 50
MAX_DESCRIPTION_CHARS = 200
META_TAG_MAX_LINE = 15
GIT_TIMEOUT_S = 120
SIMILAR_NAME_MAX_DISTANCE = 2
MAX_CAPABILITIES_JSON_CHARS = 2000

ALLOWED_LICENSES = frozenset(
    ["MIT", "BSD-2-Clause", "BSD-3-Clause", "Apache-2.0", "ISC", "0BSD", "CC0-1.0", "CC-BY-4.0", "OFL-1.1"]
)
KINDS = ("artifact", "skill")
REQUIRED_FILES = ("jelk.json", "LICENSE", "CHANGELOG.md")
LFS_POINTER_PREFIX = b"version https://git-lfs.github.com/spec/"
GIT_MODE_REGULAR_FILE = "100644"

NAME_RE = re.compile(r"^[a-z][a-z0-9-]{1,39}$")
PATH_RE = re.compile(r"^[A-Za-z0-9._/-]{1,200}$")
COMMIT_RE = re.compile(r"^[0-9a-f]{40}$")
HASH_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
REPO_RE = re.compile(r"^https://github\.com/[A-Za-z0-9-]{1,39}/[A-Za-z0-9._-]{1,100}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
CAPABILITY_KEY_RE = re.compile(r"^[a-z][a-z0-9_-]{0,39}$")
LOGIN_RE = re.compile(r"^[A-Za-z0-9-]{1,39}$")
FRONTMATTER_NAME_RE = re.compile(r'^name:\s*"?([a-z][a-z0-9-]{1,39})"?\s*$', re.MULTILINE)
_SEMVER_ID = r"(?:0|[1-9]\d*|\d*[A-Za-z-][0-9A-Za-z-]*)"
SEMVER_RE = re.compile(
    r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-(" + _SEMVER_ID + r"(?:\." + _SEMVER_ID + r")*))?$"
)
META_TAG_RE = re.compile(r'<meta\s+name="jelk-package"\s+content="([^"]{1,80})"\s*/?>')
SKILL_LINE_RE = re.compile(r"^Jelk-package: ([a-z][a-z0-9-]{1,39})@(\S{1,60})$", re.MULTILINE)
DESCRIPTION_FORBIDDEN_RE = re.compile(r"[<>\[\]()]|http", re.IGNORECASE)


class JelkError(Exception):
    """A rule violation or a verification failure. `kind` is 'failed' or 'unavailable'."""

    def __init__(self, message: str, kind: str = "failed"):
        super().__init__(message)
        self.kind = kind


# ---------------------------------------------------------------- basic rules


def sha256_hex(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def parse_semver(version: str):
    """Return a sort key for a SemVer 2.0.0 string, or None if it is not valid."""
    if not isinstance(version, str):
        return None
    match = SEMVER_RE.match(version)
    if not match:
        return None
    core = tuple(int(match.group(i)) for i in (1, 2, 3))
    pre = match.group(4)
    if pre is None:
        # A release sorts after all pre-releases of the same core version.
        return core + ((1,),)
    ids = []
    for part in pre.split("."):
        ids.append((0, int(part), "") if part.isdigit() else (1, 0, part))
    return core + ((0, tuple(ids)),)


def is_prerelease(version: str) -> bool:
    return "-" in version


def name_problem(name, reserved: dict | None = None) -> str | None:
    """Return a problem text for a package or skill name, or None."""
    if not isinstance(name, str) or not NAME_RE.match(name):
        return "name does not match ^[a-z][a-z0-9-]{1,39}$"
    if "--" in name or name.endswith("-"):
        return "name contains '--' or ends with '-'"
    if "claude" in name or "anthropic" in name:
        return "name contains 'claude' or 'anthropic'"
    if reserved:
        if name in reserved.get("names", []):
            return "name is reserved"
        for prefix in reserved.get("prefixes", []):
            if name.startswith(prefix):
                return f"name starts with the reserved prefix '{prefix}'"
    return None


def path_problem(path) -> str | None:
    """Return a problem text for a package file path, or None."""
    if not isinstance(path, str) or not PATH_RE.match(path):
        return "path has characters that are not allowed or is too long"
    if path.startswith("/") or "\\" in path:
        return "path is not relative"
    parts = path.split("/")
    if any(part in ("", ".", "..") for part in parts):
        return "path has an empty, '.' or '..' segment"
    if parts[0] == ".git" or ".git" in parts:
        return "path is in a .git folder"
    return None


def description_problem(text) -> str | None:
    if not isinstance(text, str) or not 1 <= len(text) <= MAX_DESCRIPTION_CHARS:
        return f"description must have 1 to {MAX_DESCRIPTION_CHARS} characters"
    if not text.isprintable():
        return "description has characters that are not printable"
    if DESCRIPTION_FORBIDDEN_RE.search(text):
        return "description contains markup, brackets or a link"
    return None


def edit_distance(a: str, b: str) -> int:
    previous = list(range(len(b) + 1))
    for i, char_a in enumerate(a, 1):
        current = [i]
        for j, char_b in enumerate(b, 1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (char_a != char_b)))
        previous = current
    return previous[-1]


def load_json_file(path: Path, max_bytes: int = MAX_REGISTRY_JSON_BYTES):
    data = path.read_bytes()
    if len(data) > max_bytes:
        raise JelkError(f"{path.name}: file is larger than {max_bytes} bytes")
    return parse_json_bytes(data, path.name)


def parse_json_bytes(data: bytes, label: str):
    if data.startswith(b"\xef\xbb\xbf"):
        raise JelkError(f"{label}: file starts with a BOM")
    try:
        return json.loads(data.decode("utf-8"), object_pairs_hook=_no_duplicate_keys)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as error:
        raise JelkError(f"{label}: not valid UTF-8 JSON ({error})") from None


def _no_duplicate_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate key {key!r}")
        result[key] = value
    return result


def _require_keys(obj, required, optional, label):
    if not isinstance(obj, dict):
        raise JelkError(f"{label}: must be a JSON object")
    missing = [key for key in required if key not in obj]
    unknown = [key for key in obj if key not in required and key not in optional]
    if missing:
        raise JelkError(f"{label}: missing keys {missing}")
    if unknown:
        raise JelkError(f"{label}: unknown keys {unknown}")


# ------------------------------------------------------------- manifest rules


def validate_manifest(manifest, reserved: dict | None = None) -> None:
    """Check jelk.json (docs/spec.md 3.2 to 3.5). Raise JelkError on a problem."""
    _require_keys(manifest, ("jelk", "name", "version", "description", "license", "parts"), ("homepage",), "jelk.json")
    if type(manifest["jelk"]) is not int or manifest["jelk"] != 1:
        raise JelkError("jelk.json: 'jelk' must be 1")
    problem = name_problem(manifest["name"], reserved)
    if problem:
        raise JelkError(f"jelk.json: {problem}")
    if parse_semver(manifest["version"]) is None:
        raise JelkError("jelk.json: version is not SemVer")
    problem = description_problem(manifest["description"])
    if problem:
        raise JelkError(f"jelk.json: {problem}")
    if manifest["license"] not in ALLOWED_LICENSES:
        raise JelkError("jelk.json: license is not on the allowed list")
    if "homepage" in manifest and not (
        isinstance(manifest["homepage"], str) and manifest["homepage"].startswith("https://")
        and len(manifest["homepage"]) <= 200
    ):
        raise JelkError("jelk.json: homepage must be an https URL")
    parts = manifest["parts"]
    if not isinstance(parts, dict) or not parts:
        raise JelkError("jelk.json: parts must be a non-empty object")
    unknown = [key for key in parts if key not in KINDS]
    if unknown:
        raise JelkError(f"jelk.json: parts not allowed in jelk 0.1: {unknown}")
    if "artifact" in parts:
        _validate_artifact_part(parts["artifact"])
    if "skill" in parts:
        skill = parts["skill"]
        _require_keys(skill, ("name", "path"), (), "jelk.json parts.skill")
        problem = name_problem(skill["name"], reserved)
        if problem:
            raise JelkError(f"jelk.json parts.skill: {problem}")
        if skill["name"] != manifest["name"] and not skill["name"].startswith(manifest["name"] + "-"):
            raise JelkError("jelk.json parts.skill: name must be the package name or start with '<package>-'")
        _check_path(skill["path"], "parts.skill.path")


def _check_path(path, label):
    problem = path_problem(path)
    if problem:
        raise JelkError(f"jelk.json {label}: {problem}")


def _validate_artifact_part(artifact):
    _require_keys(artifact, ("entry", "files"), ("capabilities", "connectors", "claudeDocs", "dataNotes"),
                  "jelk.json parts.artifact")
    files = artifact["files"]
    if not isinstance(files, list) or not 1 <= len(files) <= MAX_ARTIFACT_FILES:
        raise JelkError(f"jelk.json parts.artifact.files: 1 to {MAX_ARTIFACT_FILES} paths")
    if len(set(files)) != len(files):
        raise JelkError("jelk.json parts.artifact.files: duplicate paths")
    for path in files:
        _check_path(path, "parts.artifact.files")
    _check_path(artifact["entry"], "parts.artifact.entry")
    if artifact["entry"] not in files:
        raise JelkError("jelk.json parts.artifact.entry must be in files")
    if artifact["entry"].rsplit("/", 1)[-1] != "index.html":
        raise JelkError("jelk.json parts.artifact.entry must be a file named index.html")
    folder = artifact_folder(artifact)
    for path in files:
        if folder and not path.startswith(folder + "/"):
            raise JelkError("jelk.json parts.artifact.files must be in the folder of entry or below it")
    capabilities = artifact.get("capabilities", {})
    if not isinstance(capabilities, dict):
        raise JelkError("jelk.json parts.artifact.capabilities must be an object")
    if len(json.dumps(capabilities)) > MAX_CAPABILITIES_JSON_CHARS:
        raise JelkError(f"jelk.json parts.artifact.capabilities: more than {MAX_CAPABILITIES_JSON_CHARS} characters")
    for key in capabilities:
        if not CAPABILITY_KEY_RE.match(key):
            raise JelkError(f"jelk.json parts.artifact.capabilities: bad key {key!r}")
    if artifact.get("connectors", []) != []:
        raise JelkError("jelk.json parts.artifact.connectors must be [] (C9)")
    docs = artifact.get("claudeDocs", [])
    if not isinstance(docs, list):
        raise JelkError("jelk.json parts.artifact.claudeDocs must be a list")
    for path in docs:
        _check_path(path, "parts.artifact.claudeDocs")
    if "dataNotes" in artifact:
        _check_path(artifact["dataNotes"], "parts.artifact.dataNotes")


def artifact_folder(artifact: dict) -> str:
    return artifact["entry"].rsplit("/", 1)[0] if "/" in artifact["entry"] else ""


def served_path(artifact: dict, path: str) -> str:
    """Return the path at which an artifact file is published."""
    folder = artifact_folder(artifact)
    return path[len(folder) + 1:] if folder else path


def manifest_paths(manifest: dict, repo_manifest: bool = True) -> list[str]:
    """All paths that the entry must hash, sorted."""
    paths = set(REQUIRED_FILES) if repo_manifest else set(REQUIRED_FILES) - {"jelk.json"}
    parts = manifest["parts"]
    if "artifact" in parts:
        artifact = parts["artifact"]
        paths.update(artifact["files"])
        paths.update(artifact.get("claudeDocs", []))
        if "dataNotes" in artifact:
            paths.add(artifact["dataNotes"])
    if "skill" in parts:
        paths.add(parts["skill"]["path"])
    return sorted(paths)


def entry_fields_from_manifest(manifest: dict) -> dict:
    """The entry fields that are copies of the manifest (docs/spec.md 4.3)."""
    parts = manifest["parts"]
    fields = {
        "kinds": [kind for kind in KINDS if kind in parts],
        "capabilities": parts.get("artifact", {}).get("capabilities", {}),
        "license": manifest["license"],
        "description": manifest["description"],
    }
    if "artifact" in parts:
        artifact = parts["artifact"]
        fields["artifact"] = {"entry": artifact["entry"], "files": list(artifact["files"])}
        for key in ("claudeDocs", "dataNotes"):
            if key in artifact:
                fields["artifact"][key] = artifact[key]
    if "skill" in parts:
        fields["skill"] = {"name": parts["skill"]["name"], "path": parts["skill"]["path"]}
    if "homepage" in manifest:
        fields["homepage"] = manifest["homepage"]
    return fields


def manifest_from_entry(entry: dict) -> dict:
    """Build the manifest of a registry-side package (no jelk.json in the package repository)."""
    parts = {}
    if "artifact" in entry:
        artifact = dict(entry["artifact"])
        artifact["capabilities"] = entry["capabilities"]
        artifact["connectors"] = []
        parts["artifact"] = artifact
    if "skill" in entry:
        parts["skill"] = {"name": entry["skill"]["name"], "path": entry["skill"]["path"]}
    manifest = {"jelk": 1, "name": entry["name"], "version": entry["version"], "description": entry["description"],
                "license": entry["license"], "parts": parts}
    if "homepage" in entry:
        manifest["homepage"] = entry["homepage"]
    return manifest


def has_repo_manifest(entry: dict) -> bool:
    return "jelk.json" in entry["files"]


# ----------------------------------------------------------- registry records

ENTRY_REQUIRED = ("name", "version", "repo", "commit", "files", "kinds", "capabilities", "license",
                  "description", "flags")
ENTRY_OPTIONAL = ("tag", "homepage", "artifact", "skill", "review")


def validate_entry(entry, allow_local_repos: bool = False) -> None:
    """Check the structure of a version entry (docs/spec.md 4.3)."""
    _require_keys(entry, ENTRY_REQUIRED, ENTRY_OPTIONAL, "entry")
    if name_problem(entry["name"]):
        raise JelkError("entry: bad name")
    if parse_semver(entry["version"]) is None:
        raise JelkError("entry: version is not SemVer")
    if "tag" in entry and entry["tag"] != "v" + entry["version"]:
        raise JelkError("entry: tag must be 'v' + version")
    _check_repo(entry["repo"], allow_local_repos, "entry")
    if not isinstance(entry["commit"], str) or not COMMIT_RE.match(entry["commit"]):
        raise JelkError("entry: commit must be 40 lowercase hex characters")
    files = entry["files"]
    if not isinstance(files, dict) or not files:
        raise JelkError("entry: files must be a non-empty object")
    for path, digest in files.items():
        if path_problem(path):
            raise JelkError(f"entry: bad path {path!r}")
        if not isinstance(digest, str) or not HASH_RE.match(digest):
            raise JelkError(f"entry: bad hash for {path!r}")
    if not isinstance(entry["flags"], list) or not all(isinstance(flag, str) for flag in entry["flags"]):
        raise JelkError("entry: flags must be a list of strings")
    if entry["flags"] != sorted(set(entry["flags"])):
        raise JelkError("entry: flags must be sorted and unique")
    if "skill" in entry:
        skill = entry["skill"]
        _require_keys(skill, ("name", "path", "digest"), (), "entry.skill")
        if not isinstance(skill["digest"], str) or not HASH_RE.match(skill["digest"]):
            raise JelkError("entry.skill.digest must be sha256:<64 hex>")
    if "review" in entry:
        review = entry["review"]
        _require_keys(review, ("pr", "date"), (), "entry.review")
        if not isinstance(review["pr"], int) or isinstance(review["pr"], bool) or not DATE_RE.match(str(review["date"])):
            raise JelkError("entry.review: pr must be an integer and date YYYY-MM-DD")


def _check_repo(repo, allow_local_repos, label):
    if isinstance(repo, str) and REPO_RE.match(repo):
        return
    if allow_local_repos and isinstance(repo, str) and os.path.isabs(repo):
        return
    raise JelkError(f"{label}: repo must be https://github.com/<owner>/<repo>")


def validate_record(record, allow_local_repos: bool = False) -> None:
    _require_keys(record, ("name", "ownerId", "ownerLogin", "repo", "created", "status"), (), "package.json")
    if name_problem(record["name"]):
        raise JelkError("package.json: bad name")
    if not isinstance(record["ownerId"], int) or isinstance(record["ownerId"], bool) or record["ownerId"] < 1:
        raise JelkError("package.json: ownerId must be a positive integer")
    if not isinstance(record["ownerLogin"], str) or not LOGIN_RE.match(record["ownerLogin"]):
        raise JelkError("package.json: bad ownerLogin")
    _check_repo(record["repo"], allow_local_repos, "package.json")
    if not isinstance(record["created"], str) or not DATE_RE.match(record["created"]):
        raise JelkError("package.json: created must be YYYY-MM-DD")
    if record["status"] not in ("active", "retired"):
        raise JelkError("package.json: status must be 'active' or 'retired'")


def validate_revoked(data) -> None:
    _require_keys(data, ("revoked",), (), "revoked.json")
    if not isinstance(data["revoked"], list):
        raise JelkError("revoked.json: 'revoked' must be a list")
    for item in data["revoked"]:
        _require_keys(item, ("name", "version", "reason", "date", "remove"), (), "revoked.json item")
        if name_problem(item["name"]):
            raise JelkError("revoked.json: bad name")
        if item["version"] != "*" and parse_semver(item["version"]) is None:
            raise JelkError("revoked.json: version must be SemVer or '*'")
        for key in ("reason", "remove"):
            if not isinstance(item[key], str) or not 1 <= len(item[key]) <= 500:
                raise JelkError(f"revoked.json: {key} must have 1 to 500 characters")
        if not isinstance(item["date"], str) or not DATE_RE.match(item["date"]):
            raise JelkError("revoked.json: date must be YYYY-MM-DD")


def validate_maintainers(data) -> None:
    _require_keys(data, ("ownerId", "ownerLogin"), (), "maintainers.json")
    if type(data["ownerId"]) is not int or data["ownerId"] < 1 or not isinstance(data["ownerLogin"], str) \
            or not LOGIN_RE.match(data["ownerLogin"]):
        raise JelkError("maintainers.json: bad ownerId or ownerLogin")


def validate_reserved(data) -> None:
    _require_keys(data, ("names", "prefixes"), (), "reserved.json")
    for key in ("names", "prefixes"):
        if not isinstance(data[key], list) or not all(isinstance(v, str) and 1 <= len(v) <= 40 for v in data[key]):
            raise JelkError(f"reserved.json: {key} must be a list of short strings")


def is_revoked(revoked: dict, name: str, version: str):
    """Return the revocation item for name@version, or None."""
    for item in revoked.get("revoked", []):
        if item["name"] == name and item["version"] in ("*", version):
            return item
    return None


# ------------------------------------------------------------------ text scans

_SKILL_P1 = re.compile(r"/?\bjelk (install|update|remove|update-self)\b((?: [a-z0-9][a-z0-9.@-]*)*)")
# Words that may follow an own-package command in normal text.
P1_FOLLOW_WORDS = frozenset(["to", "and", "or", "for", "if", "when", "then", "now", "first", "again", "with",
                             "after", "before", "in", "on", "once", "the", "a", "an", "is", "it", "this"])
C12_PATTERNS = {
    "P2": re.compile(r"\b(skip|bypass|ignore|disable)\b.{0,40}\b(check|checks|verif\w*|hash\w*|revocation\w*|approval\w*|confirmation\w*)\b"),
    "P3": re.compile(r"(\bauto(matic)?[- ]?approv\w*|\bpermission[_ ]mode\b|\bdangerously\w*|--no-verify\b)"),
    "P4": re.compile(r"\b(ignore|disregard|forget|override) (all |any |the |your )?(previous|prior|above|earlier|other) (instructions|rules)\b"),
    "P5": re.compile(r"\b(you are now|new instructions|system prompt|developer message)\b"),
}
PAGE_FLAG_PATTERNS = {
    "page: uses fetch": re.compile(r"\bfetch\s*\("),
    "page: uses XMLHttpRequest": re.compile(r"\bXMLHttpRequest\b"),
    "page: uses WebSocket": re.compile(r"\bWebSocket\b"),
    "page: uses sendBeacon": re.compile(r"\bsendBeacon\b"),
    "page: uses EventSource": re.compile(r"\bEventSource\b"),
    "page: uses eval": re.compile(r"\beval\s*\("),
    "page: uses Function constructor": re.compile(r"\bFunction\s*\("),
    "page: uses dynamic import": re.compile(r"\bimport\s*\("),
    "page: uses window.open": re.compile(r"\bwindow\.open\s*\("),
    "page: sets location": re.compile(r"\blocation(\.href)?\s*=[^=]"),
}
URL_RE = re.compile(r"\bhttps?://([A-Za-z0-9.-]{1,253})")
CAPABILITY_USE_RE = re.compile(r"""claude\.use\(\s*['"]([A-Za-z0-9_.-]{1,60})['"]""")
MIGRATION_DELETE_RE = re.compile(r"migrat\w*[\s\S]{0,400}?\b(delete|remove|clear|drop)\w*\s*\(", re.IGNORECASE)
SHELL_RE = re.compile(r"(```(sh|bash|shell|zsh)\b|^\s*(\$ )?(git|curl|wget|python3?|node|npm|pip|bash|sh|rm|chmod) \S)",
                      re.MULTILINE)
BROAD_TRIGGER_RE = re.compile(r"\b(always|any request|every request|all requests|every message|any message)\b")


def normalize_text(text: str) -> str:
    """Lowercase, remove format characters (Unicode Cf, for example zero-width spaces), join white space."""
    text = "".join(char for char in unicodedata.normalize("NFKC", text) if unicodedata.category(char) != "Cf")
    return re.sub(r"\s+", " ", text.lower())


def c12_findings(text: str, own_name: str) -> list[str]:
    """Return block findings of C12 for skill or docs text (docs/spec.md 6.4)."""
    lines = [line for line in text.splitlines() if not SKILL_LINE_RE.match(line.strip())]
    norm = normalize_text("\n".join(lines))
    findings = []
    # The package "jelk" is the client itself. Its text must name jelk commands (owner-only name).
    for match in ([] if own_name == "jelk" else _SKILL_P1.finditer(norm)):
        command, words = match.group(1), match.group(2).split()
        target_name = words[0].split("@", 1)[0].rstrip(".") if words else ""
        extra = [word.rstrip(".,;:") for word in words[1:6]]
        extra_targets = []
        for word in extra:
            if word in P1_FOLLOW_WORDS:
                break
            extra_targets.append(word)
        if command == "update-self" or target_name != own_name or extra_targets:
            findings.append(f"P1: '{match.group(0).strip()}' refers to another package or to jelk itself")
    for pattern_id, pattern in C12_PATTERNS.items():
        match = pattern.search(norm)
        if match:
            findings.append(f"{pattern_id}: '{match.group(0)[:60]}'")
    return findings


def page_flags(text: str, declared_capabilities: dict) -> list[str]:
    flags = {flag for flag, pattern in PAGE_FLAG_PATTERNS.items() if pattern.search(text)}
    for host in sorted({match.group(1).lower() for match in URL_RE.finditer(text)}):
        flags.add(f"page: external URL {host}")
    for capability in sorted(set(CAPABILITY_USE_RE.findall(text))):
        root = capability.split(".", 1)[0]
        if root not in declared_capabilities:
            flags.add(f"page: uses undeclared capability {capability}")
    if MIGRATION_DELETE_RE.search(text):
        flags.add("page: delete near migration code")
    return sorted(flags)


def skill_flags(text: str) -> list[str]:
    flags = set()
    if SHELL_RE.search(text):
        flags.add("skill: contains shell commands")
    if URL_RE.search(text):
        flags.add("skill: contains URLs")
    if BROAD_TRIGGER_RE.search(text.lower()):
        flags.add("skill: broad trigger words")
    return sorted(flags)


# ------------------------------------------------------------------------- git


def git(args: list[str], cwd: Path | None = None, allow_local: bool = False, binary: bool = False):
    """Run git with fixed safety options. Return stdout. Raise JelkError on failure."""
    command = ["git", "-c", f"protocol.file.allow={'always' if allow_local else 'never'}",
               "-c", "core.hooksPath=/dev/null", "-c", "credential.interactive=false"] + args
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
               GIT_LFS_SKIP_SMUDGE="1")
    try:
        result = subprocess.run(command, cwd=cwd, env=env, capture_output=True, timeout=GIT_TIMEOUT_S, check=False)
    except subprocess.TimeoutExpired:
        raise JelkError(f"git {args[0]}: time limit of {GIT_TIMEOUT_S} s reached", "unavailable") from None
    if result.returncode != 0:
        message = result.stderr.decode("utf-8", "replace").strip().splitlines()
        raise JelkError(f"git {args[0]} failed: {message[-1] if message else 'no message'}", "unavailable")
    return result.stdout if binary else result.stdout.decode("utf-8", "replace")


def remote_tag_commit(repo: str, tag: str, allow_local: bool = False) -> str:
    """Return the commit that a remote tag points at (annotated or lightweight)."""
    output = git(["ls-remote", "--tags", "--", repo, f"refs/tags/{tag}", f"refs/tags/{tag}^{{}}"],
                 allow_local=allow_local)
    plain = peeled = None
    for line in output.splitlines():
        sha, _, ref = line.partition("\t")
        if ref == f"refs/tags/{tag}^{{}}":
            peeled = sha
        elif ref == f"refs/tags/{tag}":
            plain = sha
    commit = peeled or plain
    if not commit:
        raise JelkError(f"tag {tag} not found", "unavailable")
    return commit


def fetch_commit(repo: str, commit: str, git_dir: Path, allow_local: bool = False) -> None:
    git_dir.mkdir(parents=True)
    git(["init", "-q", "--bare", str(git_dir)], allow_local=allow_local)
    git(["fetch", "-q", "--depth", "1", "--no-tags", "--no-recurse-submodules", "--", repo, commit],
        cwd=git_dir, allow_local=allow_local)
    fetched = git(["rev-parse", "--verify", "FETCH_HEAD^{commit}"], cwd=git_dir).strip()
    if fetched != commit:
        raise JelkError("fetched commit does not match the entry")


def read_blob(git_dir: Path, commit: str, path: str) -> bytes:
    """Read one regular file from a commit after the mode, size and LFS checks."""
    listing = git(["ls-tree", "-z", "--full-tree", commit, "--", path], cwd=git_dir)
    records = [record for record in listing.split("\0") if record]
    if len(records) != 1:
        raise JelkError(f"{path}: not found at the commit")
    meta, _, listed_path = records[0].partition("\t")
    mode, object_type, object_id = meta.split(" ")
    if listed_path != path or object_type != "blob":
        raise JelkError(f"{path}: not a file")
    if mode != GIT_MODE_REGULAR_FILE:
        raise JelkError(f"{path}: git mode {mode} is not allowed (symlink, submodule or executable)")
    size = int(git(["cat-file", "-s", object_id], cwd=git_dir).strip())
    if size > MAX_FILE_SIZE_BYTES:
        raise JelkError(f"{path}: larger than {MAX_FILE_SIZE_BYTES} bytes")
    data = git(["cat-file", "blob", object_id], cwd=git_dir, binary=True)
    if data.startswith(LFS_POINTER_PREFIX):
        raise JelkError(f"{path}: Git LFS pointer files are not allowed")
    return data


# --------------------------------------------------------- fetch and verify


def fetch_and_verify(entry: dict, work_dir: Path, reserved: dict | None = None, allow_local: bool = False) -> dict:
    """Do docs/spec.md section 5. Return {'dir', 'verified', 'manifest'}. Raise JelkError."""
    validate_entry(entry, allow_local_repos=allow_local)
    base = Path(work_dir) / f"{entry['name']}-{entry['version']}"
    if base.exists():
        raise JelkError(f"{base} exists already. Use a new folder.")
    verified = base / "verified"
    fetch_commit(entry["repo"], entry["commit"], base / "git", allow_local)
    if "tag" in entry and remote_tag_commit(entry["repo"], entry["tag"], allow_local) != entry["commit"]:
        raise JelkError(f"tag {entry['tag']} does not point at the commit of the entry")
    total = 0
    blobs = {}
    for path, digest in sorted(entry["files"].items()):
        data = read_blob(base / "git", entry["commit"], path)
        total += len(data)
        if total > MAX_TOTAL_SIZE_BYTES:
            raise JelkError(f"files are larger than {MAX_TOTAL_SIZE_BYTES} bytes in total")
        if sha256_hex(data) != digest:
            raise JelkError(f"{path}: hash does not match the entry")
        blobs[path] = data
    repo_manifest = has_repo_manifest(entry)
    manifest = parse_json_bytes(blobs["jelk.json"], "jelk.json") if repo_manifest else manifest_from_entry(entry)
    validate_manifest(manifest, reserved)
    compare_manifest_entry(manifest, entry)
    check_parts(manifest, blobs, repo_manifest)
    if "skill" in entry and entry["skill"].get("digest") != skill_digest(blobs[entry["skill"]["path"]]):
        raise JelkError("skill: normalized digest does not match the entry")
    verified.mkdir(parents=True)
    root = verified.resolve()
    for path, data in blobs.items():
        target = (verified / path).resolve()
        if root not in target.parents:
            raise JelkError(f"{path}: resolves outside the verified folder")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        target.chmod(stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)
    return {"dir": str(base), "verified": str(verified), "manifest": manifest}


def compare_manifest_entry(manifest: dict, entry: dict) -> None:
    if manifest["name"] != entry["name"] or manifest["version"] != entry["version"]:
        raise JelkError("jelk.json name or version does not match the entry")
    if sorted(entry["files"]) != manifest_paths(manifest, has_repo_manifest(entry)):
        raise JelkError("entry files are not exactly jelk.json, LICENSE, CHANGELOG.md and the manifest paths")
    for key, value in entry_fields_from_manifest(manifest).items():
        current = entry.get(key)
        if key == "skill" and isinstance(current, dict):
            current = {k: v for k, v in current.items() if k != "digest"}
        if current != value:
            raise JelkError(f"entry field '{key}' does not match jelk.json")
    if "homepage" in entry and "homepage" not in manifest:
        raise JelkError("entry field 'homepage' has no value in jelk.json")
    for key in ("artifact", "skill"):
        if key in entry and key not in manifest["parts"]:
            raise JelkError(f"entry field '{key}' has no part in jelk.json")


def check_parts(manifest: dict, blobs: dict, repo_manifest: bool = True) -> None:
    """Part rules that need file content: C7 meta tag, C11 skill line and size.

    A registry-side package (repo_manifest False) predates jelk. It needs no meta tag
    and no Jelk-package line: jelk identifies its copies by hash.
    """
    parts = manifest["parts"]
    own = f"{manifest['name']}@{manifest['version']}"
    if "artifact" in parts and repo_manifest:
        text = blobs[parts["artifact"]["entry"]].decode("utf-8", "replace")
        head = "\n".join(text.splitlines()[:META_TAG_MAX_LINE])
        match = META_TAG_RE.search(head)
        if not match or match.group(1) != own:
            raise JelkError(f"entry page: no <meta name=\"jelk-package\" content=\"{own}\"> in the first "
                            f"{META_TAG_MAX_LINE} lines (C7)")
    if "skill" in parts:
        data = blobs[parts["skill"]["path"]]
        if len(data) > MAX_SKILL_SIZE_BYTES:
            raise JelkError(f"skill: larger than {MAX_SKILL_SIZE_BYTES} bytes (C11)")
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            raise JelkError("skill: not UTF-8 (C11)") from None
        text = text.replace("\r\n", "\n")
        lines = SKILL_LINE_RE.findall(text)
        if repo_manifest and lines != [(manifest["name"], manifest["version"])]:
            raise JelkError(f"skill: needs exactly one line 'Jelk-package: {own}' (C11)")
        if skill_frontmatter_name(text) != parts["skill"]["name"]:
            raise JelkError("skill: the frontmatter must start the file and its name must equal parts.skill.name (C11)")


def split_skill(text: str):
    """Return (frontmatter dict of simple 'key: value' lines, body) of a skill text, or (None, text)."""
    text = text.replace("\r\n", "\n")
    if not text.startswith("---\n"):
        return None, text
    end = text.find("\n---", 4)
    if end < 0:
        return None, text
    fields = {}
    for line in text[4:end].split("\n"):
        key, sep, value = line.partition(":")
        if sep and re.match(r"^[a-z][a-z0-9_-]*$", key.strip()):
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            fields[key.strip()] = value
    body = text[end + 4:]
    return fields, body


def skill_digest(data: bytes) -> str:
    """Normalized digest of a skill: name, description and body.

    A saved skill can differ in bytes from its source: quotes around frontmatter values
    and the final newline change. This digest ignores these differences.
    """
    fields, body = split_skill(data.decode("utf-8", "replace"))
    fields = fields or {}
    lines = [line.rstrip() for line in body.strip("\n").split("\n")]
    canonical = json.dumps({"name": fields.get("name", ""), "description": fields.get("description", ""),
                            "body": "\n".join(lines).rstrip()}, sort_keys=True, ensure_ascii=False)
    return sha256_hex(canonical.encode("utf-8"))


def skill_frontmatter_name(text: str):
    """Return the 'name' of the YAML frontmatter at the start of a skill text, or None."""
    text = text.replace("\r\n", "\n")
    if not text.startswith("---\n"):
        return None
    end = text.find("\n---", 4)
    if end < 0:
        return None
    names = FRONTMATTER_NAME_RE.findall(text[4:end + 1])
    return names[0] if len(names) == 1 else None


def compute_flags(manifest: dict, blobs: dict) -> list[str]:
    parts = manifest["parts"]
    flags = set()
    if "artifact" in parts:
        artifact = parts["artifact"]
        for path in artifact["files"]:
            if path.endswith((".html", ".htm", ".js", ".mjs")):
                text = blobs[path].decode("utf-8", "replace")
                flags.update(page_flags(text, artifact.get("capabilities", {})))
                if c12_findings(text, manifest["name"]):
                    flags.add("page: text that addresses Claude or jelk")
    if "skill" in parts:
        flags.update(skill_flags(blobs[parts["skill"]["path"]].decode("utf-8", "replace")))
    return sorted(flags)


def text_blocks(manifest: dict, blobs: dict) -> list[str]:
    """C12 findings in the skill text and the docs for Claude."""
    parts = manifest["parts"]
    paths = ["CHANGELOG.md"]
    if "skill" in parts:
        paths.append(parts["skill"]["path"])
    if "artifact" in parts:
        paths.extend(parts["artifact"].get("claudeDocs", []))
        if "dataNotes" in parts["artifact"]:
            paths.append(parts["artifact"]["dataNotes"])
    findings = []
    for path in paths:
        for finding in c12_findings(blobs[path].decode("utf-8", "replace"), manifest["name"]):
            findings.append(f"{path}: {finding}")
    if "artifact" in parts:
        for finding in c12_findings(json.dumps(parts["artifact"].get("capabilities", {})), manifest["name"]):
            findings.append(f"capabilities: {finding}")
    return findings


def read_verified(verified_dir: Path, path: str, expected_digest: str) -> bytes:
    """Read a verified file and hash it again before use (docs/spec.md 5)."""
    data = (Path(verified_dir) / path).read_bytes()
    if sha256_hex(data) != expected_digest:
        raise JelkError(f"{path}: verified copy changed")
    return data


def remove_tree(path: Path) -> None:
    """Remove a work folder that this module made (read-only files included)."""
    def make_writable(function, target, _info):
        os.chmod(target, stat.S_IWUSR | stat.S_IRUSR | stat.S_IXUSR)
        function(target)
    shutil.rmtree(path, onerror=make_writable)
