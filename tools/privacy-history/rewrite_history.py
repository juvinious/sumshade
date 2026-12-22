#!/usr/bin/env python3
"""Local-only, narrow history rewrite for the Sumshade public-main candidate.

The only historical content edit this tool makes is the removal of the
``app/tray/tray.cpp`` comment block that describes a local SSH Git remote
setting (the comment directly above the canonical HTTPS ``repositoryUrl``
constant). Everything else is copied byte-for-byte: commit headers, messages,
author and committer metadata, parent order, tree entry modes and order, and
every unaffected blob, tree and commit.

The tool never writes to the source repository. It fetches the frozen inputs
into a fresh, mode-0700 workspace that it creates itself, and keeps all
evidence in that workspace, outside the candidate tree.

This tool verifies the narrow transformation only. It is not a privacy scan:
the later exact-candidate assignment must still run the project's privacy
scan over every object reachable from the candidate tip.

Subcommands:
  rewrite  create the candidate and its evidence in a new workspace
  verify   re-check an existing workspace candidate from first principles

Exit status: 0 success, 2 usage error, 3 refusal or verification failure.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import stat
import subprocess
import sys
from pathlib import Path

TOOL_VERSION = 1
TARGET_PATH = b"app/tray/tray.cpp"
REGULAR_MODES = (b"100644", b"100755")

# Signature of the content this tool knows how to remove. Values are never
# hard-coded: any scp-style or ssh-scheme Git address, and any Git remote URL
# setting name, counts as a hit. The scheme separator is written as "/{2}" so
# that this source file does not itself contain an address-shaped string.
SSH_ADDRESS_RE = re.compile(
    rb"ssh:/{2}[^\s'\"<>]+"
    rb"|[A-Za-z0-9._-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}:[A-Za-z0-9._~-][A-Za-z0-9._~/-]*"
)
REMOTE_SETTING_RE = re.compile(rb"\bremote\.[A-Za-z0-9._-]+\.(?:push)?url\b")
ANCHOR_RE = re.compile(
    rb'^[ \t]*constexpr[ \t]+auto[ \t]+repositoryUrl[ \t]*=[ \t]*"https://[^"\s]+"[ \t]*;[ \t]*$'
)
LINE_COMMENT_RE = re.compile(rb"^[ \t]*//")

# Commit headers that are copied verbatim when a commit has to be rewritten.
# Anything else (gpgsig, gpgsig-sha256, mergetag, unknown headers) would be
# invalidated or misrepresented, so the tool refuses instead.
PRESERVABLE_HEADERS = {b"tree", b"parent", b"author", b"committer", b"encoding"}

OID_RE = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
IDENT_RE = re.compile(r"^[^<>\n]+ <[^<>\n]+>$")
GIT_DATE_RE = re.compile(r"^[0-9]{1,12} [+-][0-9]{4}$")

REF_BASELINE = "refs/original/baseline"
REF_SANITIZED = "refs/original/sanitized-commit"
REF_REWRITTEN = "refs/candidate/rewritten-baseline"
REF_CANDIDATE = "refs/candidate/tip"

BOUNDARY = (
    "This evidence verifies only the narrow historical transformation "
    "(removal of the tray.cpp local SSH remote comment, byte-exact "
    "preservation of everything else) and that the candidate tip tree equals "
    "the supplied sanitized tree. It is not a privacy scan. The project's "
    "privacy scan over all history reachable from the candidate tip is a "
    "separate, required later step."
)


class Refusal(Exception):
    """A safe refusal; the message never contains blob content."""


# --------------------------------------------------------------------------
# Git plumbing


def git_env() -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(
        {
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_NO_REPLACE_OBJECTS": "1",
            "GIT_TERMINAL_PROMPT": "0",
            "LC_ALL": "C",
        }
    )
    return env


class Repo:
    def __init__(self, git_dir: Path):
        self.git_dir = git_dir
        self._batch = None
        self.hash_len = None

    def run(self, *args, input_bytes: bytes | None = None, check: bool = True) -> bytes:
        proc = subprocess.run(
            ["git", f"--git-dir={self.git_dir}", *args],
            input=input_bytes,
            capture_output=True,
            env=git_env(),
        )
        if check and proc.returncode != 0:
            # Git stderr can carry paths, ref names or content; only the
            # tool-chosen subcommand and the exit status are reported.
            raise Refusal(f"git {args[0]} failed with status {proc.returncode}")
        return proc.stdout

    def read(self, oid: str) -> tuple[str, bytes]:
        if self._batch is None:
            self._batch = subprocess.Popen(
                ["git", f"--git-dir={self.git_dir}", "cat-file", "--batch"],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                env=git_env(),
            )
        self._batch.stdin.write(oid.encode() + b"\n")
        self._batch.stdin.flush()
        header = self._batch.stdout.readline().split()
        if len(header) != 3:
            raise Refusal(f"object {oid} is missing from the workspace")
        size = int(header[2])
        data = self._batch.stdout.read(size)
        self._batch.stdout.read(1)
        return header[1].decode(), data

    def read_typed(self, oid: str, kind: str) -> bytes:
        actual, data = self.read(oid)
        if actual != kind:
            raise Refusal(f"object {oid} is a {actual}, expected {kind}")
        return data

    def write(self, kind: str, data: bytes) -> str:
        return self.run("hash-object", "-t", kind, "-w", "--stdin", input_bytes=data).decode().strip()

    def close(self):
        if self._batch is not None:
            self._batch.stdin.close()
            self._batch.wait()
            self._batch = None


# --------------------------------------------------------------------------
# Content transformation


def has_signature(data: bytes) -> bool:
    return bool(SSH_ADDRESS_RE.search(data) or REMOTE_SETTING_RE.search(data))


def _strip_eol(line: bytes) -> bytes:
    return line.rstrip(b"\r\n")


def transform_target(data: bytes) -> tuple[bytes, dict | None]:
    """Remove the local-SSH-remote comment from one tray.cpp version.

    Returns (new_data, info). info is None when the blob has no signature and
    is returned unchanged. Raises Refusal for any shape it does not know.
    """
    if not has_signature(data):
        return data, None
    if b"\0" in data:
        raise Refusal("target blob with a remote signature is binary")
    lines = data.splitlines(keepends=True)
    anchors = [i for i, line in enumerate(lines) if ANCHOR_RE.match(_strip_eol(line))]
    if len(anchors) != 1:
        raise Refusal(
            f"target blob has a remote signature but {len(anchors)} repositoryUrl HTTPS anchors"
        )
    anchor = anchors[0]
    start = anchor
    while start > 0 and LINE_COMMENT_RE.match(lines[start - 1]):
        start -= 1
    block = b"".join(lines[start:anchor])
    if start == anchor or not SSH_ADDRESS_RE.search(block):
        raise Refusal("remote signature is not inside the comment block above repositoryUrl")
    new = b"".join(lines[:start] + lines[anchor:])
    if has_signature(new):
        raise Refusal("remote signature remains outside the known comment block")
    return new, {"first_line": start + 1, "removed_lines": anchor - start}


def check_removal_shape(old: bytes, new: bytes) -> None:
    """Independent check: new is old minus one contiguous block of // lines
    that directly precedes the unchanged HTTPS anchor line."""
    a = old.splitlines(keepends=True)
    b = new.splitlines(keepends=True)
    removed = len(a) - len(b)
    if removed <= 0:
        raise Refusal("changed target blob did not lose lines")
    prefix = 0
    while prefix < len(b) and a[prefix] == b[prefix]:
        prefix += 1
    if a[prefix + removed :] != b[prefix:]:
        raise Refusal("changed target blob differs by more than one removed block")
    block = a[prefix : prefix + removed]
    if not all(LINE_COMMENT_RE.match(line) for line in block):
        raise Refusal("removed block contains non-comment lines")
    if prefix >= len(b) or not ANCHOR_RE.match(_strip_eol(b[prefix])):
        # The removed block might be ambiguous with identical neighbours;
        # accept only if the anchor directly follows the removal point.
        raise Refusal("removed block does not directly precede the HTTPS anchor")
    if has_signature(new):
        raise Refusal("changed target blob still contains a remote signature")


# --------------------------------------------------------------------------
# Trees and commits


def parse_tree(data: bytes, hash_len: int):
    entries = []
    pos = 0
    while pos < len(data):
        sp = data.index(b" ", pos)
        nul = data.index(b"\0", sp)
        mode = data[pos:sp]
        name = data[sp + 1 : nul]
        oid = data[nul + 1 : nul + 1 + hash_len].hex()
        if len(oid) != hash_len * 2:
            raise Refusal("truncated tree object")
        entries.append((mode, name, oid))
        pos = nul + 1 + hash_len
    return entries


def serialize_tree(entries) -> bytes:
    return b"".join(mode + b" " + name + b"\0" + bytes.fromhex(oid) for mode, name, oid in entries)


class Rewriter:
    def __init__(self, repo: Repo):
        self.repo = repo
        self.tree_memo: dict[tuple[str, bytes], str] = {}
        self.blob_memo: dict[str, str] = {}
        self.blob_changes: dict[str, dict] = {}

    def rewrite_tree(self, oid: str, prefix: bytes = b"") -> str:
        key = (oid, prefix)
        if key in self.tree_memo:
            return self.tree_memo[key]
        entries = parse_tree(self.repo.read_typed(oid, "tree"), self.repo.hash_len)
        out = []
        changed = False
        for mode, name, child in entries:
            path = prefix + name
            new_child = child
            if mode == b"40000":
                new_child = self.rewrite_tree(child, path + b"/")
            elif mode == b"160000":
                pass  # gitlink: no object to inspect, copied as-is
            elif mode in REGULAR_MODES or mode == b"120000":
                new_child = self.rewrite_blob(child, mode, path)
            else:
                raise Refusal(f"unknown tree entry mode in tree {oid}")
            changed |= new_child != child
            out.append((mode, name, new_child))
        result = self.repo.write("tree", serialize_tree(out)) if changed else oid
        self.tree_memo[key] = result
        return result

    def rewrite_blob(self, oid: str, mode: bytes, path: bytes) -> str:
        if path == TARGET_PATH:
            # The entry mode is validated before the memo is consulted: the
            # same blob seen earlier as a regular file must not let a symlink
            # (or other non-regular) entry inherit its rewritten ID.
            if mode not in REGULAR_MODES:
                if has_signature(self.repo.read_typed(oid, "blob")):
                    raise Refusal(f"target path entry with a remote signature is not a regular file (blob {oid})")
                return oid
            if oid in self.blob_memo:
                return self.blob_memo[oid]
            data = self.repo.read_typed(oid, "blob")
            new_data, info = transform_target(data)
            if info is None:
                self.blob_memo[oid] = oid
                return oid
            new_oid = self.repo.write("blob", new_data)
            self.blob_memo[oid] = new_oid
            self.blob_changes[oid] = {"path": TARGET_PATH.decode(), "old_blob": oid, "new_blob": new_oid, **info}
            return new_oid
        data = self.repo.read_typed(oid, "blob")
        if has_signature(data):
            raise Refusal(f"remote signature found outside the known target (blob {oid}); refusing")
        return oid


def split_commit(raw: bytes):
    head, sep, message = raw.partition(b"\n\n")
    if not sep:
        head, message = raw.rstrip(b"\n"), b""
        sep = b""
    fields = []
    for line in head.split(b"\n"):
        if line.startswith(b" ") and fields:
            fields[-1][1].append(line)
        else:
            key, _, _ = line.partition(b" ")
            fields.append((key, [line]))
    return fields, sep, message


def commit_tree_parents(raw: bytes) -> tuple[str, list[str]]:
    fields, _, _ = split_commit(raw)
    keys = [k for k, _ in fields]
    if not keys or keys[0] != b"tree":
        raise Refusal("commit does not start with a tree header")
    tree = fields[0][1][0].split(b" ", 1)[1].decode()
    parents = []
    for key, lines in fields[1:]:
        if key != b"parent":
            break
        parents.append(lines[0].split(b" ", 1)[1].decode())
    if keys.count(b"parent") != len(parents):
        raise Refusal("commit has non-contiguous parent headers")
    return tree, parents


def rebuild_commit(raw: bytes, tree: str, parents: list[str]) -> bytes:
    fields, sep, message = split_commit(raw)
    unknown = {k for k, _ in fields} - PRESERVABLE_HEADERS
    if unknown:
        # Header names come from the input and are reported by category only.
        categories = sorted(header_category(k) for k in unknown)
        raise Refusal(
            "a commit that must be rewritten carries headers the tool cannot preserve "
            f"(categories: {', '.join(sorted(set(categories)))})"
        )
    _, old_parents = commit_tree_parents(raw)
    rest = fields[1 + len(old_parents) :]
    out = [f"tree {tree}".encode()] + [f"parent {p}".encode() for p in parents]
    for _, lines in rest:
        out.extend(lines)
    return b"\n".join(out) + sep + message


def header_category(name: bytes) -> str:
    if name.startswith(b"gpgsig"):
        return "signature"
    if name == b"mergetag":
        return "signed-merge-tag"
    return "unrecognized"


def commit_order(repo: Repo, tip: str) -> list[str]:
    return repo.run("rev-list", "--topo-order", "--reverse", tip).decode().split()


# --------------------------------------------------------------------------
# Workspace safety


def _git_probe(path: Path, *args) -> str | None:
    proc = subprocess.run(["git", "-C", str(path), "rev-parse", *args], capture_output=True, env=git_env())
    return proc.stdout.decode().strip() if proc.returncode == 0 else None


def _inside(child: Path, parent: Path) -> bool:
    return child == parent or parent in child.parents


def source_locations(source: Path) -> list[Path]:
    paths = [source.resolve()]
    for arg in ("--absolute-git-dir", "--git-common-dir"):
        value = _git_probe(source, "--path-format=absolute", arg)
        if not value:
            raise Refusal("source is not a readable Git repository")
        paths.append(Path(value).resolve())
    # A bare source has no top level; that probe alone may fail.
    toplevel = _git_probe(source, "--path-format=absolute", "--show-toplevel")
    if toplevel:
        paths.append(Path(toplevel).resolve())
    return paths


def create_workspace(workspace: Path, protected: list[Path]) -> Path:
    workspace = Path(os.path.abspath(workspace))
    if os.path.lexists(workspace):
        raise Refusal("workspace already exists; a fresh workspace is required for every run")
    parent = workspace.parent.resolve()
    if not parent.is_dir():
        raise Refusal("workspace parent directory does not exist")
    target = parent / workspace.name
    for p in protected:
        if _inside(target, p) or _inside(p, target):
            raise Refusal("workspace overlaps the source repository or a protected checkout")
    if _git_probe(parent, "--is-inside-work-tree") == "true" or _git_probe(parent, "--is-inside-git-dir") == "true":
        raise Refusal("workspace would be inside a Git checkout or Git directory")
    os.mkdir(target, 0o700)
    os.chmod(target, 0o700)
    st = os.lstat(target)
    if not stat.S_ISDIR(st.st_mode) or stat.S_IMODE(st.st_mode) != 0o700 or st.st_uid != os.getuid():
        raise Refusal("workspace is not a private directory owned by the current user")
    return target


def full_oid(value: str, what: str) -> str:
    if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", value or ""):
        raise Refusal(f"{what} must be a full lowercase object ID")
    return value


def _source_git(source: Path, *args, ok_codes=(0,)) -> subprocess.CompletedProcess:
    proc = subprocess.run(["git", "-C", str(source), *args], capture_output=True, env=git_env())
    if proc.returncode not in ok_codes:
        raise Refusal(f"source repository query ({args[0]}) failed with status {proc.returncode}")
    return proc


def source_ref_snapshot(source: Path) -> bytes:
    """Opaque snapshot of every source ref and HEAD; compared, never emitted.

    Any query error refuses (fail closed) instead of yielding an empty
    snapshot that would compare equal to another empty snapshot.
    """
    refs = _source_git(source, "for-each-ref", "--format=%(objectname) %(refname)").stdout
    # symbolic-ref -q exits 1 for a detached HEAD; anything else is an error.
    sym = _source_git(source, "symbolic-ref", "-q", "HEAD", ok_codes=(0, 1))
    head = _source_git(source, "rev-parse", "--verify", "HEAD^{commit}").stdout.strip()
    if not re.fullmatch(rb"[0-9a-f]{40}|[0-9a-f]{64}", head):
        raise Refusal("source HEAD did not resolve to a commit")
    return refs + b"\nHEAD " + sym.stdout.strip() + b" " + head + b"\n"


def write_private(path: Path, data: str) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(data)


# --------------------------------------------------------------------------
# Verification (independent of the rewriter's in-memory state)


def load_mapping(path: Path):
    rows = []
    lines = path.read_text(encoding="utf-8").splitlines()
    if not lines or lines[0] != "old\tnew\tstatus":
        raise Refusal("mapping file has an unexpected header")
    for line in lines[1:]:
        parts = line.split("\t")
        if len(parts) != 3:
            raise Refusal("mapping file has a malformed row")
        old, new, status = parts
        if (old != "-" and not OID_RE.fullmatch(old)) or not OID_RE.fullmatch(new):
            raise Refusal("mapping file has a malformed object ID")
        rows.append((old, new, status))
    return rows


def verify_candidate(repo: Repo, baseline: str, sanitized_tree: str, candidate: str, mapping_rows) -> dict:
    checks = []

    def ok(name):
        checks.append(name)

    old_commits = commit_order(repo, baseline)
    history_rows = [r for r in mapping_rows if r[2] in ("changed", "unchanged")]
    final_rows = [r for r in mapping_rows if r[2] == "final-sanitized-tree"]
    if len(history_rows) + len(final_rows) != len(mapping_rows):
        raise Refusal("mapping file has an unknown row status")
    mapping = {}
    for old, new, status in history_rows:
        if old in mapping:
            raise Refusal("mapping lists an old commit twice")
        mapping[old] = new
        if (status == "unchanged") != (old == new):
            raise Refusal("mapping status does not match the commit IDs")
    if set(mapping) != set(old_commits) or len(mapping) != len(old_commits):
        raise Refusal("mapping does not cover exactly the commits reachable from the baseline")
    ok(f"mapping covers all {len(old_commits)} baseline commits")

    rewritten_tip = mapping[baseline]
    new_commits = commit_order(repo, rewritten_tip)
    if sorted(new_commits) != sorted(mapping.values()) or len(set(mapping.values())) != len(mapping):
        raise Refusal("rewritten history is not a one-to-one image of the baseline history")
    if [mapping[c] for c in old_commits] != new_commits:
        raise Refusal("rewritten history ordering differs from the baseline ordering")
    ok("rewritten history is a one-to-one image with identical topological order")

    changed_blobs = 0
    for old in old_commits:
        new = mapping[old]
        old_raw = repo.read_typed(old, "commit")
        new_raw = repo.read_typed(new, "commit")
        old_tree, old_parents = commit_tree_parents(old_raw)
        new_tree, new_parents = commit_tree_parents(new_raw)
        if new_parents != [mapping[p] for p in old_parents]:
            raise Refusal(f"parents of {new} do not map from {old} in order")
        expected_raw = old_raw if old == new else rebuild_commit(old_raw, new_tree, new_parents)
        if new_raw != expected_raw:
            raise Refusal(f"commit {new} differs from {old} beyond tree and parents")
        if old_tree != new_tree:
            changed_blobs += verify_tree_change(repo, old_tree, new_tree)
    ok("parents, order, messages, author/committer and all other headers preserved byte-for-byte")
    ok(f"tree changes limited to {TARGET_PATH.decode()} comment removal ({changed_blobs} commit-path changes)")

    if final_rows:
        if len(final_rows) != 1 or final_rows[0][0] != "-":
            raise Refusal("mapping has an invalid final sanitized-tree row")
        final = final_rows[0][1]
        if candidate != final:
            raise Refusal("candidate tip is not the recorded final sanitized-tree commit")
        raw = repo.read_typed(final, "commit")
        tree, parents = commit_tree_parents(raw)
        if parents != [rewritten_tip]:
            raise Refusal("final sanitized-tree commit is not a single-parent child of the rewritten baseline")
        fields, _, _ = split_commit(raw)
        if [k for k, _ in fields] != [b"tree", b"parent", b"author", b"committer"]:
            raise Refusal("final sanitized-tree commit has unexpected headers")
        ok("final sanitized-tree commit is a single-parent child of the rewritten baseline")
    elif candidate != rewritten_tip:
        raise Refusal("candidate tip is not the rewritten baseline")

    tip_tree, _ = commit_tree_parents(repo.read_typed(candidate, "commit"))
    if tip_tree != sanitized_tree:
        raise Refusal(f"candidate tip tree {tip_tree} does not equal the sanitized tree {sanitized_tree}")
    ok("candidate tip tree equals the supplied sanitized tree")

    scan_reachable_for_signature(repo, candidate)
    ok("no SSH Git address in any blob or commit reachable from the candidate tip (narrow check, not a privacy scan)")
    return {"checks": checks}


def verify_tree_change(repo: Repo, old_tree: str, new_tree: str) -> int:
    out = repo.run("diff-tree", "-r", "-z", "--no-renames", "--raw", old_tree, new_tree)
    parts = out.split(b"\0")
    count = 0
    i = 0
    while i < len(parts) and parts[i]:
        meta = parts[i].lstrip(b":").split()
        path = parts[i + 1]
        i += 2
        old_mode, new_mode, old_blob, new_blob, status = meta
        if path != TARGET_PATH or status != b"M" or old_mode != new_mode or old_mode not in REGULAR_MODES:
            raise Refusal("tree change outside the narrow tray.cpp transformation")
        old_data = repo.read_typed(old_blob.decode(), "blob")
        new_data = repo.read_typed(new_blob.decode(), "blob")
        expected, info = transform_target(old_data)
        if info is None or expected != new_data:
            raise Refusal("tray.cpp change is not the expected comment removal")
        check_removal_shape(old_data, new_data)
        count += 1
    return count


def scan_reachable_for_signature(repo: Repo, tip: str) -> None:
    seen = set()
    for line in repo.run("rev-list", "--objects", tip).decode().splitlines():
        oid = line.split(" ", 1)[0]
        if oid in seen:
            continue
        seen.add(oid)
        kind, data = repo.read(oid)
        # Only the address form is checked here: prose that names a remote
        # setting without a value (for example a redacted report) is allowed
        # in the final sanitized tree.
        if kind in ("blob", "commit") and SSH_ADDRESS_RE.search(data):
            raise Refusal(f"{kind} {oid} reachable from the candidate contains an SSH Git address")


# --------------------------------------------------------------------------
# Commands


def cmd_rewrite(args) -> int:
    # Everything created by this process and its git children stays private.
    os.umask(0o077)
    baseline = full_oid(args.baseline, "--baseline")
    sanitized_commit = full_oid(args.sanitized_commit, "--sanitized-commit")
    sanitized_tree = full_oid(args.sanitized_tree, "--sanitized-tree")
    if len(baseline) != len(sanitized_commit) or len(baseline) != len(sanitized_tree):
        raise Refusal("object IDs use different hash lengths")
    final_meta = None
    if not args.no_final_commit:
        missing = [n for n in ("final_author", "final_date", "final_message_file") if getattr(args, n) is None]
        if missing:
            raise Refusal(
                "a final sanitized-tree commit needs --final-author, --final-date and "
                "--final-message-file (or pass --no-final-commit)"
            )
        committer = args.final_committer or args.final_author
        for ident in (args.final_author, committer):
            if not IDENT_RE.match(ident):
                raise Refusal("final identities must look like 'Name <email>'")
        if not GIT_DATE_RE.match(args.final_date):
            raise Refusal("--final-date must be '<unix-seconds> <+|-HHMM>'")
        try:
            message = Path(args.final_message_file).read_bytes()
        except OSError as exc:
            raise Refusal(f"final message file could not be read ({type(exc).__name__})") from None
        if not message.strip() or b"\0" in message:
            raise Refusal("final commit message is empty or binary")
        if not message.endswith(b"\n"):
            message += b"\n"
        final_meta = (args.final_author, committer, args.final_date, message)

    source = Path(args.source)
    if not source.is_dir():
        raise Refusal("source repository path does not exist")
    protected = source_locations(source) + [Path(p).resolve() for p in args.protect]
    before = source_ref_snapshot(source)

    workspace = create_workspace(Path(args.workspace), protected)
    evidence = workspace / "evidence"
    os.mkdir(evidence, 0o700)
    repo_dir = workspace / "repo.git"
    try:
        return _rewrite_in_workspace(
            source, before, repo_dir, evidence, baseline, sanitized_commit, sanitized_tree, final_meta
        )
    except BaseException as exc:
        reason = str(exc) if isinstance(exc, Refusal) else f"internal error ({type(exc).__name__})"
        reason = _discard_candidate(repo_dir, evidence, reason)
        write_private(evidence / "status", f"FAILED: {reason}\n")
        raise


def _discard_candidate(repo_dir: Path, evidence: Path, reason: str) -> str:
    """After a failure, leave no usable candidate: no candidate refs, no
    mapping or summary. The private recovery refs (refs/original/*) stay."""
    for name in ("status", "mapping.tsv", "summary.json"):
        try:
            os.unlink(evidence / name)
        except FileNotFoundError:
            pass
    if not (repo_dir / "HEAD").exists():
        return reason
    repo = Repo(repo_dir)
    for ref in (REF_CANDIDATE, REF_REWRITTEN):
        repo.run("update-ref", "-d", ref, check=False)
    if repo.run("for-each-ref", "--format=%(refname)", "refs/candidate/", check=False).strip():
        reason += "; a candidate ref could not be removed, delete this workspace"
    return reason


def _rewrite_in_workspace(source, before, repo_dir, evidence, baseline, sanitized_commit, sanitized_tree, final_meta):
    init = subprocess.run(
        ["git", "init", "-q", "--bare", f"--object-format={'sha1' if len(baseline) == 40 else 'sha256'}", str(repo_dir)],
        capture_output=True,
        env=git_env(),
    )
    if init.returncode != 0:
        raise Refusal(f"git init failed with status {init.returncode}")
    repo = Repo(repo_dir)
    try:
        return _rewrite_with_repo(
            repo, source, before, evidence, baseline, sanitized_commit, sanitized_tree, final_meta
        )
    finally:
        repo.close()


def _rewrite_with_repo(repo, source, before, evidence, baseline, sanitized_commit, sanitized_tree, final_meta):
    repo.hash_len = len(baseline) // 2
    repo.run("config", "core.sharedRepository", "0600")
    repo.run("config", "gc.auto", "0")
    repo.run(
        "fetch",
        "--no-tags",
        "--no-recurse-submodules",
        "--no-write-fetch-head",
        "--upload-pack=git -c uploadpack.allowAnySHA1InWant=true upload-pack",
        str(source.resolve()),
        f"+{baseline}:{REF_BASELINE}",
        f"+{sanitized_commit}:{REF_SANITIZED}",
    )
    if repo.run("rev-parse", "--is-shallow-repository").decode().strip() != "false":
        raise Refusal("fetched history is shallow")
    if repo.run("rev-parse", REF_BASELINE).decode().strip() != baseline:
        raise Refusal("fetched baseline does not match the requested commit")
    if repo.read(baseline)[0] != "commit" or repo.read(sanitized_commit)[0] != "commit":
        raise Refusal("baseline and sanitized inputs must be commits")
    actual_tree, _ = commit_tree_parents(repo.read_typed(sanitized_commit, "commit"))
    if actual_tree != sanitized_tree:
        raise Refusal(f"sanitized commit tree {actual_tree} does not match --sanitized-tree {sanitized_tree}")

    rewriter = Rewriter(repo)
    mapping: dict[str, str] = {}
    order = commit_order(repo, baseline)
    for old in order:
        raw = repo.read_typed(old, "commit")
        tree, parents = commit_tree_parents(raw)
        for p in parents:
            if p not in mapping:
                raise Refusal(f"parent {p} of {old} is not part of the fetched history")
        new_tree = rewriter.rewrite_tree(tree)
        new_parents = [mapping[p] for p in parents]
        if new_tree == tree and new_parents == parents:
            mapping[old] = old
        else:
            mapping[old] = repo.write("commit", rebuild_commit(raw, new_tree, new_parents))
    rewritten_tip = mapping[baseline]

    rewritten_tree, _ = commit_tree_parents(repo.read_typed(rewritten_tip, "commit"))
    final_commit = None
    if rewritten_tree == sanitized_tree:
        candidate = rewritten_tip
    elif final_meta is None:
        raise Refusal(
            f"rewritten baseline tree {rewritten_tree} does not equal the sanitized tree "
            f"{sanitized_tree} and --no-final-commit was given"
        )
    else:
        author, committer, date, message = final_meta
        raw = (
            f"tree {sanitized_tree}\nparent {rewritten_tip}\n"
            f"author {author} {date}\ncommitter {committer} {date}\n\n"
        ).encode() + message
        final_commit = repo.write("commit", raw)
        candidate = final_commit

    rows = [(old, mapping[old], "unchanged" if old == mapping[old] else "changed") for old in order]
    if final_commit:
        rows.append(("-", final_commit, "final-sanitized-tree"))

    # Every check runs before any candidate ref or success evidence exists.
    result = verify_candidate(repo, baseline, sanitized_tree, candidate, rows)
    repo.run("fsck", "--strict", "--no-dangling", "--no-progress")
    repo.run("fsck", "--strict", "--no-dangling", "--no-progress", candidate, rewritten_tip)
    result["checks"].append("git fsck --strict passed for the workspace repository and the candidate")

    after = source_ref_snapshot(source)
    if after != before:
        raise Refusal("source repository refs or HEAD changed during the run; discard this workspace")
    result["checks"].append("source repository refs and HEAD unchanged during the run")

    changed = sum(1 for r in rows if r[2] == "changed")
    summary = {
        "tool": "tools/privacy-history/rewrite_history.py",
        "tool_version": TOOL_VERSION,
        "inputs": {
            "baseline_commit": baseline,
            "sanitized_commit": sanitized_commit,
            "sanitized_tree": sanitized_tree,
            "final_commit_requested": final_meta is not None,
        },
        "history": {
            "baseline_commits": len(order),
            "changed": changed,
            "unchanged": len(order) - changed,
            "rewritten_baseline": rewritten_tip,
            "merge_commits": sum(
                1 for old in order if len(commit_tree_parents(repo.read_typed(old, "commit"))[1]) > 1
            ),
        },
        "rewritten_blobs": sorted(rewriter.blob_changes.values(), key=lambda b: b["old_blob"]),
        "final_sanitized_tree_commit": final_commit,
        "candidate_tip": candidate,
        "candidate_tip_tree": sanitized_tree,
        "workspace_refs": {
            REF_BASELINE: baseline,
            REF_SANITIZED: sanitized_commit,
            REF_REWRITTEN: rewritten_tip,
            REF_CANDIDATE: candidate,
        },
        "verification": result["checks"],
        "boundary": BOUNDARY,
    }
    mapping_text = "old\tnew\tstatus\n" + "".join(f"{a}\t{b}\t{c}\n" for a, b, c in rows)
    write_private(evidence / "mapping.tsv", mapping_text)
    write_private(evidence / "summary.json", json.dumps(summary, indent=2, sort_keys=True) + "\n")

    # Expose the candidate only now, atomically, and confirm the result.
    repo.run(
        "update-ref",
        "--stdin",
        input_bytes=(
            f"start\ncreate {REF_REWRITTEN} {rewritten_tip}\ncreate {REF_CANDIDATE} {candidate}\nprepare\ncommit\n"
        ).encode(),
    )
    if repo.run("rev-parse", "--verify", REF_CANDIDATE).decode().strip() != candidate:
        raise Refusal("candidate ref does not hold the verified candidate")
    write_private(evidence / "status", "OK\n")
    print(json.dumps({k: summary[k] for k in ("candidate_tip", "final_sanitized_tree_commit", "history")}, sort_keys=True))
    return 0


def cmd_verify(args) -> int:
    workspace = Path(args.workspace)
    repo_dir = workspace / "repo.git"
    if not repo_dir.is_dir():
        raise Refusal("workspace has no repo.git")
    baseline = full_oid(args.baseline, "--baseline")
    sanitized_tree = full_oid(args.sanitized_tree, "--sanitized-tree")
    candidate = full_oid(args.candidate, "--candidate")
    repo = Repo(repo_dir)
    repo.hash_len = len(baseline) // 2
    try:
        rows = load_mapping(workspace / "evidence" / "mapping.tsv")
        result = verify_candidate(repo, baseline, sanitized_tree, candidate, rows)
    finally:
        repo.close()
    for line in result["checks"]:
        print(f"ok: {line}")
    print(f"note: {BOUNDARY}")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    rw = sub.add_parser("rewrite", help="create a candidate in a fresh workspace")
    rw.add_argument("--source", required=True, help="source repository (read only)")
    rw.add_argument("--baseline", required=True, help="full ID of the frozen baseline commit")
    rw.add_argument("--sanitized-commit", required=True, help="full ID of a source commit holding the sanitized tree")
    rw.add_argument("--sanitized-tree", required=True, help="full ID of the expected sanitized tree")
    rw.add_argument("--workspace", required=True, help="new directory to create (must not exist)")
    rw.add_argument("--protect", action="append", default=[], help="extra checkout path the workspace must avoid")
    rw.add_argument("--no-final-commit", action="store_true", help="require the rewritten baseline tree to equal the sanitized tree")
    rw.add_argument("--final-author", help="'Name <email>' for the final sanitized-tree commit")
    rw.add_argument("--final-committer", help="defaults to --final-author")
    rw.add_argument("--final-date", help="'<unix-seconds> <+|-HHMM>' for the final commit")
    rw.add_argument("--final-message-file", help="message file for the final commit")
    rw.set_defaults(func=cmd_rewrite)

    vf = sub.add_parser("verify", help="re-verify a workspace candidate")
    vf.add_argument("--workspace", required=True)
    vf.add_argument("--baseline", required=True)
    vf.add_argument("--sanitized-tree", required=True)
    vf.add_argument("--candidate", required=True)
    vf.set_defaults(func=cmd_verify)

    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except Refusal as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 3
    except Exception as exc:  # noqa: BLE001 - redact paths and raw details
        print(f"refused: internal error ({type(exc).__name__})", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
