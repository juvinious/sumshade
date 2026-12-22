#!/usr/bin/env python3
"""Run scripts/check-privacy.sh in a controlled, CI-like environment (redacted).

The target's own, unmodified wrapper is run as two pairs in one physical
checkout with one environment. Within each pair only SUMSHADE_PRIVACY_FORBID
changes:

  ci       SUMSHADE_PRIVACY_FORBID is the exact physical checkout root, as the
           linux-archive CI job sets it to the build workspace.
  control  the same environment with only SUMSHADE_PRIVACY_FORBID omitted.

  wrapper pair  bash ./scripts/check-privacy.sh                    (CI argv)
  tree pair     bash ./scripts/check-privacy.sh --skip-self-tests  (tracked-tree
                phase on its own, so it is reported even when self-tests fail)

Both pairs use synthetic login, home and Git identities and no user or system
Git configuration. Where an unprivileged user+UTS namespace is available a
synthetic host name is also set; otherwise the host name stays ambient and the
report says so without printing it.

Target checkout:

  (default)       this checkout, as it is (HEAD may include this driver)
  --baseline REV  an isolated scratch clone of REV in a temporary directory,
                  detached at REV with no remote configured; the scratch is
                  deleted afterwards. Neither this checkout's tracked files nor
                  any ref is changed. The clone sits at <tmp>/work/sumshade/sumshade,
                  the shape of a GitHub-hosted workspace; --scratch-parent DIR
                  places <tmp> below DIR instead of the system temp directory.
                  Use this to exercise an exact revision
                  that does not contain the driver, e.g.

      python3 scripts/check-privacy-ci.py --expect report \\
          --baseline 23dd42128bf9cd0a23dfaaacd57a1c0b0c678191

Expectations:

  --expect pass       (default) both pairs pass on a clean, exact revision
  --expect report     report only; exit 0 when every run executed
  --expect reproduce  the ci tracked-tree scan reports local_identity

Child output is captured and reduced to fixed tokens: revision, phase, test
counts, exit status and allowlisted finding-category counts. Raw values,
paths, matched lines, tracebacks and the environment are never printed. Any
unexpected error is reported as a fixed BLOCKED status.

Category lines inside unittest failure messages are only *candidates*: the
self-tests embed captured scanner output in assertion messages, including
tests that expect local_identity. Such lines therefore never count as a
reproduction; only the scanner summary of the wrapper's tracked-tree phase
does. Missing summaries are reported as inconclusive, not as absence.

Exit status: 0 expectation met, 1 expectation not met, 2 setup blocked.
"""

import argparse
import ast
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

PROG = "check-privacy-ci"
# Synthetic identities are assembled at run time so that the tracked tree never
# contains them literally (the scanner flags the current login in tracked files).
SYNTH_USER = "-".join(("ci", "synthetic", "runner"))
SYNTH_HOST = "-".join(("ci", "synthetic", "host"))
SYNTH_GIT_NAME = " ".join(("CI", "Synthetic", "Builder"))
SYNTH_GIT_EMAIL = SYNTH_USER + "@" + "example.invalid"

CATEGORIES = ("archive_metadata", "commit_identity", "contact_email", "credential",
              "local_identity", "personal_home_path", "private_network", "scm_ssh_remote")
UNITTEST_LABELS = {"failures": "failures", "errors": "errors", "skipped": "skipped",
                   "expected failures": "expected_failures",
                   "unexpected successes": "unexpected_successes"}
CHILD_TIMEOUT = 3600

BLOCKED = {
    "usage": "invalid arguments (values withheld)",
    "tool": "a required tool (bash, python3 or git) is not on PATH",
    "not-git": "the driver is not inside a Git checkout",
    "revision": "the requested revision does not resolve to a commit (value withheld)",
    "scratch": "could not create the isolated scratch checkout",
    "target": "the target checkout has no scripts/check-privacy.sh",
    "head": "the target HEAD is not a valid commit",
    "env": "could not prepare the synthetic environment",
    "internal": "internal error (details withheld)",
}

RE_HEX40 = re.compile(r"[0-9a-f]{40}")
RE_LOGIN = re.compile(r"[a-z_][a-z0-9_-]{0,31}")
RE_RAN = re.compile(r"^Ran (\d+) tests? in [0-9.]+s$", re.M)
RE_UT_RESULT = re.compile(r"^(OK|FAILED)(?: \(([a-z =0-9,]*)\))?$", re.M)
RE_UT_HEADER = re.compile(r"^(FAIL|ERROR): ([A-Za-z_][A-Za-z0-9_]*) \(", re.M)
RE_SEPARATOR = re.compile(r"^(?:={70}|-{70})$", re.M)
RE_TRACKED_MARK = re.compile(r"^check-privacy\.sh: tracked tree at [0-9a-f]{4,40}$")
RE_CAT_LINE = re.compile(r"^privacy_scan: ([a-z_]+): (\d+) \(")
RE_SCAN_FAIL = re.compile(r"^privacy_scan: FAIL: (\d+) finding\(s\)$")
RE_LI_SUMMARY = re.compile(r"^privacy_scan: local_identity: \d+ \(", re.M)
WRAPPER_SELF_FAIL = "check-privacy.sh: FAIL: privacy scanner self-tests failed."
WRAPPER_FIND_FAIL = "check-privacy.sh: FAIL: privacy findings reported above (redacted)."
WRAPPER_PASS = "check-privacy.sh: PASS"
SELF_TEST_HEADER = "check-privacy.sh: scanner self-tests (synthetic fixtures)"


class Blocked(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code if code in BLOCKED else "internal"


class Parser(argparse.ArgumentParser):
    def error(self, message):  # never echo the offending value
        raise Blocked("usage")


def say(text):
    print(f"{PROG}: {text}", flush=True)


# ---------------------------------------------------------------------------
# Environment and Git helpers.


def probe_env():
    env = {k: os.environ[k] for k in ("PATH",) if k in os.environ}
    env.update(LANG="C.UTF-8", LC_ALL="C.UTF-8", GIT_CONFIG_NOSYSTEM="1",
               GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT="0", GIT_ADVICE="0")
    return env


def git(root, *args):
    try:
        proc = subprocess.run(["git", "-C", str(root), *args], capture_output=True,
                              env=probe_env(), check=False, timeout=600)
    except (OSError, subprocess.SubprocessError):
        return 127, ""
    return proc.returncode, proc.stdout.decode("utf-8", "replace").strip()


def tool_path():
    dirs = []
    for tool in ("bash", "python3", "git"):
        found = shutil.which(tool)
        if not found:
            raise Blocked("tool")
        d = str(Path(found).parent)
        if d not in dirs:
            dirs.append(d)
    for d in ("/usr/local/bin", "/usr/bin", "/bin"):
        if d not in dirs:
            dirs.append(d)
    return os.pathsep.join(dirs)


def base_env(tmp, path, login):
    home = tmp / "home" / login
    try:
        home.mkdir(parents=True)
        (tmp / "xdg").mkdir()
        (tmp / "tmp").mkdir()
        gitconfig = tmp / "gitconfig"
        gitconfig.write_text(f"[user]\n\tname = {SYNTH_GIT_NAME}\n\temail = {SYNTH_GIT_EMAIL}\n")
    except OSError:
        raise Blocked("env") from None
    return {
        "PATH": path,
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "HOME": str(home),
        "USER": login,
        "LOGNAME": login,
        "XDG_CONFIG_HOME": str(tmp / "xdg"),
        "TMPDIR": str(tmp / "tmp"),
        "CI": "true",
        "GITHUB_ACTIONS": "true",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": str(gitconfig),
        # Command-scoped config overrides any repository-local identity too.
        "GIT_CONFIG_COUNT": "2",
        "GIT_CONFIG_KEY_0": "user.name",
        "GIT_CONFIG_VALUE_0": SYNTH_GIT_NAME,
        "GIT_CONFIG_KEY_1": "user.email",
        "GIT_CONFIG_VALUE_1": SYNTH_GIT_EMAIL,
        "GIT_AUTHOR_NAME": SYNTH_GIT_NAME,
        "GIT_AUTHOR_EMAIL": SYNTH_GIT_EMAIL,
        "GIT_COMMITTER_NAME": SYNTH_GIT_NAME,
        "GIT_COMMITTER_EMAIL": SYNTH_GIT_EMAIL,
        "GIT_TERMINAL_PROMPT": "0",
        "PYTHONDONTWRITEBYTECODE": "1",
    }


def host_prefix(env):
    """Return (argv prefix that sets a synthetic host name, mode token)."""
    unshare = shutil.which("unshare", path=env["PATH"])
    if not unshare:
        return [], "ambient(unshare-missing)"
    prefix = [unshare, "--user", "--map-root-user", "--uts", "sh", "-c",
              'hostname "$0" && exec "$@"', SYNTH_HOST]
    try:
        probe = subprocess.run([*prefix, "hostname"], capture_output=True, env=env,
                               check=False, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return [], "ambient(namespace-unavailable)"
    if probe.returncode == 0 and probe.stdout.decode("utf-8", "replace").strip() == SYNTH_HOST:
        return prefix, "synthetic(user+uts-namespace)"
    return [], "ambient(namespace-not-permitted)"


def make_scratch(root, oid, parent):
    """Clone the repository into an isolated scratch checkout detached at oid."""
    # Mirror the shape of a GitHub-hosted workspace: <work>/<repo>/<repo>.
    dest = parent / "work" / "sumshade" / "sumshade"
    try:
        dest.parent.mkdir(parents=True)
    except OSError:
        raise Blocked("scratch") from None
    steps = (
        ["git", "clone", "--quiet", "--shared", "--no-checkout", "--", str(root), str(dest)],
        ["git", "-C", str(dest), "checkout", "--quiet", "--detach", oid],
        ["git", "-C", str(dest), "remote", "remove", "origin"],
    )
    for argv in steps:
        try:
            proc = subprocess.run(argv, capture_output=True, env=probe_env(), check=False,
                                  timeout=600)
        except (OSError, subprocess.SubprocessError):
            raise Blocked("scratch") from None
        if proc.returncode != 0:
            raise Blocked("scratch")
    return dest


def inspect_target(target):
    rc, head = git(target, "rev-parse", "--verify", "--quiet", "HEAD^{commit}")
    if rc != 0 or not RE_HEX40.fullmatch(head):
        raise Blocked("head")
    git(target, "update-index", "-q", "--refresh")
    rc1, status = git(target, "status", "--porcelain=v1", "--untracked-files=no",
                      "--ignore-submodules=none")
    rc2, _ = git(target, "diff", "--quiet", "HEAD", "--")
    clean = rc1 == 0 and status == "" and rc2 == 0
    rc3, has_driver = git(target, "ls-files", "--", "scripts/check-privacy-ci.py")
    return head, clean, rc3 == 0 and has_driver != ""


def tracked_test_names(target):
    """Test method names defined in the target's tracked privacy tests (allowlist)."""
    names = set()
    try:
        tree = ast.parse((target / "tests" / "privacy" / "test_privacy_scan.py").read_bytes())
    except (OSError, SyntaxError, ValueError):
        return names
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_"):
            names.add(node.name)
    return names


# ---------------------------------------------------------------------------
# Output reduction. Only fixed tokens, integers and allowlisted names leave here.


def parse_unittest(err, allowed_names):
    res = {"status": "missing", "run": None, "counts": {}, "unknown_labels": 0,
           "failed_tests": [], "unlisted_failed_tests": 0, "li_candidate_blocks": 0}
    ran = RE_RAN.findall(err)
    if ran:
        res["run"] = int(ran[-1])
    results = RE_UT_RESULT.findall(err)
    if results:
        status, inner = results[-1]
        res["status"] = status
        for item in filter(None, (s.strip() for s in inner.split(","))):
            label, _, value = item.rpartition("=")
            if label in UNITTEST_LABELS and value.isdigit():
                res["counts"][UNITTEST_LABELS[label]] = int(value)
            else:
                res["unknown_labels"] += 1
    headers = list(RE_UT_HEADER.finditer(err))
    for i, m in enumerate(headers):
        name = m.group(2)
        if name in allowed_names:
            res["failed_tests"].append(name)
        else:
            res["unlisted_failed_tests"] += 1
        end = headers[i + 1].start() if i + 1 < len(headers) else len(err)
        block = err[m.end():end]
        if RE_LI_SUMMARY.search(block):
            res["li_candidate_blocks"] += 1
    return res


def parse_tracked(out, err, exit_code):
    """Reduce the wrapper's own tracked-tree phase (stdout after its marker line)."""
    lines = out.splitlines()
    idx = next((i for i, line in enumerate(lines) if RE_TRACKED_MARK.fullmatch(line)), None)
    if idx is None:
        return {"reached": False}
    res = {"reached": True, "result": "inconclusive", "categories": {}, "unknown_categories": 0}
    declared = None
    passed = False
    for line in lines[idx + 1:]:
        if line.startswith("check-privacy.sh: "):
            break  # next wrapper phase
        m = RE_CAT_LINE.match(line)
        if m:
            if m.group(1) in CATEGORIES:
                res["categories"][m.group(1)] = res["categories"].get(m.group(1), 0) + int(m.group(2))
            else:
                res["unknown_categories"] += 1
            continue
        m = RE_SCAN_FAIL.match(line)
        if m:
            declared = int(m.group(1))
        elif line == "privacy_scan: PASS: no findings":
            passed = True
    if passed and not res["categories"] and declared is None:
        res["result"] = "PASS"
    elif declared is not None and not res["unknown_categories"] \
            and sum(res["categories"].values()) == declared and declared > 0:
        res["result"] = "FAIL"
    elif "privacy_scan: cannot scan input (" in err:
        res["result"] = "scan-error"
    return res


def summarize(exit_code, out, err, allowed_names, timed_out=False):
    out_lines = [line for line in out.splitlines() if line.strip()]
    err_lines = [line for line in err.splitlines() if line.strip()]
    last_err = err_lines[-1] if err_lines else ""
    last_out = out_lines[-1] if out_lines else ""
    res = {"exit": "timeout" if timed_out else exit_code}
    if timed_out:
        res["phase"] = "timeout"
    elif exit_code == 0 and last_out == WRAPPER_PASS:
        res["phase"] = "pass"
    elif exit_code == 1 and last_err == WRAPPER_SELF_FAIL:
        res["phase"] = "self-tests"
    elif exit_code == 1 and last_err == WRAPPER_FIND_FAIL:
        res["phase"] = "tracked-tree"
    elif exit_code == 2:
        res["phase"] = "usage-or-error"
    else:
        res["phase"] = "other"
    if out_lines and out_lines[0] == SELF_TEST_HEADER:
        # unittest writes to stderr; the wrapper's own phases write to stdout.
        res["unittest"] = parse_unittest(err, allowed_names)
    res["tracked"] = parse_tracked(out, err, exit_code)
    return res


def run_wrapper(argv, prefix, cwd, env, allowed_names):
    try:
        proc = subprocess.run([*prefix, *argv], cwd=str(cwd), env=env, capture_output=True,
                              check=False, timeout=CHILD_TIMEOUT)
    except subprocess.TimeoutExpired:
        return summarize(None, "", "", allowed_names, timed_out=True)
    except (OSError, subprocess.SubprocessError):
        return {"exit": "not-run", "phase": "not-run", "tracked": {"reached": False}}
    return summarize(proc.returncode, proc.stdout.decode("utf-8", "replace"),
                     proc.stderr.decode("utf-8", "replace"), allowed_names)


def fmt_counts(counts):
    return ",".join(f"{k}:{v}" for k, v in sorted(counts.items())) or "none"


def fmt(label, shown, res):
    parts = [f"{label}: argv=[{shown}]", f"exit={res['exit']}", f"phase={res['phase']}"]
    ut = res.get("unittest")
    if ut is not None:
        parts.append(f"self-tests={ut['status']} run={ut['run'] if ut['run'] is not None else 'unknown'}"
                     f" counts={fmt_counts(ut['counts'])}")
        if ut["unknown_labels"]:
            parts.append(f"unlisted-count-labels={ut['unknown_labels']}")
        if ut["failed_tests"]:
            parts.append("failed-tests=" + ",".join(sorted(ut["failed_tests"])))
        if ut["unlisted_failed_tests"]:
            parts.append(f"unlisted-failed-tests={ut['unlisted_failed_tests']}")
        parts.append(f"local_identity-candidate-blocks={ut['li_candidate_blocks']}")
    tr = res["tracked"]
    if tr["reached"]:
        parts.append(f"tracked={tr['result']} categories={fmt_counts(tr['categories'])}")
        if tr["unknown_categories"]:
            parts.append(f"unlisted-categories={tr['unknown_categories']}")
    else:
        parts.append("tracked=not-reached")
    return " ".join(parts)


def tracked_li(res):
    """local_identity count from a conclusive tracked-tree summary, else None."""
    tr = res["tracked"]
    if not tr["reached"] or tr["result"] not in ("PASS", "FAIL"):
        return None
    return tr["categories"].get("local_identity", 0)


def verdict(results):
    w_ci, w_ctl = results["wrapper"]["ci"], results["wrapper"]["control"]
    t_ci, t_ctl = results["tree"]["ci"], results["tree"]["control"]
    li_ci = tracked_li(t_ci)
    if li_ci is None:
        li_ci = tracked_li(w_ci)
    li_ctl = tracked_li(t_ctl)
    if li_ctl is None:
        li_ctl = tracked_li(w_ctl)

    if li_ci is None:
        tree_text = "tracked-tree local_identity: inconclusive (no conclusive ci scanner summary)"
        tree_repro = False
    elif li_ci > 0:
        if li_ctl == 0:
            attr = "absent in control (attributable to the forbidden checkout path)"
        elif li_ctl is None:
            attr = "control inconclusive"
        else:
            attr = "also present in control (not attributable to the forbidden path alone)"
        tree_text = f"tracked-tree local_identity: reproduced, ci={li_ci}; {attr}"
        tree_repro = True
    else:
        tree_text = "tracked-tree local_identity: not reproduced (ci summary has none)"
        tree_repro = False

    ut = w_ci.get("unittest")
    if w_ci["phase"] == "self-tests" and ut is not None:
        ctl_failed = set((w_ctl.get("unittest") or {}).get("failed_tests", []))
        ci_only = sorted(set(ut["failed_tests"]) - ctl_failed)
        self_text = ("self-tests: unittest failure in ci run; local_identity inconclusive "
                     f"(candidate blocks={ut['li_candidate_blocks']}, ci-only failing tests="
                     f"{','.join(ci_only) or 'none'}; category lines in assertion messages are "
                     "not attributable)")
    elif w_ci["phase"] == "pass":
        self_text = "self-tests: passed in ci wrapper run"
    elif ut is not None and ut["status"] == "OK":
        self_text = "self-tests: passed in ci wrapper run"
    else:
        self_text = f"self-tests: no conclusive unittest result (ci wrapper phase {w_ci['phase']})"
    return tree_repro, tree_text, self_text


# ---------------------------------------------------------------------------


def run(argv):
    ap = Parser(prog="check-privacy-ci.py", description=__doc__.split("\n\n")[0],
                formatter_class=argparse.RawDescriptionHelpFormatter,
                epilog="\n\n".join(__doc__.split("\n\n")[1:]))
    ap.add_argument("--expect", choices=("pass", "report", "reproduce"), default="pass")
    ap.add_argument("--login", default=SYNTH_USER, metavar="NAME",
                    help="login name for every run (default: a synthetic name). Never printed.")
    ap.add_argument("--baseline", metavar="REV",
                    help="run against an isolated scratch clone detached at REV (never printed; "
                         "the resolved commit is reported)")
    ap.add_argument("--scratch-parent", metavar="DIR",
                    help="with --baseline: create the scratch clone below DIR instead of the "
                         "system temporary directory (never printed; removed afterwards)")
    args = ap.parse_args(argv)
    if not RE_LOGIN.fullmatch(args.login):
        raise Blocked("usage")
    if args.scratch_parent is not None and args.baseline is None:
        raise Blocked("usage")

    here = Path(__file__).resolve().parent.parent
    path = tool_path()
    rc, top = git(here, "rev-parse", "--show-toplevel")
    if rc != 0 or not top:
        raise Blocked("not-git")
    repo_root = Path(os.path.realpath(top))

    cleanup = []
    try:
        results, exact = run_in(args, path, repo_root, cleanup)
    finally:
        for d in cleanup:
            shutil.rmtree(d, ignore_errors=True)
    return finish(args, results, exact)


def run_in(args, path, repo_root, cleanup):
    with tempfile.TemporaryDirectory(prefix="privacy-ci-") as tmpdir:
        tmp = Path(os.path.realpath(tmpdir))
        if args.baseline is not None:
            rc, oid = git(repo_root, "rev-parse", "--verify", "--quiet", "--end-of-options",
                          args.baseline + "^{commit}")
            if rc != 0 or not RE_HEX40.fullmatch(oid):
                raise Blocked("revision")
            if args.scratch_parent is not None:
                sp = Path(args.scratch_parent)
                if not sp.is_dir():
                    raise Blocked("usage")
                scratch_tmp = tempfile.mkdtemp(prefix="privacy-ci-scratch-", dir=str(sp))
                cleanup.append(scratch_tmp)
                scratch_parent = Path(os.path.realpath(scratch_tmp))
            else:
                scratch_parent = tmp / "scratch"
                scratch_parent.mkdir()
            target = Path(os.path.realpath(make_scratch(repo_root, oid, scratch_parent)))
            mode = "isolated-scratch-clone"
        else:
            oid = None
            target = repo_root
            mode = "this-checkout"
        if not (target / "scripts" / "check-privacy.sh").is_file():
            raise Blocked("target")
        head, clean, has_driver = inspect_target(target)
        exact = clean and (oid is None or head == oid)
        say(f"target={mode} revision={head} tracked_files_clean={'yes' if clean else 'no'} "
            f"exact_revision_evidence={'yes' if exact else 'no'} "
            f"driver_in_tracked_tree={'yes' if has_driver else 'no'}")
        allowed = tracked_test_names(target)

        (tmp / "env").mkdir()
        env = base_env(tmp / "env", path, args.login)
        prefix, host_mode = host_prefix(env)
        login_mode = "synthetic-default" if args.login == SYNTH_USER else "override"
        say(f"identities login={login_mode} home=synthetic git=synthetic "
            f"git_config=no-user/system host={host_mode} same_env_and_checkout_per_pair=yes")

        pairs = (("wrapper", ["bash", "./scripts/check-privacy.sh"]),
                 ("tree", ["bash", "./scripts/check-privacy.sh", "--skip-self-tests"]))
        results = {}
        for pair, argv_w in pairs:
            results[pair] = {}
            for name in ("ci", "control"):
                run_env = dict(env)
                if name == "ci":
                    run_env["SUMSHADE_PRIVACY_FORBID"] = str(target)
                    shown = "SUMSHADE_PRIVACY_FORBID=<exact physical checkout root> " + " ".join(argv_w)
                else:
                    shown = " ".join(argv_w)
                res = run_wrapper(argv_w, prefix, target, run_env, allowed)
                results[pair][name] = res
                say(fmt(f"{pair}/{name}", shown, res))
    return results, exact


def finish(args, results, exact):
    tree_repro, tree_text, self_text = verdict(results)
    for pair in ("wrapper", "tree"):
        ci, ctl = results[pair]["ci"], results[pair]["control"]
        differs = "yes" if (ci["exit"], ci["phase"]) != (ctl["exit"], ctl["phase"]) else "no"
        say(f"{pair}: ci-vs-control (exit,phase only) differ={differs}")
    say(f"verdict: {self_text}")
    say(f"verdict: {tree_text}")

    executed = all(r["exit"] not in ("not-run", "timeout")
                   for pair in results.values() for r in pair.values())
    if args.expect == "report":
        ok = executed
    elif args.expect == "reproduce":
        ok = executed and tree_repro
    else:
        ok = exact and all(r["exit"] == 0 and r["phase"] == "pass"
                           for pair in results.values() for r in pair.values())
    say(f"{'PASS' if ok else 'FAIL'} (expect={args.expect})")
    return 0 if ok else 1


def main(argv=None):
    try:
        return run(sys.argv[1:] if argv is None else argv)
    except Blocked as exc:
        say(f"BLOCKED: {BLOCKED[exc.code]}")
        return 2
    except SystemExit as exc:  # argparse --help
        if exc.code in (0, None):
            return 0
        say(f"BLOCKED: {BLOCKED['usage']}")
        return 2
    except KeyboardInterrupt:
        say("BLOCKED: interrupted")
        return 2
    except BaseException:  # noqa: BLE001 - fail closed without a traceback
        try:
            say(f"BLOCKED: {BLOCKED['internal']}")
        except BaseException:  # noqa: BLE001
            pass
        return 2


if __name__ == "__main__":
    sys.exit(main())
