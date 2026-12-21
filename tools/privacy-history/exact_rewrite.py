#!/usr/bin/env python3
"""Exact, repeatable recipe for the Sumshade public-main replacement candidate.

This is the entry point a QA/check executor invokes. It binds the run to an
explicit sanitized commit and tree, checks the public main tip read-only,
runs the project's own ``rewrite_history.py`` (taken from the sanitized tree)
in a fresh private workspace, re-verifies the result independently and runs
the project's privacy scanner (also taken from the sanitized tree) over all
history reachable from the replacement tip.

It never pushes, never configures a remote, never writes to the source
repository, a governing worktree or any remote, and never prints raw remote
responses or private values. See README.md ("Exact rewrite recipe").

Subcommands:
  handoff   build the usable candidate in a deterministic private directory
            and keep it, with redacted evidence and an untracked cutover brief
  scratch   the same checks in a throwaway private directory that is removed
            afterwards (repeatable verification)
  recheck   read-only: repeat the public-main and protection observation and
            compare it with the recorded comparison value (before a cutover)
  cleanup   remove a handoff directory after positively identifying it

Exit status: 0 ready, 2 usage error, 3 stop (refusal, drift or failed check).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import secrets
import shutil
import stat
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

RECIPE_VERSION = 1
RECIPE_PATH = "tools/privacy-history/exact_rewrite.py"
TOOL_PATH = "tools/privacy-history/rewrite_history.py"
SCANNER_PATH = "scripts/privacy_scan.py"
TARGET_PATH = "app/tray/tray.cpp"

# Public main tip observed by the redacted audit (docs/privacy-exposure.md,
# section 1) and the expected shape of the history reachable from it.
EXPECTED_PUBLIC_MAIN = "477ef8947b5c099fc77f2e70efc0a96031575fdd"
EXPECTED_BASELINE_COMMITS = 90
EXPECTED_NOREPLY_COMMITS = 46
EXPECTED_TRAY_REMOVALS = 4

# Final sanitized-tree commit: the established non-personal integration
# identity, a fixed neutral message, and a deterministic date (the committer
# date of the explicit sanitized commit).
FINAL_IDENTITY = "Waywr <waywr@localhost>"
FINAL_MESSAGE = b"Sanitize tracked files for public release\n"

MARKER = ".sumshade-exact-rewrite"
HANDOFF_DIRNAME = "sumshade-privacy-history"

OID_RE = re.compile(r"[0-9a-f]{40}")
OID_HEX256_RE = re.compile(r"[0-9a-f]{64}")
# Canonical public endpoint shape (the HTTPS repositoryUrl in tray.cpp).
CANONICAL_URL_RE = re.compile(r"https:/{2}github[.]com/([A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)/sumshade")
ANCHOR_RE = re.compile(
    rb'^[ \t]*constexpr[ \t]+auto[ \t]+repositoryUrl[ \t]*=[ \t]*"(https://[^"\s]+)"[ \t]*;[ \t]*$'
)
LINE_COMMENT_RE = re.compile(rb"^[ \t]*//")
# Independent of rewrite_history.py: an scp-style or ssh-scheme address. The
# pattern is written so that this file holds no address-shaped text itself.
ADDRESS_RE = re.compile(rb"ssh:/{2}\S+|[\w.-]+@[\w.-]+\.[A-Za-z]{2,}:[\w.~-][\w.~/-]*")
NOREPLY_RE = re.compile(rb"<[0-9]+\+[A-Za-z0-9-]+@users\.noreply\.github\.com>")
IDENT_LINE_RE = re.compile(rb"^(author|committer) (.*) ([0-9]+ [+-][0-9]{4})$")


class Stop(Exception):
    """A redacted stop condition; the message carries no private value."""


def log(msg: str) -> None:
    print(f"exact-rewrite: {msg}", flush=True)


# --------------------------------------------------------------------------
# Git helpers


def git_env(extra: dict | None = None) -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(
        {
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_NO_REPLACE_OBJECTS": "1",
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_ASKPASS": "true",
            "SSH_ASKPASS": "true",
            "LC_ALL": "C",
        }
    )
    env.update(extra or {})
    return env


def git(where: list[str], *args, ok=(0,), timeout=None, what=None, input_bytes=None) -> bytes:
    try:
        proc = subprocess.run(
            ["git", *where, *args], capture_output=True, env=git_env(), timeout=timeout,
            input=input_bytes if input_bytes is not None else b"",
        )
    except subprocess.TimeoutExpired:
        raise Stop(f"git {what or args[0]} timed out") from None
    if proc.returncode not in ok:
        # stderr may name paths or URLs; only the subcommand and status.
        raise Stop(f"git {what or args[0]} failed with status {proc.returncode}")
    return proc.stdout


def src(source: Path, *args, **kw) -> bytes:
    return git(["-C", str(source)], *args, **kw)


def ws(repo: Path, *args, **kw) -> bytes:
    return git([f"--git-dir={repo}"], *args, **kw)


def full_oid(value: str, what: str) -> str:
    if not OID_RE.fullmatch(value or ""):
        raise Stop(f"{what} must be a full lowercase 40-hex object ID")
    return value


# --------------------------------------------------------------------------
# Paths and protection


def _probe(path: Path, *args) -> str | None:
    proc = subprocess.run(["git", "-C", str(path), "rev-parse", *args], capture_output=True, env=git_env())
    return proc.stdout.decode().strip() if proc.returncode == 0 and proc.stdout.strip() else None


def default_source(here: Path) -> Path:
    common = _probe(here, "--path-format=absolute", "--git-common-dir")
    if not common:
        raise Stop("the recipe is not inside a Git checkout; pass --source")
    common_path = Path(common).resolve()
    if common_path.name == ".git":
        return common_path.parent
    return common_path


def worktree_paths(repo: Path) -> list[Path]:
    out = subprocess.run(
        ["git", "-C", str(repo), "worktree", "list", "--porcelain", "-z"], capture_output=True, env=git_env()
    )
    if out.returncode != 0:
        return []
    paths = []
    for field in out.stdout.split(b"\0"):
        if field.startswith(b"worktree "):
            paths.append(Path(os.fsdecode(field[len(b"worktree "):])).resolve())
    return paths


def protected_paths(source: Path, here: Path, extra: list[str]) -> list[Path]:
    paths = [source.resolve()]
    for repo in (source, here):
        for arg in ("--show-toplevel", "--absolute-git-dir", "--git-common-dir"):
            value = _probe(repo, "--path-format=absolute", arg)
            if value:
                paths.append(Path(value).resolve())
        paths += worktree_paths(repo)
    paths += [Path(p).resolve() for p in extra]
    unique = []
    for p in paths:
        if p not in unique:
            unique.append(p)
    return unique


def _inside(child: Path, parent: Path) -> bool:
    return child == parent or parent in child.parents


def check_outside(path: Path, protected: list[Path]) -> None:
    for p in protected:
        if _inside(path, p) or _inside(p, path):
            raise Stop("run directory overlaps the source repository or a protected checkout")
    probe = path
    while not probe.exists():
        probe = probe.parent
    if _probe(probe, "--is-inside-work-tree") == "true" or _probe(probe, "--is-inside-git-dir") == "true":
        raise Stop("run directory would be inside a Git checkout or Git directory")


def make_private_dir(path: Path) -> None:
    os.mkdir(path, 0o700)
    os.chmod(path, 0o700)
    st = os.lstat(path)
    if not stat.S_ISDIR(st.st_mode) or stat.S_IMODE(st.st_mode) != 0o700 or st.st_uid != os.getuid():
        raise Stop("run directory is not a private directory owned by the current user")


def write_private(path: Path, data: bytes | str) -> None:
    if isinstance(data, str):
        data = data.encode()
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)


def state_snapshot(source: Path) -> str:
    """Opaque digest of every source ref, HEAD and worktree HEAD/branch."""
    digest = hashlib.sha256()
    digest.update(src(source, "for-each-ref", "--format=%(objectname) %(refname)"))
    digest.update(src(source, "symbolic-ref", "-q", "HEAD", ok=(0, 1)))
    digest.update(src(source, "rev-parse", "--verify", "HEAD^{commit}", what="rev-parse HEAD"))
    digest.update(src(source, "worktree", "list", "--porcelain", "-z"))
    return digest.hexdigest()


# --------------------------------------------------------------------------
# Public remote observation (read only)


def isolated_git_env(context: Path, extra: dict | None = None) -> dict:
    """A minimal environment for Git outside every repository and config.

    Only PATH, locale and TLS trust locations are inherited. No GIT_*
    variable, proxy, credential or askpass setting reaches Git; HOME and
    XDG_CONFIG_HOME point at the empty context directory; system and global
    config are disabled; repository discovery cannot leave the context.
    """
    env = {"PATH": os.environ.get("PATH", os.defpath), "LC_ALL": "C", "LANG": "C"}
    for key in ("SSL_CERT_FILE", "SSL_CERT_DIR"):
        if os.environ.get(key):
            env[key] = os.environ[key]
    env.update(
        {
            "HOME": str(context),
            "XDG_CONFIG_HOME": str(context),
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CEILING_DIRECTORIES": str(context.parent),
            "GIT_NO_REPLACE_OBJECTS": "1",
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_OPTIONAL_LOCKS": "0",
        }
    )
    env.update(extra or {})
    return env


# Paths below os.devnull can never exist, so Git and curl treat them as absent.
NO_PATH = os.path.join(os.devnull, "sumshade-no-such-path")


def preflight_env() -> dict:
    """Isolated Git environment for the remote probe that needs no directory."""
    env = isolated_git_env(Path(NO_PATH))
    env.update({"GIT_DIR": NO_PATH, "GIT_CEILING_DIRECTORIES": "/", "TMPDIR": NO_PATH})
    return env


def public_main_tip(url: str, synthetic: bool) -> str:
    """Anonymous, read-only ls-remote of refs/heads/main.

    Creates no directory or file anywhere (in particular nothing under
    TMPDIR, which may point into a checkout). Git runs outside every
    repository, with no inherited Git config, environment or credentials,
    and with transport limited to HTTPS for the verified canonical endpoint
    (or the local file transport for a synthetic test remote).
    """
    if synthetic:
        if not os.path.isabs(url) or not os.path.isdir(url):
            raise Stop("synthetic remote must be an existing absolute directory")
        transport = ["-c", "protocol.file.allow=always"]
    else:
        if not CANONICAL_URL_RE.fullmatch(url):
            raise Stop("refusing a preflight endpoint other than the canonical public HTTPS form")
        transport = ["-c", "protocol.https.allow=always", "-c", "http.followRedirects=false"]
    # No directory or file is created for the probe: Git runs from "/" with
    # an explicit, impossible GIT_DIR (so it neither discovers nor opens any
    # repository, whatever the cwd, TMPDIR or enclosing checkout), and HOME
    # and XDG_CONFIG_HOME point below os.devnull (so no user config, netrc
    # or credential file can be read).
    env = preflight_env()
    probe = subprocess.run(
        ["git", "rev-parse", "--git-dir"], capture_output=True, stdin=subprocess.DEVNULL, cwd="/", env=env,
    )
    if probe.returncode == 0:
        raise Stop("preflight context resolves to a Git repository")
    try:
        proc = subprocess.run(
            ["git", "-c", "protocol.allow=never", *transport, "-c", "credential.helper=", "-c", "core.askPass=",
             "ls-remote", "--refs", "--", url, "refs/heads/main"],
            capture_output=True, stdin=subprocess.DEVNULL, cwd="/", env=env, timeout=120,
        )
    except subprocess.TimeoutExpired:
        raise Stop("git ls-remote (read-only public main preflight) timed out") from None
    if proc.returncode != 0:
        raise Stop(f"git ls-remote (read-only public main preflight) failed with status {proc.returncode}")
    out = proc.stdout
    lines = [line for line in out.decode("ascii", "replace").splitlines() if line.strip()]
    if len(lines) != 1:
        raise Stop(f"public main preflight returned {len(lines)} matching refs instead of 1")
    oid, _, ref = lines[0].partition("\t")
    if ref != "refs/heads/main" or not OID_RE.fullmatch(oid):
        raise Stop("public main preflight returned an unrecognised answer")
    return oid


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):  # noqa: D401 - refuse every redirect
        return None


def _api_get(url: str):
    if not url.startswith("https://api.github.com/repos/"):
        raise ValueError("unexpected API endpoint")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "sumshade-exact-rewrite-preflight",
            "X-GitHub-Api-Version": "2022-11-28",
        },
        method="GET",
    )
    with opener.open(req, timeout=30) as resp:
        if resp.status != 200:
            raise ValueError("unexpected status")
        return json.loads(resp.read(1_000_000))


RULES_PAGE = 100
RULE_TYPE_RE = re.compile(r"[a-z][a-z0-9_]{0,63}")
RULE_KEYS = ("type", "parameters", "ruleset_id", "ruleset_source_type", "ruleset_source")


def _canonical(value) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def observe_protection(owner: str | None, getter=None) -> dict:
    """Anonymous, read-only observation of the protection visible for main.

    Raw bodies are never kept or printed. What is kept: the protected flag,
    how much of the classic protection is visible, the number and sorted
    types of the effective ruleset rules, whether the observation is
    complete, and ``comparison_sha256`` -- a digest over the canonical form
    of every visible effective rule and the visible classic protection
    summary. The digest is what a later read must reproduce exactly; the
    boolean and the count alone never prove "unchanged". Anything
    unreadable, malformed or possibly truncated leaves the observation
    incomplete and the digest "unknown".
    """
    getter = getter or _api_get
    result = {
        "branch_protected": "unknown",
        "classic_protection": "unknown",
        "ruleset_rules": "unknown",
        "ruleset_rule_types": "unknown",
        "observation": "incomplete",
        "comparison_sha256": "unknown",
        "source": "anonymous GitHub REST GET",
    }
    if owner is None:
        result["source"] = "not observed (synthetic remote)"
        return result
    base = f"https://api.github.com/repos/{owner}/sumshade"
    classic = rules = None
    try:
        body = getter(base + "/branches/main")
        if isinstance(body, dict) and isinstance(body.get("protected"), bool):
            result["branch_protected"] = body["protected"]
            summary = body.get("protection")
            if not body["protected"]:
                # A visible summary that contradicts "not protected" is not trusted.
                if summary is None or (isinstance(summary, dict) and summary.get("enabled") in (None, False)):
                    classic = {"protected": False, "protection": summary}
                    result["classic_protection"] = "not protected"
            elif isinstance(summary, dict) and summary.get("enabled") is True:
                # Only the public summary is visible anonymously; the details
                # behind it (force-push, admin enforcement, ...) are not.
                classic = {"protected": True, "protection": summary}
                result["classic_protection"] = "protected (public summary only; details not visible)"
    except Exception:  # noqa: BLE001 - unreadable means unknown, never a guess
        pass
    try:
        body = getter(base + f"/rules/branches/main?per_page={RULES_PAGE}")
        if (isinstance(body, list) and len(body) < RULES_PAGE and all(
                isinstance(r, dict) and isinstance(r.get("type"), str) and RULE_TYPE_RE.fullmatch(r["type"])
                for r in body)):
            rules = sorted((_canonical({k: r.get(k) for k in RULE_KEYS}) for r in body))
            result["ruleset_rules"] = len(body)
            result["ruleset_rule_types"] = sorted({r["type"] for r in body})
    except Exception:  # noqa: BLE001
        pass
    if classic is not None and rules is not None:
        result["observation"] = "complete"
        digest = hashlib.sha256(b"sumshade-protection-v1\0" + _canonical(classic) + b"\0" + b"\n".join(rules))
        result["comparison_sha256"] = digest.hexdigest()
    return result


FRESH_READ_STOP = (
    "a fresh read-only read of public main, branch protection and rulesets is required immediately before "
    "any approved cutover (exact_rewrite.py recheck); stop if main is not the expected tip, if the "
    "observation is unreadable or incomplete, if its comparison value differs from the one recorded here, "
    "or if any protection or rule could prevent the update"
)


def protection_stop_conditions(protection: dict) -> list[str]:
    """Stop conditions that follow from this observation (beyond FRESH_READ_STOP)."""
    stops = []
    if protection["branch_protected"] == "unknown":
        stops.append("branch protection on main is unknown: observe it read-only before any cutover")
    elif protection["branch_protected"]:
        stops.append("main is protected and its details are not visible read-only: a forced update may be "
                     "rejected and this record cannot show the settings unchanged")
    elif protection.get("classic_protection") == "unknown":
        stops.append("classic protection details for main are unknown or inconsistent")
    if protection["ruleset_rules"] == "unknown":
        stops.append("rulesets applying to main are unknown: observe them read-only before any cutover")
    elif protection["ruleset_rules"]:
        stops.append("rulesets apply to main: a forced update may be rejected")
    if protection.get("observation") != "complete" or not OID_HEX256_RE.fullmatch(
            str(protection.get("comparison_sha256"))):
        stops.append("the protection observation is incomplete: there is no comparison value to repeat")
    return stops


def cutover_stop_conditions(protection: dict) -> list[str]:
    return [FRESH_READ_STOP, *protection_stop_conditions(protection)]


def compare_protection(recorded: str, fresh: dict) -> list[str]:
    """Stops for a fresh observation against a recorded comparison value."""
    stops = protection_stop_conditions(fresh)
    if not OID_HEX256_RE.fullmatch(recorded):
        stops.append("no valid recorded protection comparison value")
    elif fresh.get("comparison_sha256") != recorded:
        stops.append("visible protection or rules differ from the recorded observation")
    return stops


# --------------------------------------------------------------------------
# Retention inventory bound to the audit (docs/privacy-exposure.md, 3.3/6)

AUDIT_DOC = "docs/privacy-exposure.md"
AUDIT_RUNS = ("49819181866", "49910024648", "50072095235", "50083522333", "50719293522", "50739033954")
AUDIT_ARTIFACT = {"id": "17410754217", "run": "50739033954", "expires": "2026-12-24T05:57:23Z"}
ISO_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")


def audit_binding(source: Path, sanitized_commit: str, synthetic: bool) -> str:
    """The recorded handles must be the ones in the audit at the sanitized commit."""
    try:
        doc = blob_at(source, sanitized_commit, AUDIT_DOC).decode("utf-8", "replace")
    except Stop:
        if synthetic:
            return "not bound (synthetic run; no audit document)"
        raise Stop(f"{AUDIT_DOC} is missing from the sanitized tree") from None
    needles = [*AUDIT_RUNS, AUDIT_ARTIFACT["id"], AUDIT_ARTIFACT["expires"], EXPECTED_PUBLIC_MAIN]
    missing = sum(1 for n in needles if n not in doc)
    if missing:
        if synthetic:
            return "not bound (synthetic run)"
        raise Stop(f"{missing} recorded retention handle(s) are not in {AUDIT_DOC} at the sanitized commit")
    return f"bound to {AUDIT_DOC} at the sanitized commit"


def _mapping_status(oid: str, history: dict) -> str:
    if oid not in history:
        return "not in the baseline history"
    status, new = history[oid]
    return f"changed -> {new}" if status == "changed" else "unchanged (same ID in the candidate)"


def retention_inventory(owner: str | None, history: dict, binding: str, getter=None) -> dict:
    """Anonymous read-only metadata for the audit's recorded runs and artifact.

    ``history`` maps every baseline commit to (status, new ID). Only the
    head commit ID, artifact expiry/expired flag and run association are
    kept. Anything unreadable or malformed is "unverified", never guessed,
    and no token is requested.
    """
    getter = getter or _api_get
    unverified = "unverified (synthetic remote; not observed)" if owner is None else "unverified (unreadable)"
    inv = {"binding": binding, "runs": [], "artifact": {}}
    base = f"https://api.github.com/repos/{owner}/sumshade" if owner else None
    for run_id in AUDIT_RUNS:
        entry = {"run": run_id, "head": unverified, "mapping": unverified}
        if base:
            try:
                body = getter(f"{base}/actions/runs/{run_id}")
                head = body.get("head_sha") if isinstance(body, dict) else None
                if str(body.get("id")) == run_id and isinstance(head, str) and OID_RE.fullmatch(head):
                    entry["head"] = head
                    entry["mapping"] = _mapping_status(head, history)
            except Exception:  # noqa: BLE001 - unreadable stays unverified
                pass
        inv["runs"].append(entry)
    art = {
        "artifact": AUDIT_ARTIFACT["id"],
        "recorded_run": AUDIT_ARTIFACT["run"],
        "recorded_expiry": AUDIT_ARTIFACT["expires"],
        "observed_expiry": unverified,
        "expired": unverified,
        "run_association": unverified,
        "head": unverified,
        "mapping": unverified,
    }
    if base:
        try:
            body = getter(f"{base}/actions/artifacts/{AUDIT_ARTIFACT['id']}")
            if isinstance(body, dict) and str(body.get("id")) == AUDIT_ARTIFACT["id"]:
                if isinstance(body.get("expires_at"), str) and ISO_RE.fullmatch(body["expires_at"]):
                    art["observed_expiry"] = body["expires_at"]
                if isinstance(body.get("expired"), bool):
                    art["expired"] = body["expired"]
                wr = body.get("workflow_run")
                if isinstance(wr, dict) and wr.get("id") is not None:
                    art["run_association"] = (
                        f"verified (run {AUDIT_ARTIFACT['run']})" if str(wr.get("id")) == AUDIT_ARTIFACT["run"]
                        else "differs from the audit"
                    )
                    head = wr.get("head_sha")
                    if isinstance(head, str) and OID_RE.fullmatch(head):
                        art["head"] = head
                        art["mapping"] = _mapping_status(head, history)
        except Exception:  # noqa: BLE001
            pass
    inv["artifact"] = art
    return inv


# --------------------------------------------------------------------------
# Inputs bound to the sanitized commit


def blob_at(source: Path, commit: str, path: str) -> bytes:
    return src(source, "cat-file", "blob", f"{commit}:{path}", what=f"cat-file ({path})")


def anchor_url(data: bytes) -> str:
    urls = [m.group(1) for line in data.splitlines() if (m := ANCHOR_RE.match(line.rstrip(b"\r")))]
    if len(urls) != 1:
        raise Stop(f"{TARGET_PATH} must hold exactly one HTTPS repositoryUrl anchor (found {len(urls)})")
    return urls[0].decode()


def commit_date(raw: bytes) -> str:
    head = raw.partition(b"\n\n")[0]
    for line in head.split(b"\n"):
        m = IDENT_LINE_RE.match(line)
        if m and m.group(1) == b"committer":
            return m.group(3).decode()
    raise Stop("sanitized commit has no parsable committer date")


def split_commit(raw: bytes):
    head, _, message = raw.partition(b"\n\n")
    lines = head.split(b"\n")
    tree = lines[0].split(b" ", 1)[1].decode()
    parents = [line.split(b" ", 1)[1].decode() for line in lines if line.startswith(b"parent ")]
    idents = {}
    for line in lines:
        m = IDENT_LINE_RE.match(line)
        if m:
            idents[m.group(1).decode()] = line
    return tree, parents, idents, message, lines


# --------------------------------------------------------------------------
# Independent checks over the workspace repository


class Objects:
    def __init__(self, repo: Path):
        self.proc = subprocess.Popen(
            ["git", f"--git-dir={repo}", "cat-file", "--batch"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=git_env(),
        )

    def read(self, oid: str) -> tuple[str, bytes]:
        self.proc.stdin.write(oid.encode() + b"\n")
        self.proc.stdin.flush()
        header = self.proc.stdout.readline().split()
        if len(header) != 3:
            raise Stop(f"object {oid} is missing from the workspace")
        data = self.proc.stdout.read(int(header[2]))
        self.proc.stdout.read(1)
        return header[1].decode(), data

    def close(self):
        self.proc.stdin.close()
        self.proc.wait()
        self.proc.stdout.close()


def tray_entry(repo: Path, commit: str) -> tuple[str, str] | None:
    out = ws(repo, "ls-tree", "-z", commit, "--", TARGET_PATH).rstrip(b"\0")
    if not out:
        return None
    meta, _, _ = out.partition(b"\t")
    mode, _, oid = meta.decode().split()
    return mode, oid


def check_removal(old: bytes, new: bytes, canonical: str) -> int:
    a = old.splitlines(keepends=True)
    b = new.splitlines(keepends=True)
    removed = len(a) - len(b)
    if removed <= 0:
        raise Stop("a changed tray.cpp version did not lose lines")
    i = 0
    while i < len(b) and a[i] == b[i]:
        i += 1
    if a[i + removed:] != b[i:]:
        raise Stop("a changed tray.cpp version differs by more than one removed block")
    block = b"".join(a[i:i + removed])
    if not all(LINE_COMMENT_RE.match(line) for line in a[i:i + removed]):
        raise Stop("a removed tray.cpp block holds non-comment lines")
    if not ADDRESS_RE.search(block):
        raise Stop("a removed tray.cpp block does not hold the SSH address comment")
    if i >= len(b) or anchor_url(b[i].rstrip(b"\r\n")) != canonical:
        raise Stop("a removed tray.cpp block does not directly precede the canonical HTTPS anchor")
    if anchor_url(old) != canonical or anchor_url(new) != canonical:
        raise Stop("the canonical HTTPS reference changed in a rewritten tray.cpp version")
    if ADDRESS_RE.search(new):
        raise Stop("a rewritten tray.cpp version still holds an SSH address")
    return removed


def independent_checks(repo: Path, inputs: dict, summary: dict, mapping_rows: list, expect: dict) -> dict:
    baseline = inputs["baseline"]
    sanitized_commit = inputs["sanitized_commit"]
    sanitized_tree = inputs["sanitized_tree"]
    canonical = inputs["canonical_url"]
    facts: dict = {}
    checks: list[str] = []

    candidate = ws(repo, "rev-parse", "--verify", "refs/candidate/tip^{commit}", what="rev-parse candidate").decode().strip()
    if candidate != summary["candidate_tip"]:
        raise Stop("workspace candidate ref differs from the tool summary")
    if ws(repo, "rev-parse", f"{candidate}^{{tree}}").decode().strip() != sanitized_tree:
        raise Stop("candidate tip tree differs from the explicit sanitized tree")
    checks.append("candidate tip tree equals the explicit sanitized tree")

    ws(repo, "fsck", "--strict", "--full", "--no-dangling", "--no-progress", what="fsck --strict --full")
    ws(repo, "fsck", "--strict", "--full", "--no-dangling", "--no-progress", candidate, baseline,
       what="fsck --strict --full (candidate and baseline)")
    checks.append("git fsck --strict --full passed (workspace, candidate, baseline)")

    old_order = ws(repo, "rev-list", "--topo-order", "--reverse", baseline).decode().split()
    if len(old_order) != expect["commits"]:
        raise Stop(f"baseline history has {len(old_order)} commits, expected {expect['commits']}")
    history = [r for r in mapping_rows if r[2] in ("changed", "unchanged")]
    finals = [r for r in mapping_rows if r[2] == "final-sanitized-tree"]
    if len(history) + len(finals) != len(mapping_rows) or len(finals) != 1 or finals[0][0] != "-":
        raise Stop("mapping must list every baseline commit plus exactly one final sanitized-tree commit")
    mapping = {old: new for old, new, _ in history}
    if len(mapping) != len(history) or set(mapping) != set(old_order):
        raise Stop("mapping is not exactly the baseline commits")
    if len(set(mapping.values())) != len(mapping):
        raise Stop("mapping is not one-to-one")
    final = finals[0][1]
    if final != candidate or summary.get("final_sanitized_tree_commit") != final:
        raise Stop("candidate tip is not the recorded final sanitized-tree commit")
    checks.append(f"mapping is one-to-one over all {len(old_order)} baseline commits")

    # Expected changed set, computed independently from baseline content.
    objs = Objects(repo)
    try:
        target_blobs = set()
        expected_changed = set()
        noreply_old = noreply_new = 0
        signed_changed = 0
        for old in old_order:
            raw = objs.read(old)[1]
            _, parents, idents, _, lines = split_commit(raw)
            entry = tray_entry(repo, old)
            hit = False
            if entry:
                data = objs.read(entry[1])[1]
                if ADDRESS_RE.search(data):
                    if entry[0] not in ("100644", "100755"):
                        raise Stop("tray.cpp with an SSH address is not a regular file")
                    target_blobs.add(entry[1])
                    hit = True
            if hit or any(p in expected_changed for p in parents):
                expected_changed.add(old)
                if any(line.startswith(b"gpgsig") or line.startswith(b"mergetag") for line in lines):
                    signed_changed += 1
            if NOREPLY_RE.search(idents.get("author", b"")):
                noreply_old += 1
        actual_changed = {old for old, new, status in history if status == "changed"}
        for old, new, status in history:
            if (status == "unchanged") != (old == new):
                raise Stop("mapping status does not match the commit IDs")
        if actual_changed != expected_changed:
            raise Stop(
                f"changed baseline IDs ({len(actual_changed)}) differ from the independently "
                f"expected set ({len(expected_changed)})"
            )
        checks.append(f"changed baseline IDs match the independent expectation ({len(actual_changed)})")
        if len(target_blobs) != expect["removals"]:
            raise Stop(f"baseline holds {len(target_blobs)} tray.cpp versions with the comment, expected {expect['removals']}")

        # Topology, attribution and messages for every mapped pair.
        pairs = set()
        merges = 0
        for old in old_order:
            new = mapping[old]
            o_tree, o_par, o_id, o_msg, _ = split_commit(objs.read(old)[1])
            n_tree, n_par, n_id, n_msg, _ = split_commit(objs.read(new)[1])
            if n_par != [mapping[p] for p in o_par]:
                raise Stop(f"parents of {new} are not the mapped parents of {old}")
            if o_id != n_id or o_msg != n_msg:
                raise Stop(f"attribution or message of {new} differs from {old}")
            merges += len(o_par) > 1
            if NOREPLY_RE.search(n_id.get("author", b"")):
                noreply_new += 1
            if o_tree != n_tree:
                diff = ws(repo, "diff-tree", "-r", "-z", "--no-renames", "--raw", o_tree, n_tree).split(b"\0")
                entries = [d for d in diff if d]
                if len(entries) != 2 or entries[1].decode("utf-8", "replace") != TARGET_PATH:
                    raise Stop("a rewritten commit changes more than tray.cpp")
                om, nm, ob, nb, st = entries[0].lstrip(b":").decode().split()
                if om != nm or st != "M" or ob not in target_blobs:
                    raise Stop("a rewritten tray.cpp change is not one of the intended removals")
                pairs.add((ob, nb))
        if noreply_old != expect["noreply"] or noreply_new != noreply_old:
            raise Stop(
                f"noreply-attributed commits: baseline {noreply_old}, candidate {noreply_new}, expected {expect['noreply']}"
            )
        checks.append(f"topology, attribution and messages preserved; {noreply_new} noreply-attributed commits kept")
        if {ob for ob, _ in pairs} != target_blobs or len(pairs) != expect["removals"]:
            raise Stop(f"{len(pairs)} distinct tray.cpp rewrites, expected exactly {expect['removals']}")
        removed_lines = 0
        for ob, nb in sorted(pairs):
            removed_lines += check_removal(objs.read(ob)[1], objs.read(nb)[1], canonical)
        checks.append(f"exactly {len(pairs)} historical tray.cpp comment removals; canonical HTTPS reference preserved")

        # Final commit: fixed identity, deterministic date, fixed message.
        f_tree, f_par, f_id, f_msg, f_lines = split_commit(objs.read(final)[1])
        expected_head = [
            f"tree {sanitized_tree}".encode(),
            f"parent {mapping[baseline]}".encode(),
            f"author {FINAL_IDENTITY} {inputs['final_date']}".encode(),
            f"committer {FINAL_IDENTITY} {inputs['final_date']}".encode(),
        ]
        if f_lines != expected_head or f_msg != FINAL_MESSAGE:
            raise Stop("final sanitized-tree commit does not use the fixed identity, date and message")
        tip_tray = objs.read(ws(repo, "rev-parse", f"{candidate}:{TARGET_PATH}").decode().strip())[1]
        if anchor_url(tip_tray) != canonical:
            raise Stop("candidate tip lost the canonical HTTPS reference")
        checks.append("final commit uses the fixed integration identity, date and message")
    finally:
        objs.close()

    reachable = ws(repo, "rev-list", candidate).decode().split()
    if len(reachable) != len(old_order) + 1 or set(reachable) != set(mapping.values()) | {final}:
        raise Stop("candidate history is not exactly the rewritten baseline plus the final commit")
    intermediate = set(ws(repo, "rev-list", sanitized_commit, f"^{baseline}").decode().split())
    if intermediate & set(reachable):
        raise Stop("an intermediate worker commit is reachable from the candidate")
    checks.append(f"{len(intermediate)} intermediate integration/worker commits excluded from the candidate")

    facts.update(
        {
            "baseline_commits": len(old_order),
            "changed_baseline_ids": len(expected_changed),
            "unchanged_baseline_ids": len(old_order) - len(expected_changed),
            "merge_commits": merges,
            "noreply_attributed_commits": noreply_new,
            "tray_comment_removals": len(pairs),
            "tray_removed_lines_total": removed_lines,
            "signed_changed_commits": signed_changed,
            "intermediate_commits_excluded": len(intermediate),
            "candidate_reachable_commits": len(reachable),
        }
    )
    return {"checks": checks, "facts": facts, "changed": [(o, mapping[o]) for o in old_order if o in expected_changed],
            "rewritten_baseline": mapping[baseline], "final": final, "candidate": candidate}


# --------------------------------------------------------------------------
# Privacy scan and local references


IDENTITY_KEYS = ("user.name", "user.email")
# Configuration locations the caller chose; everything else under GIT_*
# (repository, object-directory, replacement and parameter overrides) is
# dropped before the project identity is read.
IDENTITY_CONFIG_VARS = ("GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM", "GIT_CONFIG_NOSYSTEM")
# Intentional scanner inputs that are passed through unchanged (login name,
# home directory and the project's forbidden-value list); never printed.
SCANNER_PASSTHROUGH = ("HOME", "USER", "LOGNAME", "SUMSHADE_PRIVACY_FORBID")


def project_identity(source: Path) -> list[str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_") or k in IDENTITY_CONFIG_VARS}
    env.update({"GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C"})
    values = []
    for key in IDENTITY_KEYS:
        proc = subprocess.run(["git", "-C", str(source), "config", "--get", key], capture_output=True,
                              stdin=subprocess.DEVNULL, env=env)
        value = proc.stdout.decode("utf-8", "replace").strip() if proc.returncode == 0 else ""
        if value:
            values.append(value)
    return values


def fence_candidate_repo(repo: Path) -> None:
    """The scanned repository must not substitute objects from elsewhere."""
    if ws(repo, "for-each-ref", "--format=%(refname)", "refs/replace/").strip():
        raise Stop("the candidate repository holds replacement refs")
    for rel in ("info/grafts", "objects/info/alternates", "objects/info/http-alternates", "shallow"):
        if os.path.lexists(repo / rel):
            raise Stop("the candidate repository uses grafts, alternates or a shallow file")


def scanner_env(context: Path, repo: Path, identities: list[str]) -> tuple[dict, list[str]]:
    env = isolated_git_env(context, {"GIT_DIR": str(repo), "PYTHONDONTWRITEBYTECODE": "1", "TMPDIR": str(context)})
    for key in SCANNER_PASSTHROUGH:
        if key in os.environ:
            env[key] = os.environ[key]
    names = []
    for i, value in enumerate(identities):
        var = f"SUMSHADE_RECIPE_IDENTITY_{i}"
        env[var] = value
        names.append(var)
    return env, names


def history_scan(run: Path, scanner: Path, repo: Path, candidate: str, source: Path, real: bool) -> dict:
    identities = project_identity(source)
    if real and not identities:
        raise Stop("no project identity (user.name/user.email) is configured to drive the history scan")
    fence_candidate_repo(repo)
    context = run / "scan-context"
    make_private_dir(context)
    env, names = scanner_env(context, repo.resolve(), identities)
    argv = [sys.executable, "-I", "-B", str(scanner), f"--history={candidate}", "--repo", str(repo.resolve())]
    for var in names:
        argv += ["--identity-env", var]
    proc = subprocess.run(argv, capture_output=True, env=env, cwd=context, stdin=subprocess.DEVNULL)
    shutil.rmtree(context)
    # Scanner output is already redacted; it is kept privately, and only the
    # counts are echoed.
    write_private(run / "evidence" / "history-scan.txt", proc.stdout + proc.stderr)
    text = proc.stdout.decode("utf-8", "replace")
    m = re.search(r"scanned ([0-9]+) history objects; ([0-9]+) derived/forbidden identity", text)
    findings = sum(1 for line in text.splitlines() if not line.startswith("privacy_scan:") and line.strip())
    result = {
        "exit_status": proc.returncode,
        "history_objects": int(m.group(1)) if m else None,
        "identity_values_compared": int(m.group(2)) if m else None,
        "project_identity_inputs": len(names),
        "findings": findings,
    }
    if proc.returncode != 0 or findings or "PASS: no findings" not in text or not m:
        raise Stop(f"project privacy history scan did not pass (status {proc.returncode}, {findings} finding line(s))")
    return result


def _namespace(ref: str) -> str:
    parts = ref.split("/")
    return "/".join(parts[:2]) if len(parts) > 2 else ref


def local_old_id_refs(source: Path, changed: list) -> dict:
    """Changed old IDs retained locally, grouped by ref namespace and worktree HEADs.

    For each group: ref count, retaining ref count, and the deduplicated list
    of retained changed old IDs in mapping order, each linked to its mapping
    row (index in the old -> new mapping and the new ID). Individual ref
    names and checkout paths are never recorded.
    """
    order = {o: (idx, n) for idx, (o, n) in enumerate(changed)}
    groups: dict = {}
    listing = src(source, "for-each-ref", "--format=%(objectname) %(objecttype) %(*objecttype) %(refname)")
    for line in listing.decode("utf-8", "replace").splitlines():
        oid, kind, peeled, ref = line.split(" ", 3)
        if kind == "commit" or peeled == "commit":
            groups.setdefault(_namespace(ref), []).append(oid)
    worktree_heads = [
        f[len(b"HEAD "):].decode() for f in src(source, "worktree", "list", "--porcelain", "-z").split(b"\0")
        if f.startswith(b"HEAD ")
    ]
    if worktree_heads:
        groups["worktree HEADs"] = worktree_heads

    def reachable(tips: list) -> set:
        if not tips:
            return set()
        return set(src(source, "rev-list", "--stdin",
                       input_bytes="".join(f"{t}^{{commit}}\n" for t in tips).encode()).decode().split())

    def listed(ids: set) -> list:
        return [{"mapping_index": order[o][0], "old": o, "new": order[o][1]}
                for o in sorted(ids, key=lambda o: order[o][0])]

    by_ns = {}
    total_refs = total_retaining = 0
    retained_any: set = set()
    for ns, tips in sorted(groups.items()):
        hits = reachable(tips) & order.keys()
        retaining = sum(1 for tip in tips if reachable([tip]) & order.keys()) if hits else 0
        retained_any |= hits
        by_ns[ns] = {
            "refs": len(tips),
            "refs_retaining_changed_ids": retaining,
            "changed_old_ids_retained": len(hits),
            "retained_changed_old_ids": listed(hits),
        }
        total_refs += len(tips)
        total_retaining += retaining
    return {
        "total": total_retaining,
        "refs_examined": total_refs,
        "changed_old_ids_retained_locally": len(retained_any),
        "retained_changed_old_ids": listed(retained_any),
        "by_namespace": by_ns,
    }


# --------------------------------------------------------------------------
# Cutover brief (untracked, private, generated)


def cutover_brief(result: dict) -> str:
    i = result["inputs"]
    c = result["candidate"]
    f = result["facts"]
    p = result["protection"]
    inv = result["retention"]
    local = result["local_refs"]
    lines = [
        "# Sumshade public-main cutover brief (redacted, untracked)",
        "",
        "Generated by tools/privacy-history/exact_rewrite.py. Not for the tree it describes.",
        "Nothing here has been pushed. Cutover needs separate explicit approval.",
        "",
    ]
    if result["synthetic"]:
        lines += ["**SYNTHETIC RUN: not valid for any cutover.**", ""]
    lines += [
        "## Remote and tips",
        "",
        "- Remote: the canonical HTTPS repositoryUrl in app/tray/tray.cpp "
        f"(sha256 of URL `{i['canonical_url_sha256'][:16]}`), observed read-only.",
        f"- Expected public main tip (lease): `{i['baseline']}`",
        f"- Observed before and after the run: `{result['preflight']['before']}`, `{result['preflight']['after']}`",
        f"- Replacement tip: `{c['tip']}` (tree `{i['sanitized_tree']}`)",
        f"- Rewritten baseline: `{c['rewritten_baseline']}`; added final sanitized commit: `{c['final']}` "
        "(reported separately from the rewritten history)",
        f"- Sanitized input commit: `{i['sanitized_commit']}`",
        "",
        "## Counts",
        "",
    ]
    lines += [f"- {k}: {v}" for k, v in sorted(f.items())]
    lines += [f"- history scan: {result['history_scan']['history_objects']} objects, 0 findings", ""]
    lines += ["## Changed commit IDs (old -> new)", ""]
    lines += [f"- #{k}: `{o}` -> `{n}`" for k, (o, n) in enumerate(result["changed"])]
    lines += [
        "",
        "## Lease and stop conditions",
        "",
        "Only after approval, and only after the fresh read below, from the private workspace and with no",
        "remote configured:",
        "",
        "```sh",
        f"git --git-dir=<handoff>/workspace/repo.git push --force-with-lease=refs/heads/main:{i['baseline']} \\",
        f"    <canonical HTTPS URL> {c['tip']}:refs/heads/main",
        "```",
        "",
        "- Recorded read-only protection observation (anonymous REST; raw responses not kept):",
        f"  branch protected = `{p['branch_protected']}`; classic protection: {p.get('classic_protection')};",
        f"  effective ruleset rules = `{p['ruleset_rules']}` (types: {p.get('ruleset_rule_types')});",
        f"  observation `{p.get('observation')}`; comparison value `{p.get('comparison_sha256')}`.",
        "  The comparison value is a digest of every visible effective rule and the visible classic",
        "  summary. The boolean and the count alone never show that protection is unchanged.",
        "- STOP unless this read-only recheck, run immediately before the cutover from a checkout of the",
        "  sanitized commit, exits 0 (it repeats `ls-remote` and the same observation, prints only IDs,",
        "  counts and digests, and never writes anything):",
        "",
        "```sh",
        f"python3 -B tools/privacy-history/exact_rewrite.py recheck --sanitized-commit {i['sanitized_commit']} \\",
        f"    --expected-protection {p.get('comparison_sha256')}",
        "```",
        "",
        f"  It stops if public main is not `{i['baseline']}`, if any read is unavailable or incomplete,",
        "  if the comparison value differs (drift, even with the same rule count), or if any protection or",
        "  rule could prevent the update. A recorded value of `unknown` can never be matched: stop.",
        "- STOP if the update is rejected for any reason (stale lease, protection, rulesets, hooks).",
        "  Do not retry with a plain --force and do not bypass or change protection.",
    ]
    lines += [f"- STOP: {s}." for s in protection_stop_conditions(p)]
    lines += [
        "",
        "## Public read-back and verification",
        "",
        f"1. `git ls-remote <URL> refs/heads/main` must print `{c['tip']}`.",
        "2. Fresh anonymous clone into a new private temporary directory;",
        f"   `git rev-parse HEAD^{{tree}}` must be `{i['sanitized_tree']}`.",
        "3. In that clone, `./scripts/check-privacy.sh --history HEAD` must pass.",
        "",
        "## Effects",
        "",
        f"- Signatures: {f['signed_changed_commits']} signed commits among the changed IDs; "
        "nothing else is invalidated.",
        "- CI: the forced update starts the Linux CI push workflow on the new tip. Old runs and the",
        "  short-lived artifact stay attached to old IDs (docs/privacy-exposure.md, 3.3 and 6).",
        "- Collaborators: fetch, then `git reset --keep <remote>/main` on a clean main, or",
        f"  `git rebase --onto <remote>/main {i['baseline']} <branch>` for local work. Old clones keep old IDs.",
        "",
        "## Known hosted old-ID references",
        "",
        f"Recorded handles from the audit ({inv['binding']}); head IDs and expiry read anonymously during",
        "this run. Unverified entries were not readable without authorization and are not guessed.",
        "",
    ]
    for r in inv["runs"]:
        lines.append(f"- Actions run `{r['run']}`: head `{r['head']}`; mapping: {r['mapping']}")
    a = inv["artifact"]
    lines += [
        f"- Artifact `{a['artifact']}`: recorded run `{a['recorded_run']}` (association: {a['run_association']}); "
        f"recorded expiry {a['recorded_expiry']}, observed expiry {a['observed_expiry']}, expired: {a['expired']}; "
        f"head `{a['head']}`; mapping: {a['mapping']}",
        "- Push activity log and public events feed: keep old IDs; not enumerable read-only here.",
        "",
        "## Local old-ID references",
        "",
        f"{local['changed_old_ids_retained_locally']} of {len(result['changed'])} changed old IDs are reachable from "
        f"{local['total']} of {local['refs_examined']} local refs and worktree HEADs (grouped by namespace; no ref names or paths):",
        "",
    ]
    for ns, v in local["by_namespace"].items():
        lines.append(f"- `{ns}`: {v['refs']} refs, {v['refs_retaining_changed_ids']} retaining, "
                     f"{v['changed_old_ids_retained']} changed old IDs")
        for e in v["retained_changed_old_ids"]:
            lines.append(f"  - mapping #{e['mapping_index']}: `{e['old']}` -> `{e['new']}`")
    lines += [
        "- Mapping numbers refer to the order of \"Changed commit IDs\" above (first is #0).",
        "- Reflogs, stashes in other clones and the handoff's own recovery refs also keep old IDs.",
        "",
        "## Unknown retention",
        "",
        "- Forks, clones, caches and GitHub's own retention of unreachable commits cannot be inspected;",
        "  a rewrite is not removal.",
        "",
        "## Cleanup",
        "",
        "- Scratch runs remove themselves and fail if they cannot. After the cutover decision remove this",
        f"  handoff with `exact_rewrite.py cleanup --sanitized-commit {i['sanitized_commit']}`, which deletes only",
        "  directories it positively identifies by owner and marker.",
        "  The handoff holds the original-history recovery refs; never push or copy them.",
        "",
    ]
    return "\n".join(lines)


# --------------------------------------------------------------------------
# Run


def handoff_root(arg: str | None) -> Path:
    if arg:
        return Path(os.path.abspath(arg))
    base = os.environ.get("XDG_STATE_HOME") or os.path.join(os.path.expanduser("~"), ".local", "state")
    return Path(base) / HANDOFF_DIRNAME


def expectations(args) -> dict:
    custom = {
        "expected_tip": args.expected_tip,
        "commits": args.expect_commits,
        "noreply": args.expect_noreply,
        "removals": args.expect_removals,
    }
    if args.synthetic_remote is None:
        if any(v is not None for v in custom.values()):
            raise Stop("expectation overrides are only allowed with --synthetic-remote")
        return {"expected_tip": EXPECTED_PUBLIC_MAIN, "commits": EXPECTED_BASELINE_COMMITS,
                "noreply": EXPECTED_NOREPLY_COMMITS, "removals": EXPECTED_TRAY_REMOVALS}
    if any(v is None for v in custom.values()):
        raise Stop("--synthetic-remote needs --expected-tip and every --expect-* value")
    full_oid(custom["expected_tip"], "--expected-tip")
    return custom


def _publish_rename(staging: Path, final: Path) -> None:
    """Publication step (separate so tests can make it fail)."""
    if os.path.lexists(final):
        raise Stop("handoff directory appeared during the run; not publishing")
    os.rename(staging, final)


RUN_TMP = "tmp"


def scratch_base() -> Path:
    """The caller's temporary-directory choice, resolved but not yet written.

    tempfile.gettempdir() is deliberately not used: it probes candidate
    directories by creating files in them, which would write into TMPDIR
    before it has been checked against the protected checkouts.
    """
    for key in ("TMPDIR", "TEMP", "TMP"):
        value = os.environ.get(key)
        if value:
            break
    else:
        value = "/tmp"
    if not os.path.isabs(value):
        raise Stop("TMPDIR must be an absolute path")
    base = Path(value).resolve()
    if not base.is_dir():
        raise Stop("TMPDIR is not an existing directory")
    return base


def cmd_run(args, mode: str) -> int:
    saved = (os.environ.get("TMPDIR"), tempfile.tempdir)
    try:
        return _cmd_run(args, mode)
    finally:
        if saved[0] is None:
            os.environ.pop("TMPDIR", None)
        else:
            os.environ["TMPDIR"] = saved[0]
        tempfile.tempdir = saved[1]


def _cmd_run(args, mode: str) -> int:
    os.umask(0o077)
    here = Path(__file__).resolve().parent
    synthetic = args.synthetic_remote is not None
    expect = expectations(args)
    sanitized_commit = full_oid(args.sanitized_commit, "--sanitized-commit")
    sanitized_tree = full_oid(args.sanitized_tree, "--sanitized-tree")
    baseline = expect["expected_tip"]
    source = Path(args.source).resolve() if args.source else default_source(here)
    if not source.is_dir():
        raise Stop("source repository does not exist")
    protected = protected_paths(source, here, args.protect)

    # 1. Explicit inputs, verified before anything runs.
    if src(source, "cat-file", "-t", sanitized_commit, what="cat-file (sanitized commit)").strip() != b"commit":
        raise Stop("--sanitized-commit is not a commit in the source repository")
    if src(source, "rev-parse", f"{sanitized_commit}^{{tree}}").decode().strip() != sanitized_tree:
        raise Stop("--sanitized-tree is not the tree of --sanitized-commit")
    if src(source, "cat-file", "-t", baseline, what="cat-file (baseline)").strip() != b"commit":
        raise Stop("the expected public main commit is not in the source repository")
    src(source, "merge-base", "--is-ancestor", baseline, sanitized_commit, what="merge-base (baseline ancestry)")
    if blob_at(source, sanitized_commit, RECIPE_PATH) != Path(__file__).read_bytes():
        raise Stop("the running recipe differs from the recipe in the sanitized tree; run it from that tree")
    canonical = anchor_url(blob_at(source, sanitized_commit, TARGET_PATH))
    owner = None
    if not synthetic:
        m = CANONICAL_URL_RE.fullmatch(canonical)
        if not m:
            raise Stop("the canonical repositoryUrl is not the expected public HTTPS endpoint form")
        owner = m.group(1)
    if anchor_url(blob_at(source, baseline, TARGET_PATH)) != canonical:
        raise Stop("the baseline and the sanitized tree disagree on the canonical HTTPS reference")
    binding = audit_binding(source, sanitized_commit, synthetic)
    endpoint = os.path.abspath(args.synthetic_remote) if synthetic else canonical
    log(f"inputs: sanitized commit {sanitized_commit}, tree {sanitized_tree}, expected public main {baseline}")
    if synthetic:
        log("SYNTHETIC remote and expectations: the result is not valid for any cutover")

    before_state = state_snapshot(source)

    # 2. Read-only preflight of public main.
    observed = public_main_tip(endpoint, synthetic)
    if observed != baseline:
        raise Stop(f"public main is {observed}, expected {baseline}; stopping before the rewrite")
    protection = observe_protection(owner)
    log(f"preflight: public main is the expected tip; branch protection {protection['branch_protected']}, "
        f"ruleset rules {protection['ruleset_rules']}, observation {protection['observation']}, "
        f"comparison {protection['comparison_sha256']}")

    # 3. Fresh private staging directory outside every checkout. A handoff is
    #    only published (renamed into place) after every gate has passed.
    token = secrets.token_hex(16)
    root = final = None
    if mode == "handoff":
        root = handoff_root(args.handoff_root)
        final = root / sanitized_commit
        check_outside(final, protected)
        if os.path.lexists(final):
            raise Stop("handoff directory for this sanitized commit already exists; inspect or clean it up first")
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        if os.lstat(root).st_uid != os.getuid() or stat.S_IMODE(os.lstat(root).st_mode) & 0o077:
            raise Stop("handoff root is not private to the current user")
        run = root / f".staging-{sanitized_commit}-{token}"
        make_private_dir(run)
    else:
        base = scratch_base()
        check_outside(base / "probe", protected)
        run = Path(tempfile.mkdtemp(prefix="sumshade-rewrite-scratch-", dir=base))
        os.chmod(run, 0o700)
    # Children (rewrite tool, verify, Git) get a temporary directory inside
    # the validated private run directory, never the caller's TMPDIR.
    run_tmp = run / RUN_TMP
    where = {"path": run}
    try:
        write_private(run / MARKER, json.dumps({"kind": mode, "token": token, "sanitized_commit": sanitized_commit}) + "\n")
        make_private_dir(run / "evidence")
        make_private_dir(run / "tools")
        make_private_dir(run_tmp)
        os.environ["TMPDIR"] = str(run_tmp)
        tempfile.tempdir = str(run_tmp)
        result = _execute(run, source, protected, synthetic, expect, before_state, endpoint, owner, protection,
                          binding, {"baseline": baseline, "sanitized_commit": sanitized_commit,
                                    "sanitized_tree": sanitized_tree, "canonical_url": canonical,
                                    "observed_before": observed}, mode)
        if mode == "handoff":
            write_private(run / "evidence" / "result.json", json.dumps(result, indent=2, sort_keys=True) + "\n")
            write_private(run / "evidence" / "cutover-brief.md", cutover_brief(result))
            write_private(run / "evidence" / "status", result["status"] + "\n")
            shutil.rmtree(run_tmp)
            _publish_rename(run, final)
            where["path"] = final
            tip = ws(final / "workspace" / "repo.git", "rev-parse", "--verify", "refs/candidate/tip^{commit}",
                     what="rev-parse (published candidate)").decode().strip()
            if tip != result["candidate"]["tip"] or (final / "evidence" / "status").read_text() != result["status"] + "\n":
                raise Stop("published handoff does not hold the verified candidate")
            log(f"handoff published at <handoff root>/{sanitized_commit} (mode 0700; never push or copy into a checkout)")
        else:
            try:
                remove_owned(run, "scratch", token=token)
            except Exception as exc:  # noqa: BLE001
                why = str(exc) if isinstance(exc, Stop) else type(exc).__name__
                raise Stop(f"scratch cleanup failed ({why}); the run does not count as passed") from None
            log("scratch directory removed")
    except BaseException as exc:
        reason = str(exc) if isinstance(exc, Stop) else f"internal error ({type(exc).__name__})"
        path = where["path"]
        if final is not None and not os.path.lexists(path) and _marker_token(final) == token:
            path = final  # the rename happened before the failure was noticed
        _fail_run(path, mode, token, root, sanitized_commit, reason)
        raise
    public = {k: result[k] for k in ("status", "mode", "inputs", "preflight", "protection", "cutover_stop_conditions",
                                     "candidate", "facts")}
    public["history_scan"] = {k: result["history_scan"][k] for k in ("history_objects", "findings",
                                                                     "project_identity_inputs")}
    public["local_old_id_refs"] = result["local_refs"]["total"]
    public["retention"] = {
        "runs_with_verified_head": sum(1 for r in result["retention"]["runs"] if OID_RE.fullmatch(r["head"])),
        "runs_recorded": len(AUDIT_RUNS),
    }
    print(json.dumps(public, sort_keys=True))
    return 0


def _marker_token(path: Path) -> str | None:
    try:
        return json.loads((path / MARKER).read_text()).get("token")
    except (OSError, ValueError, AttributeError):
        return None


def _scrub_failed(path: Path, reason: str) -> None:
    """Leave only the marker, redacted failure evidence and FAILED status."""
    for entry in os.listdir(path):
        full = path / entry
        if entry == MARKER:
            continue
        if entry == "evidence" and full.is_dir() and not full.is_symlink():
            for item in os.listdir(full):
                if item != "history-scan.txt":
                    target = full / item
                    if target.is_dir() and not target.is_symlink():
                        shutil.rmtree(target)
                    else:
                        os.unlink(target)
            continue
        if full.is_dir() and not full.is_symlink():
            shutil.rmtree(full)
        else:
            os.unlink(full)
    if not (path / "evidence").is_dir():
        make_private_dir(path / "evidence")
    write_private(path / "evidence" / "status", f"FAILED: {reason}\n")
    left = sorted(os.listdir(path))
    if left != sorted([MARKER, "evidence"]) or set(os.listdir(path / "evidence")) - {"status", "history-scan.txt"}:
        raise Stop("failed run directory could not be reduced to failure evidence")


def _fail_run(path: Path, mode: str, token: str, root: Path | None, sanitized_commit: str, reason: str) -> None:
    """After any stop, no usable candidate, ref, result, brief or READY remains."""
    if not os.path.lexists(path):
        return
    if mode == "scratch":
        try:
            remove_owned(path, "scratch", token=token)
        except Exception:  # noqa: BLE001
            print("exact-rewrite: scratch cleanup also failed; remove the scratch directory by hand", file=sys.stderr)
        return
    try:
        _scrub_failed(path, reason)
        failed = root / f"failed-{sanitized_commit}-{token}"
        if path != failed:
            os.rename(path, failed)
        log(f"failure evidence kept at <handoff root>/failed-{sanitized_commit}-<token> (no candidate)")
    except Exception:  # noqa: BLE001
        try:
            remove_owned(path, "handoff", token=token)
            print("exact-rewrite: failed run directory could not be scrubbed and was removed", file=sys.stderr)
        except Exception:  # noqa: BLE001
            print("exact-rewrite: failed run directory could not be scrubbed or removed; delete it by hand "
                  "before using the handoff root", file=sys.stderr)


def _execute(run, source, protected, synthetic, expect, before_state, endpoint, owner, protection, binding,
             inputs, mode) -> dict:
    sanitized_commit = inputs["sanitized_commit"]
    baseline = inputs["baseline"]
    # Run the tool and scanner exactly as they are in the sanitized tree.
    tool = run / "tools" / "rewrite_history.py"
    scanner = run / "tools" / "privacy_scan.py"
    write_private(tool, blob_at(source, sanitized_commit, TOOL_PATH))
    write_private(scanner, blob_at(source, sanitized_commit, SCANNER_PATH))
    write_private(run / "final-message.txt", FINAL_MESSAGE)
    inputs["final_date"] = commit_date(src(source, "cat-file", "commit", sanitized_commit))
    workspace = run / "workspace"
    argv = [sys.executable, "-B", str(tool), "rewrite", "--source", str(source), "--baseline", baseline,
            "--sanitized-commit", sanitized_commit, "--sanitized-tree", inputs["sanitized_tree"],
            "--workspace", str(workspace), "--final-author", FINAL_IDENTITY, "--final-committer", FINAL_IDENTITY,
            "--final-date", inputs["final_date"], "--final-message-file", str(run / "final-message.txt")]
    for p in protected:
        argv += ["--protect", str(p)]
    proc = subprocess.run(argv, capture_output=True, cwd=run, stdin=subprocess.DEVNULL)
    if proc.returncode != 0:
        relay = [ln for ln in proc.stderr.decode("utf-8", "replace").splitlines() if ln.startswith("refused: ")]
        raise Stop(f"rewrite_history.py rewrite stopped ({relay[-1] if relay else f'status {proc.returncode}'})")
    summary = json.loads((workspace / "evidence" / "summary.json").read_text())
    candidate = summary["candidate_tip"]
    log(f"rewrite: candidate {candidate} (staged, not published)")

    proc = subprocess.run([sys.executable, "-B", str(tool), "verify", "--workspace", str(workspace),
                           "--baseline", baseline, "--sanitized-tree", inputs["sanitized_tree"],
                           "--candidate", candidate], capture_output=True, cwd=run, stdin=subprocess.DEVNULL)
    if proc.returncode != 0:
        raise Stop(f"independent rewrite_history.py verify failed with status {proc.returncode}")
    log("verify: independent rewrite_history.py verify passed")

    repo = workspace / "repo.git"
    rows = [tuple(r.split("\t")) for r in (workspace / "evidence" / "mapping.tsv").read_text().splitlines()[1:]]
    checked = independent_checks(repo, inputs, summary, rows, expect)
    for line in checked["checks"]:
        log(f"check: {line}")

    scan = history_scan(run, scanner, repo, candidate, source, not synthetic)
    log(f"scan: project --history scan of the replacement tip passed ({scan['history_objects']} objects, 0 findings)")

    local_refs = local_old_id_refs(source, checked["changed"])
    history = {old: (status, new) for old, new, status in rows if status in ("changed", "unchanged")}
    retention = retention_inventory(owner, history, binding)

    observed_after = public_main_tip(endpoint, synthetic)
    if observed_after != baseline:
        raise Stop(f"public main moved to {observed_after} during the run; discard this candidate")
    if state_snapshot(source) != before_state:
        raise Stop("source refs, HEAD or worktrees changed during the run; discard this candidate")
    log("postflight: public main unchanged; source refs, HEAD and worktrees unchanged")

    return {
        "recipe_version": RECIPE_VERSION,
        "mode": mode,
        "synthetic": synthetic,
        "status": "SYNTHETIC-READY" if synthetic else "READY",
        "inputs": {
            "baseline": baseline,
            "sanitized_commit": sanitized_commit,
            "sanitized_tree": inputs["sanitized_tree"],
            "canonical_url_sha256": hashlib.sha256(inputs["canonical_url"].encode()).hexdigest(),
            "final_date": inputs["final_date"],
        },
        "preflight": {"before": inputs["observed_before"], "after": observed_after},
        "protection": protection,
        "cutover_stop_conditions": cutover_stop_conditions(protection),
        "candidate": {"tip": candidate, "rewritten_baseline": checked["rewritten_baseline"], "final": checked["final"]},
        "facts": checked["facts"],
        "changed": checked["changed"],
        "history_scan": scan,
        "local_refs": local_refs,
        "retention": retention,
        "checks": checked["checks"],
    }


def remove_owned(run: Path, kind: str, token: str | None = None, sanitized_commit: str | None = None) -> None:
    """Delete a run directory only after positively identifying it."""
    st = os.lstat(run)
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid():
        raise Stop("refusing cleanup: not a directory owned by the current user")
    try:
        marker = json.loads((run / MARKER).read_text())
    except (OSError, ValueError):
        raise Stop("refusing cleanup: no recipe marker") from None
    if marker.get("kind") != kind or (token and marker.get("token") != token) or (
        sanitized_commit and marker.get("sanitized_commit") != sanitized_commit
    ):
        raise Stop("refusing cleanup: marker does not identify this run")
    shutil.rmtree(run)
    if os.path.lexists(run):
        raise Stop("cleanup did not remove the run directory")


def recheck(endpoint: str, owner: str | None, synthetic: bool, expected_tip: str, recorded: str,
            getter=None) -> dict:
    """Repeat the read-only observation and compare it with the recorded values."""
    stops = []
    try:
        tip = public_main_tip(endpoint, synthetic)
    except Stop as exc:
        tip = "unknown"
        stops.append(f"public main could not be read ({exc})")
    if tip != "unknown" and tip != expected_tip:
        stops.append(f"public main is {tip}, not the expected tip {expected_tip}")
    fresh = observe_protection(owner, getter)
    stops += compare_protection(recorded, fresh)
    return {
        "status": "CLEAR" if not stops else "STOP",
        "expected_tip": expected_tip,
        "observed_tip": tip,
        "recorded_protection_sha256": recorded if OID_HEX256_RE.fullmatch(recorded) else "invalid",
        "protection": fresh,
        "stops": stops,
    }


def cmd_recheck(args) -> int:
    """Read-only: repeat the preflight and protection observation before an approved cutover."""
    synthetic = args.synthetic_remote is not None
    if args.expected_tip is not None and not synthetic:
        raise Stop("--expected-tip is only allowed with --synthetic-remote")
    expected_tip = full_oid(args.expected_tip, "--expected-tip") if synthetic else EXPECTED_PUBLIC_MAIN
    sanitized_commit = full_oid(args.sanitized_commit, "--sanitized-commit")
    source = Path(args.source).resolve() if args.source else default_source(Path(__file__).resolve().parent)
    canonical = anchor_url(blob_at(source, sanitized_commit, TARGET_PATH))
    owner = None
    if synthetic:
        endpoint = os.path.abspath(args.synthetic_remote)
    else:
        m = CANONICAL_URL_RE.fullmatch(canonical)
        if not m:
            raise Stop("the canonical repositoryUrl is not the expected public HTTPS endpoint form")
        owner, endpoint = m.group(1), canonical
    result = recheck(endpoint, owner, synthetic, expected_tip, args.expected_protection.strip().lower())
    if synthetic:
        result["synthetic"] = True
    print(json.dumps(result, sort_keys=True))
    if result["stops"]:
        raise Stop(f"recheck found {len(result['stops'])} stop condition(s); do not cut over")
    log("recheck: public main and the visible protection match the record")
    return 0


def cmd_cleanup(args) -> int:
    """Remove the published handoff and any failed or stale staging runs for one commit."""
    sanitized_commit = full_oid(args.sanitized_commit, "--sanitized-commit")
    root = handoff_root(args.handoff_root)
    names = []
    if os.path.lexists(root / sanitized_commit):
        names.append(sanitized_commit)
    if os.path.isdir(root):
        names += sorted(n for n in os.listdir(root)
                        if n.startswith((f"failed-{sanitized_commit}-", f".staging-{sanitized_commit}-")))
    if not names:
        raise Stop("no handoff directory for this sanitized commit")
    for name in names:
        remove_owned(root / name, "handoff", sanitized_commit=sanitized_commit)
    log(f"removed {len(names)} positively identified handoff director{'y' if len(names) == 1 else 'ies'} "
        f"for {sanitized_commit}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("handoff", "scratch"):
        p = sub.add_parser(name)
        p.add_argument("--sanitized-commit", required=True, help="full ID of the integrated sanitized commit")
        p.add_argument("--sanitized-tree", required=True, help="full ID of its tree")
        p.add_argument("--source", help="project repository, read only (default: the repository holding this file)")
        p.add_argument("--protect", action="append", default=[], help="extra checkout the run must avoid")
        if name == "handoff":
            p.add_argument("--handoff-root", help="default: $XDG_STATE_HOME or ~/.local/state, plus /" + HANDOFF_DIRNAME)
        p.add_argument("--synthetic-remote", help="TESTS ONLY: local repository standing in for public main")
        p.add_argument("--expected-tip", help="TESTS ONLY (with --synthetic-remote)")
        p.add_argument("--expect-commits", type=int, help="TESTS ONLY (with --synthetic-remote)")
        p.add_argument("--expect-noreply", type=int, help="TESTS ONLY (with --synthetic-remote)")
        p.add_argument("--expect-removals", type=int, help="TESTS ONLY (with --synthetic-remote)")
    r = sub.add_parser("recheck", help="read-only: repeat the tip and protection observation before a cutover")
    r.add_argument("--sanitized-commit", required=True, help="the handoff's sanitized commit (canonical URL source)")
    r.add_argument("--expected-protection", required=True,
                   help="protection.comparison_sha256 recorded in the handoff's evidence/result.json")
    r.add_argument("--source", help="project repository, read only (default: the repository holding this file)")
    r.add_argument("--synthetic-remote", help="TESTS ONLY: local repository standing in for public main")
    r.add_argument("--expected-tip", help="TESTS ONLY (with --synthetic-remote)")
    c = sub.add_parser("cleanup", help="remove positively identified handoff, failed and stale staging directories")
    c.add_argument("--sanitized-commit", required=True)
    c.add_argument("--handoff-root")
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "cleanup":
            return cmd_cleanup(args)
        if args.command == "recheck":
            return cmd_recheck(args)
        return cmd_run(args, args.command)
    except Stop as exc:
        print(f"exact-rewrite: STOP: {exc}", file=sys.stderr)
        return 3
    except Exception as exc:  # noqa: BLE001 - never leak paths or raw output
        print(f"exact-rewrite: STOP: internal error ({type(exc).__name__})", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
