#!/usr/bin/env python3
"""Read-only verification of an existing private exact-rewrite handoff.

The QA/check executor runs this against a handoff that ``exact_rewrite.py
handoff`` has already published. It never regenerates, edits or moves the
handoff, never touches its refs, never contacts the network and never prints
private paths, raw ref names, identities or matching material.

What is checked, from the files and Git objects themselves (not from any
earlier stdout):

* the handoff is a real, published ``READY`` handoff for exactly the given
  sanitized commit, stored owner-only (no group/other bits, no symlinks, no
  unexpected entries, the recipe marker, a bare repository with an
  allowlisted config and no active hooks);
* the inputs: the sanitized commit and tree in the project repository, the
  expected public main ancestry, the candidate ref and tree, the workspace
  refs, the recorded inputs and the final commit date;
* the tool and scanner copies in the handoff equal the blobs in the
  sanitized tree, but only the trusted copies taken from the project
  repository are executed;
* the established lower-level verifier (``rewrite_history.py verify``) and
  the recipe's independent checks (one-to-one mapping over every baseline
  commit plus the final row, attribution, topology, the expected comment
  removals, ``git fsck --strict --full``) agree with the recorded result;
* the isolated project privacy scan over all history reachable from the
  candidate, and over the redacted evidence files, passes;
* the cutover brief and the retention inventory agree with the mapping, the
  result and the audit at the sanitized commit;
* the handoff and the project repository are unchanged by this run.

Exit status: 0 verified, 2 usage error, 3 stop (any failed or unprovable
check). See README.md ("Verifying a retained handoff").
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
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import exact_rewrite as er  # noqa: E402  (the tracked sibling, checked below)

Stop = er.Stop
VERIFY_MARKER_KIND = "verify-handoff"
SCAN_DIR_PREFIX = "sumshade-verify-handoff-"

# Exactly what a published handoff holds (exact_rewrite.py, _cmd_run/_execute).
TOP_ENTRIES = {er.MARKER, "evidence", "tools", "workspace", "final-message.txt"}
EVIDENCE_FILES = {"result.json", "cutover-brief.md", "history-scan.txt", "status"}
TOOL_COPIES = {"rewrite_history.py": er.TOOL_PATH, "privacy_scan.py": er.SCANNER_PATH}
WORKSPACE_ENTRIES = {"repo.git", "evidence"}
WORKSPACE_EVIDENCE = {"mapping.tsv", "summary.json", "status"}
WORKSPACE_REFS = ("refs/candidate/rewritten-baseline", "refs/candidate/tip",
                  "refs/original/baseline", "refs/original/sanitized-commit")
# The bare repository config written by `git init --bare` under umask 077 plus
# the tool's own settings. Anything else (for example a command-valued key)
# could make Git run something from the handoff, so it stops the check.
CONFIG_ALLOWED = {
    "core.repositoryformatversion", "core.filemode", "core.bare", "core.sharedrepository",
    "core.logallrefupdates", "core.ignorecase", "core.precomposeunicode", "gc.auto",
    "extensions.objectformat",
}
TOKEN_RE = re.compile(r"[0-9a-f]{32}")
HISTORY_SCAN_RE = re.compile(r"scanned ([0-9]+) history objects; ([0-9]+) derived/forbidden identity")
UNVERIFIED_REAL = "unverified (unreadable)"
UNVERIFIED_SYNTHETIC = "unverified (synthetic remote; not observed)"


def log(msg: str) -> None:
    print(f"verify-handoff: {msg}", flush=True)


# --------------------------------------------------------------------------
# Storage: owner-only, no symlinks, exact layout


def _private_entry(path: Path, uid: int, what: str) -> os.stat_result:
    st = os.lstat(path)
    if stat.S_ISLNK(st.st_mode):
        raise Stop(f"{what} holds a symbolic link")
    if not (stat.S_ISDIR(st.st_mode) or stat.S_ISREG(st.st_mode)):
        raise Stop(f"{what} holds a special file")
    if st.st_uid != uid:
        raise Stop(f"{what} holds an entry not owned by the current user")
    if stat.S_IMODE(st.st_mode) & 0o077:
        raise Stop(f"{what} holds an entry readable or writable by group or others")
    return st


def check_storage(root: Path, handoff: Path) -> int:
    uid = os.getuid()
    try:
        st = os.lstat(root)
    except FileNotFoundError:
        raise Stop("handoff root does not exist") from None
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != uid or stat.S_IMODE(st.st_mode) & 0o077:
        raise Stop("handoff root is not a private directory owned by the current user")
    try:
        st = os.lstat(handoff)
    except FileNotFoundError:
        raise Stop("no published handoff for this sanitized commit") from None
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != uid or stat.S_IMODE(st.st_mode) != 0o700:
        raise Stop("handoff is not a mode-0700 directory owned by the current user")
    count = 0
    for d, dirs, files in os.walk(handoff):
        for name in dirs + files:
            _private_entry(Path(d) / name, uid, "handoff")
            count += 1
    layout = {
        handoff: TOP_ENTRIES,
        handoff / "evidence": EVIDENCE_FILES,
        handoff / "tools": set(TOOL_COPIES),
        handoff / "workspace": WORKSPACE_ENTRIES,
        handoff / "workspace" / "evidence": WORKSPACE_EVIDENCE,
    }
    for directory, expected in layout.items():
        if not directory.is_dir():
            raise Stop("handoff layout is incomplete (a required directory is missing)")
        found = set(os.listdir(directory))
        if found - expected:
            raise Stop("handoff holds unexpected entries (staging leftovers or foreign files)")
        if expected - found:
            raise Stop("handoff evidence is incomplete (a required file is missing)")
    for directory in (handoff / "evidence", handoff / "workspace" / "evidence", handoff / "workspace" / "repo.git"):
        if stat.S_IMODE(os.lstat(directory).st_mode) != 0o700:
            raise Stop("a handoff directory is not mode 0700")
    for name in EVIDENCE_FILES:
        p = handoff / "evidence" / name
        if not p.is_file() or stat.S_IMODE(os.lstat(p).st_mode) != 0o600:
            raise Stop("a handoff evidence file is not a mode-0600 regular file")
    return count


def handoff_snapshot(handoff: Path) -> str:
    """Opaque digest of every entry: name, type, mode, size, mtime, content."""
    digest = hashlib.sha256()
    for d, dirs, files in os.walk(handoff):
        dirs.sort()
        for name in sorted(dirs + files):
            p = Path(d) / name
            st = os.lstat(p)
            rel = os.path.relpath(p, handoff)
            digest.update(f"{rel}\0{st.st_mode}\0{st.st_size}\0{st.st_mtime_ns}\0".encode())
            if stat.S_ISREG(st.st_mode):
                digest.update(hashlib.sha256(p.read_bytes()).digest())
    return digest.hexdigest()


def check_marker(handoff: Path, sanitized_commit: str) -> None:
    try:
        marker = json.loads((handoff / er.MARKER).read_text())
    except (OSError, ValueError):
        raise Stop("handoff marker is missing or unreadable") from None
    if (not isinstance(marker, dict) or set(marker) != {"kind", "token", "sanitized_commit"}
            or marker.get("kind") != "handoff" or marker.get("sanitized_commit") != sanitized_commit
            or not TOKEN_RE.fullmatch(str(marker.get("token")))):
        raise Stop("handoff marker does not identify a handoff for this sanitized commit")


def check_repo_config(repo: Path) -> None:
    proc = subprocess.run(["git", "config", "--file", str(repo / "config"), "--name-only", "--list"],
                          capture_output=True, env=er.git_env(), stdin=subprocess.DEVNULL)
    if proc.returncode != 0:
        raise Stop("handoff repository config is unreadable")
    keys = {k.strip().lower() for k in proc.stdout.decode("utf-8", "replace").splitlines() if k.strip()}
    if keys - CONFIG_ALLOWED:
        raise Stop("handoff repository config holds settings outside the allowlist")
    bare = er.ws(repo, "rev-parse", "--is-bare-repository").decode().strip()
    if bare != "true":
        raise Stop("handoff repository is not a bare repository")
    hooks = repo / "hooks"
    if hooks.exists() and any(not n.endswith(".sample") for n in os.listdir(hooks)):
        raise Stop("handoff repository holds an active hook")


def workspace_refs(repo: Path) -> dict:
    out = er.ws(repo, "for-each-ref", "--format=%(objectname) %(refname)", what="for-each-ref")
    refs = {}
    for line in out.decode("utf-8", "replace").splitlines():
        oid, _, name = line.partition(" ")
        refs[name] = oid
    return refs


# --------------------------------------------------------------------------
# Consistency of the recorded result, brief and inventory


def _need(cond: bool, msg: str) -> None:
    if not cond:
        raise Stop(msg)


def check_local_inventory(local: dict, changed: list) -> dict:
    """The recorded local old-ID groups must reference the mapping exactly."""
    _need(isinstance(local, dict) and isinstance(local.get("by_namespace"), dict),
          "local old-ID inventory is missing or malformed")
    index = {o: (i, n) for i, (o, n) in enumerate(changed)}

    def entries_ok(entries) -> set:
        _need(isinstance(entries, list), "local old-ID inventory lists are malformed")
        seen = []
        for e in entries:
            _need(isinstance(e, dict) and set(e) == {"mapping_index", "old", "new"},
                  "local old-ID inventory entry is malformed")
            _need(e["old"] in index and index[e["old"]] == (e["mapping_index"], e["new"]),
                  "local old-ID inventory does not match the changed-commit mapping")
            seen.append(e["mapping_index"])
        _need(seen == sorted(set(seen)), "local old-ID inventory is not deduplicated in mapping order")
        return {e["old"] for e in entries}

    union: set = set()
    refs = retaining = 0
    for ns, group in local["by_namespace"].items():
        _need(isinstance(group, dict), "local old-ID group is malformed")
        ids = entries_ok(group.get("retained_changed_old_ids"))
        _need(group.get("changed_old_ids_retained") == len(ids), "local old-ID group count disagrees with its list")
        _need(isinstance(group.get("refs"), int) and isinstance(group.get("refs_retaining_changed_ids"), int)
              and 0 <= group["refs_retaining_changed_ids"] <= group["refs"],
              "local old-ID group ref counts are inconsistent")
        _need(bool(ids) == (group["refs_retaining_changed_ids"] > 0), "local old-ID group ref counts are inconsistent")
        _need(not ns.count("/") > 1, "local old-ID inventory records a ref name instead of a namespace")
        union |= ids
        refs += group["refs"]
        retaining += group["refs_retaining_changed_ids"]
    top = entries_ok(local.get("retained_changed_old_ids"))
    _need(top == union and local.get("changed_old_ids_retained_locally") == len(union),
          "local old-ID union disagrees with its groups")
    _need(local.get("total") == retaining and local.get("refs_examined") == refs,
          "local old-ID totals disagree with their groups")
    return {"groups": len(local["by_namespace"]), "refs_examined": refs, "retaining_refs": retaining,
            "changed_old_ids_retained": len(union)}


def check_retention(inv: dict, history: dict, synthetic: bool, binding: str) -> dict:
    """Recorded hosted metadata must be the audit's handles and match the mapping."""
    _need(isinstance(inv, dict) and inv.get("binding") == binding,
          "retention inventory is not bound to the audit at the sanitized commit")
    runs = inv.get("runs")
    _need(isinstance(runs, list) and [r.get("run") if isinstance(r, dict) else None for r in runs]
          == list(er.AUDIT_RUNS), "retention inventory does not hold exactly the six recorded run handles")
    unverified = UNVERIFIED_SYNTHETIC if synthetic else UNVERIFIED_REAL
    verified = recorded_only = 0
    for r in runs:
        _need(set(r) == {"run", "head", "mapping"}, "retention run entry is malformed")
        if er.OID_RE.fullmatch(str(r["head"])):
            _need(not synthetic, "a synthetic handoff claims verified hosted metadata")
            _need(r["mapping"] == er._mapping_status(r["head"], history),
                  "a run's recorded mapping status disagrees with the mapping")
            verified += 1
        else:
            _need(r["head"] == unverified and r["mapping"] == unverified,
                  "an unverified run entry is not marked unverified")
            recorded_only += 1
    a = inv.get("artifact")
    keys = {"artifact", "recorded_run", "recorded_expiry", "observed_expiry", "expired", "run_association",
            "head", "mapping"}
    _need(isinstance(a, dict) and set(a) == keys, "retention artifact entry is malformed")
    _need(a["artifact"] == er.AUDIT_ARTIFACT["id"] and a["recorded_run"] == er.AUDIT_ARTIFACT["run"]
          and a["recorded_expiry"] == er.AUDIT_ARTIFACT["expires"],
          "retention artifact entry is not the audit's recorded artifact")
    art_verified = []
    if er.ISO_RE.fullmatch(str(a["observed_expiry"])):
        art_verified.append("expiry")
    else:
        _need(a["observed_expiry"] == unverified, "artifact expiry is neither observed nor marked unverified")
    if isinstance(a["expired"], bool):
        art_verified.append("expired flag")
    else:
        _need(a["expired"] == unverified, "artifact expired flag is neither observed nor marked unverified")
    if a["run_association"] != unverified:
        _need(a["run_association"] in (f"verified (run {er.AUDIT_ARTIFACT['run']})", "differs from the audit"),
              "artifact run association is malformed")
        art_verified.append("run association")
    if er.OID_RE.fullmatch(str(a["head"])):
        _need(a["mapping"] == er._mapping_status(a["head"], history),
              "the artifact's recorded mapping status disagrees with the mapping")
        art_verified.append("head")
    else:
        _need(a["head"] == unverified and a["mapping"] == unverified, "artifact head is not marked unverified")
    _need(not (synthetic and art_verified), "a synthetic handoff claims verified hosted metadata")
    return {
        "runs_recorded": len(runs),
        "runs_with_verified_head": verified,
        "runs_recorded_only_unverified": recorded_only,
        "artifact": er.AUDIT_ARTIFACT["id"],
        "artifact_recorded_expiry": er.AUDIT_ARTIFACT["expires"],
        "artifact_observed_expiry": a["observed_expiry"],
        "artifact_expired": a["expired"],
        "artifact_verified_fields": art_verified,
        "artifact_run_association": a["run_association"],
        "verified_meaning": "observed anonymously during the handoff run (no network read by this check)",
        "not_enumerable": ["push activity log", "public events feed"],
        "unknown_external_copies": ["forks", "clones", "caches", "host retention of unreachable commits"],
    }


def check_brief(brief: str, result: dict) -> list[str]:
    """The brief must be exactly what the recipe renders from this result."""
    if brief != er.cutover_brief(result):
        raise Stop("cutover brief does not match the recorded result, mapping and inventory")
    i, c, f = result["inputs"], result["candidate"], result["facts"]
    p, inv = result["protection"], result["retention"]
    named = {
        "expected public main tip": f"Expected public main tip (lease): `{i['baseline']}`",
        "replacement tip and tree": f"Replacement tip: `{c['tip']}` (tree `{i['sanitized_tree']}`)",
        "explicit expected-tip lease": f"--force-with-lease=refs/heads/main:{i['baseline']} ",
        "drift stop (recheck)": f"exact_rewrite.py recheck --sanitized-commit {i['sanitized_commit']}",
        "protection comparison value": f"comparison value `{p.get('comparison_sha256')}`",
        "rejected-update stop": "STOP if the update is rejected for any reason",
        "public read-back": f"`git ls-remote <URL> refs/heads/main` must print `{c['tip']}`",
        "read-back tree": f"`git rev-parse HEAD^{{tree}}` must be `{i['sanitized_tree']}`",
        "read-back privacy check": "./scripts/check-privacy.sh --history HEAD",
        "collaborator impact": "- Collaborators: fetch, then",
        "CI impact": "- CI: the forced update starts",
        "signatures": f"- Signatures: {f['signed_changed_commits']} signed commits",
        "artifact and expiry": f"- Artifact `{inv['artifact']['artifact']}`",
        "unknown retention": "## Unknown retention",
        "local old-ID groups": "## Local old-ID references",
    }
    for name, needle in named.items():
        if needle not in brief:
            raise Stop(f"cutover brief lacks the {name}")
    for r in inv["runs"]:
        if f"- Actions run `{r['run']}`: head `{r['head']}`" not in brief:
            raise Stop("cutover brief lacks a recorded run handle")
    for k, (o, n) in enumerate(result["changed"]):
        if f"- #{k}: `{o}` -> `{n}`" not in brief:
            raise Stop("cutover brief lacks a changed commit pair")
    synthetic_banner = "SYNTHETIC RUN: not valid for any cutover" in brief
    if synthetic_banner != bool(result["synthetic"]):
        raise Stop("cutover brief synthetic marking disagrees with the result")
    return sorted(named)


# --------------------------------------------------------------------------
# Scratch for the trusted tools and the scans


def _discard_fresh_scratch(run: Path, ident: tuple[int, int]) -> None:
    """Remove a scratch directory this invocation just created, whose setup failed.

    The marker may be missing or incomplete here, so the directory is
    identified by the device/inode pair recorded right after mkdtemp
    instead; anything else at that path is left alone. Raises Stop unless
    removal is confirmed.
    """
    try:
        st = os.lstat(run)
    except FileNotFoundError:
        return
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid() or (st.st_dev, st.st_ino) != ident:
        raise Stop("refusing cleanup: the scratch path no longer holds the directory this run created")
    shutil.rmtree(run)
    if os.path.lexists(run):
        raise Stop("cleanup did not remove the scratch directory")


def make_scratch(protected: list[Path]) -> tuple[Path, str]:
    """Create the private, marked scratch directory.

    The placement checks run before anything is created. If any setup step
    after mkdtemp fails, only the directory created here is removed before
    the (redacted) failure propagates; if that removal cannot be confirmed
    the check stops with both reasons.
    """
    base = er.scratch_base()
    er.check_outside(base / "probe", protected)
    run = Path(tempfile.mkdtemp(prefix=SCAN_DIR_PREFIX, dir=base))
    ident = None
    try:
        st = os.lstat(run)
        ident = (st.st_dev, st.st_ino)
        os.chmod(run, 0o700)
        token = secrets.token_hex(16)
        er.write_private(run / er.MARKER, json.dumps({"kind": VERIFY_MARKER_KIND, "token": token}) + "\n")
        for sub in ("evidence", "tools", er.RUN_TMP):
            er.make_private_dir(run / sub)
    except BaseException as exc:
        why = str(exc) if isinstance(exc, Stop) else type(exc).__name__
        try:
            if ident is None:
                raise Stop("the new scratch directory could not be identified")
            _discard_fresh_scratch(run, ident)
        except Exception as cleanup_exc:  # noqa: BLE001 - never leak paths or raw output
            cwhy = str(cleanup_exc) if isinstance(cleanup_exc, Stop) else type(cleanup_exc).__name__
            raise Stop(f"verification scratch setup failed ({why}) and its removal could not be confirmed "
                       f"({cwhy}); the check does not pass") from None
        if isinstance(exc, Stop) or not isinstance(exc, Exception):
            raise
        raise Stop(f"verification scratch setup failed ({why}); scratch removed; the check does not pass") from None
    return run, token


def evidence_scan(run: Path, scanner: Path, repo: Path, files: list[Path], source: Path, real: bool) -> int:
    """Isolated project scan (--path) over the redacted evidence files."""
    identities = er.project_identity(source)
    if real and not identities:
        raise Stop("no project identity (user.name/user.email) is configured to drive the privacy scan")
    context = run / "evidence-scan-context"
    er.make_private_dir(context)
    env, names = er.scanner_env(context, repo.resolve(), identities)
    argv = [sys.executable, "-I", "-B", str(scanner), "--repo", str(repo.resolve()), "--quiet"]
    for var in names:
        argv += ["--identity-env", var]
    argv += ["--path", *[str(f) for f in files]]
    proc = subprocess.run(argv, capture_output=True, env=env, cwd=context, stdin=subprocess.DEVNULL)
    shutil.rmtree(context)
    text = proc.stdout.decode("utf-8", "replace")
    m = re.search(r"scanned ([0-9]+) files", text)
    if proc.returncode != 0 or "PASS: no findings" not in text or not m:
        raise Stop(f"project privacy scan of the handoff evidence did not pass (status {proc.returncode})")
    return int(m.group(1))


# --------------------------------------------------------------------------
# Main check


def expectations(args) -> dict:
    custom = {"expected_tip": args.expected_tip, "commits": args.expect_commits,
              "noreply": args.expect_noreply, "removals": args.expect_removals}
    if not args.synthetic:
        if any(v is not None for v in custom.values()):
            raise Stop("expectation overrides are only allowed with --synthetic")
        return {"expected_tip": er.EXPECTED_PUBLIC_MAIN, "commits": er.EXPECTED_BASELINE_COMMITS,
                "noreply": er.EXPECTED_NOREPLY_COMMITS, "removals": er.EXPECTED_TRAY_REMOVALS}
    if any(v is None for v in custom.values()):
        raise Stop("--synthetic needs --expected-tip and every --expect-* value")
    er.full_oid(custom["expected_tip"], "--expected-tip")
    return custom


def cmd_verify(args) -> int:
    saved = (os.environ.get("TMPDIR"), tempfile.tempdir)
    try:
        return _verify(args)
    finally:
        if saved[0] is None:
            os.environ.pop("TMPDIR", None)
        else:
            os.environ["TMPDIR"] = saved[0]
        tempfile.tempdir = saved[1]


def _verify(args) -> int:
    os.umask(0o077)
    synthetic = bool(args.synthetic)
    expect = expectations(args)
    sanitized_commit = er.full_oid(args.sanitized_commit, "--sanitized-commit")
    sanitized_tree = er.full_oid(args.sanitized_tree, "--sanitized-tree")
    candidate = er.full_oid(args.candidate, "--candidate")
    baseline = expect["expected_tip"]
    source = Path(args.source).resolve() if args.source else er.default_source(HERE)
    if not source.is_dir():
        raise Stop("source repository does not exist")
    protected = er.protected_paths(source, HERE, [])
    want = "SYNTHETIC-READY" if synthetic else "READY"
    if synthetic:
        log("SYNTHETIC expectations: a pass here says nothing about the real handoff")

    # 1. Inputs in the project repository (trusted source of the tools).
    if er.src(source, "cat-file", "-t", sanitized_commit, what="cat-file (sanitized commit)").strip() != b"commit":
        raise Stop("--sanitized-commit is not a commit in the source repository")
    if er.src(source, "rev-parse", f"{sanitized_commit}^{{tree}}").decode().strip() != sanitized_tree:
        raise Stop("--sanitized-tree is not the tree of --sanitized-commit")
    if er.src(source, "cat-file", "-t", baseline, what="cat-file (baseline)").strip() != b"commit":
        raise Stop("the expected public main commit is not in the source repository")
    er.src(source, "merge-base", "--is-ancestor", baseline, sanitized_commit, what="merge-base (baseline ancestry)")
    if er.blob_at(source, sanitized_commit, er.RECIPE_PATH) != (HERE / "exact_rewrite.py").read_bytes():
        raise Stop("this checkout's exact_rewrite.py differs from the recipe in the sanitized tree")
    canonical = er.anchor_url(er.blob_at(source, sanitized_commit, er.TARGET_PATH))
    if not synthetic and not er.CANONICAL_URL_RE.fullmatch(canonical):
        raise Stop("the canonical repositoryUrl is not the expected public HTTPS endpoint form")
    binding = er.audit_binding(source, sanitized_commit, synthetic)
    final_date = er.commit_date(er.src(source, "cat-file", "commit", sanitized_commit))
    trusted = {name: er.blob_at(source, sanitized_commit, path) for name, path in TOOL_COPIES.items()}
    log(f"inputs: sanitized commit {sanitized_commit}, tree {sanitized_tree}, candidate {candidate}, "
        f"expected public main {baseline}")

    # 2. The handoff: real READY, owner-only, exact layout, outside checkouts.
    root = er.handoff_root(args.handoff_root)
    handoff = root / sanitized_commit
    er.check_outside(handoff, protected)
    entries = check_storage(root, handoff)
    check_marker(handoff, sanitized_commit)
    status = (handoff / "evidence" / "status").read_text()
    if status != want + "\n":
        raise Stop(f"handoff status is not {want}")
    if (handoff / "workspace" / "evidence" / "status").read_text() != "OK\n":
        raise Stop("rewrite tool status in the handoff is not OK")
    if (handoff / "final-message.txt").read_bytes() != er.FINAL_MESSAGE:
        raise Stop("final commit message file differs from the fixed message")
    for name in TOOL_COPIES:
        if (handoff / "tools" / name).read_bytes() != trusted[name]:
            raise Stop("a tool copy in the handoff differs from the sanitized tree")
    log(f"ok: {want} handoff, owner-only storage ({entries} entries, no symlinks), marker, exact layout; "
        "tool copies equal the sanitized tree (not executed)")

    before_handoff = handoff_snapshot(handoff)
    before_source = er.state_snapshot(source)

    # 3. Git integrity and refs of the private repository.
    repo = handoff / "workspace" / "repo.git"
    check_repo_config(repo)
    er.fence_candidate_repo(repo)
    refs = workspace_refs(repo)
    result = json.loads((handoff / "evidence" / "result.json").read_text())
    summary = json.loads((handoff / "workspace" / "evidence" / "summary.json").read_text())
    _need(isinstance(result, dict) and isinstance(summary, dict), "handoff evidence is malformed")
    try:
        rewritten = result["candidate"]["rewritten_baseline"]
    except (KeyError, TypeError):
        raise Stop("result.json lacks the candidate record") from None
    expected_refs = {"refs/candidate/rewritten-baseline": rewritten, "refs/candidate/tip": candidate,
                     "refs/original/baseline": baseline, "refs/original/sanitized-commit": sanitized_commit}
    if refs != expected_refs or summary.get("workspace_refs") != expected_refs:
        raise Stop("handoff repository refs are not exactly the expected candidate and recovery refs")
    if er.ws(repo, "rev-parse", f"{candidate}^{{tree}}").decode().strip() != sanitized_tree:
        raise Stop("candidate tree differs from --sanitized-tree")
    log("ok: repository config allowlisted, no active hooks, replacements, grafts, alternates or shallow file; "
        "candidate and recovery refs exact; candidate tree equals --sanitized-tree")

    # 4. Recorded result against the explicit inputs.
    try:
        inputs_ok = result["inputs"] == {
            "baseline": baseline, "sanitized_commit": sanitized_commit, "sanitized_tree": sanitized_tree,
            "canonical_url_sha256": hashlib.sha256(canonical.encode()).hexdigest(), "final_date": final_date,
        }
        head_ok = (result["status"] == want and result["synthetic"] is synthetic and result["mode"] == "handoff"
                   and result["recipe_version"] == er.RECIPE_VERSION
                   and result["preflight"] == {"before": baseline, "after": baseline}
                   and result["candidate"]["tip"] == candidate and result["candidate"]["final"] == candidate)
        summary_ok = (summary["candidate_tip"] == candidate and summary["final_sanitized_tree_commit"] == candidate
                      and summary["candidate_tip_tree"] == sanitized_tree
                      and summary["inputs"]["baseline_commit"] == baseline
                      and summary["inputs"]["sanitized_commit"] == sanitized_commit
                      and summary["inputs"]["sanitized_tree"] == sanitized_tree)
    except (KeyError, TypeError):
        raise Stop("handoff evidence lacks required fields") from None
    _need(inputs_ok, "recorded inputs differ from the explicit inputs, canonical endpoint or final date")
    _need(head_ok, "recorded status, mode, preflight or candidate differs from the explicit inputs")
    _need(summary_ok, "rewrite tool summary differs from the explicit inputs")
    log("ok: recorded inputs, status, preflight tips and candidate match the explicit inputs")

    # 5. Lower-level verifier and the independent checks, with trusted copies.
    run, token = make_scratch(protected)
    try:
        os.environ["TMPDIR"] = str(run / er.RUN_TMP)
        tempfile.tempdir = str(run / er.RUN_TMP)
        tool = run / "tools" / "rewrite_history.py"
        scanner = run / "tools" / "privacy_scan.py"
        er.write_private(tool, trusted["rewrite_history.py"])
        er.write_private(scanner, trusted["privacy_scan.py"])
        child_env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
        proc = subprocess.run([sys.executable, "-I", "-B", str(tool), "verify", "--workspace",
                               str(handoff / "workspace"), "--baseline", baseline, "--sanitized-tree", sanitized_tree,
                               "--candidate", candidate], capture_output=True, cwd=run, stdin=subprocess.DEVNULL,
                              env=child_env)
        if proc.returncode != 0:
            raise Stop(f"rewrite_history.py verify (trusted copy) failed with status {proc.returncode}")
        log("ok: rewrite_history.py verify (trusted copy from the sanitized tree) passed")

        rows_text = (handoff / "workspace" / "evidence" / "mapping.tsv").read_text().splitlines()
        if not rows_text or rows_text[0] != "old\tnew\tstatus":
            raise Stop("mapping has an unexpected header")
        rows = [tuple(r.split("\t")) for r in rows_text[1:]]
        _need(all(len(r) == 3 for r in rows), "mapping has a malformed row")
        _need(rows[-1][0] == "-" and rows[-1][1:] == (candidate, "final-sanitized-tree"),
              "mapping's last row is not the final sanitized-tree commit")
        checked = er.independent_checks(repo, {**result["inputs"], "canonical_url": canonical}, summary, rows, expect)
        if checked["facts"] != result.get("facts"):
            raise Stop("recorded counts differ from the independent checks")
        if [list(p) for p in checked["changed"]] != result.get("changed"):
            raise Stop("recorded changed-commit list differs from the mapping")
        if checked["checks"] != result.get("checks"):
            raise Stop("recorded check list differs from the independent checks")
        if checked["rewritten_baseline"] != rewritten:
            raise Stop("recorded rewritten baseline differs from the mapping")
        history_rows = [r for r in rows if r[2] in ("changed", "unchanged")]
        _need([o for o, _, _ in history_rows] == er.ws(repo, "rev-list", "--topo-order", "--reverse", baseline)
              .decode().split(), "mapping rows are not in baseline topological order")
        for line in checked["checks"]:
            log(f"ok: {line}")
        f = checked["facts"]
        log(f"ok: {len(rows) - 1} baseline rows one-to-one plus the final row; {f['changed_baseline_ids']} changed, "
            f"{f['unchanged_baseline_ids']} unchanged, {f['tray_comment_removals']} comment removals, "
            f"{f['signed_changed_commits']} signed changed commits")

        # 6. Isolated project privacy scans (history and evidence files).
        stored = (handoff / "evidence" / "history-scan.txt").read_text("utf-8", "replace")
        m = HISTORY_SCAN_RE.search(stored)
        hs = result.get("history_scan") or {}
        if not m or "PASS: no findings" not in stored or int(m.group(1)) != hs.get("history_objects") \
                or hs.get("findings") != 0 or hs.get("exit_status") != 0:
            raise Stop("recorded history scan is not a clean pass matching result.json")
        scan = er.history_scan(run, scanner, repo, candidate, source, not synthetic)
        if scan["history_objects"] != hs["history_objects"]:
            raise Stop("fresh history scan covered a different number of objects than recorded")
        evidence_files = [handoff / er.MARKER, handoff / "final-message.txt",
                          *[handoff / "evidence" / n for n in sorted(EVIDENCE_FILES)],
                          *[handoff / "workspace" / "evidence" / n for n in sorted(WORKSPACE_EVIDENCE)]]
        scanned_files = evidence_scan(run, scanner, repo, evidence_files, source, not synthetic)
        log(f"ok: isolated project privacy scan of candidate history passed ({scan['history_objects']} objects, "
            f"0 findings); evidence files passed ({scanned_files} files)")

        # 7. Protection record, inventory and brief.
        protection = result.get("protection")
        _need(isinstance(protection, dict), "protection record is missing")
        _need(result.get("cutover_stop_conditions") == er.cutover_stop_conditions(protection),
              "recorded stop conditions do not follow from the protection record")
        if synthetic:
            _need(protection.get("source") == "not observed (synthetic remote)",
                  "a synthetic handoff claims an observed protection state")
        history = {o: (s, n) for o, n, s in history_rows}
        retention = check_retention(result.get("retention"), history, synthetic, binding)
        local = check_local_inventory(result.get("local_refs"), checked["changed"])
        log(f"ok: retention inventory bound to the audit: {retention['runs_with_verified_head']} of "
            f"{retention['runs_recorded']} run handles with verified heads, artifact {retention['artifact']} "
            f"(recorded expiry {retention['artifact_recorded_expiry']}); local old-ID groups consistent "
            f"({local['groups']} groups)")
        brief_items = check_brief((handoff / "evidence" / "cutover-brief.md").read_text(), result)
        log(f"ok: cutover brief equals the rendering of the verified result ({len(brief_items)} named items)")

        # 8. Nothing private in what this check reports, nothing changed.
        private = {str(source), str(root), str(handoff), str(Path.home()), str(run)}
        for name in ("result.json", "cutover-brief.md", "history-scan.txt"):
            text = (handoff / "evidence" / name).read_text("utf-8", "replace")
            if any(p and p != "/" and p in text for p in private):
                raise Stop("handoff evidence contains a local path")
        now_local = er.local_old_id_refs(source, checked["changed"])
    finally:
        try:
            er.remove_owned(run, VERIFY_MARKER_KIND, token=token)
        except Exception as exc:  # noqa: BLE001
            why = str(exc) if isinstance(exc, Stop) else type(exc).__name__
            raise Stop(f"verification scratch could not be removed ({why}); the check does not pass") from None

    if handoff_snapshot(handoff) != before_handoff:
        raise Stop("the handoff changed during verification")
    if er.state_snapshot(source) != before_source:
        raise Stop("source refs, HEAD or worktrees changed during verification")
    log("ok: handoff and project repository unchanged; verification scratch removed")

    out = {
        "status": "SYNTHETIC-VERIFIED" if synthetic else "VERIFIED",
        "synthetic": synthetic,
        "handoff_status": want,
        "inputs": {"sanitized_commit": sanitized_commit, "sanitized_tree": sanitized_tree, "candidate": candidate,
                   "expected_public_main": baseline},
        "candidate": {"tip": candidate, "rewritten_baseline": rewritten},
        "facts": checked["facts"],
        "history_scan": {"history_objects": scan["history_objects"], "findings": 0},
        "evidence_files_scanned": scanned_files,
        "protection_recorded": {k: protection.get(k) for k in ("branch_protected", "ruleset_rules",
                                                                "observation", "comparison_sha256")},
        "hosted_metadata": retention,
        "local_old_id_refs": {"recorded": local, "now_retaining_refs": now_local["total"],
                              "now_matches_recorded": now_local == result["local_refs"]},
        "network_reads": 0,
    }
    print(json.dumps(out, sort_keys=True))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--sanitized-commit", required=True, help="full ID of the handoff's sanitized commit")
    parser.add_argument("--sanitized-tree", required=True, help="full ID of its tree")
    parser.add_argument("--candidate", required=True, help="full ID of the replacement tip recorded in the handoff")
    parser.add_argument("--handoff-root", help="default: $XDG_STATE_HOME or ~/.local/state, plus /"
                        + er.HANDOFF_DIRNAME)
    parser.add_argument("--source", help="project repository, read only (default: the repository holding this file)")
    parser.add_argument("--synthetic", action="store_true", help="TESTS ONLY: verify a SYNTHETIC-READY handoff")
    parser.add_argument("--expected-tip", help="TESTS ONLY (with --synthetic)")
    parser.add_argument("--expect-commits", type=int, help="TESTS ONLY (with --synthetic)")
    parser.add_argument("--expect-noreply", type=int, help="TESTS ONLY (with --synthetic)")
    parser.add_argument("--expect-removals", type=int, help="TESTS ONLY (with --synthetic)")
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return cmd_verify(args)
    except Stop as exc:
        print(f"verify-handoff: STOP: {exc}", file=sys.stderr)
        return 3
    except Exception as exc:  # noqa: BLE001 - never leak paths or raw output
        print(f"verify-handoff: STOP: internal error ({type(exc).__name__})", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
