#!/usr/bin/env python3
"""Synthetic tests for exact_rewrite.py.

Every repository here is fabricated under a private temporary directory: a
synthetic "public" bare repository stands in for public main and is only
read. No project repository, ref, private value or network endpoint is used.
Leak-shaped values are assembled at runtime so this shipped file stays clean
for the project scanner and the rewrite tool's guard.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
RECIPE = HERE / "exact_rewrite.py"
sys.path.insert(0, str(HERE))
import exact_rewrite as er  # noqa: E402
from test_rewrite_history import README, TRAY, Fixture, base_env, tray  # noqa: E402

NOREPLY = ("example-person", "1000+example-person@users.noreply.github.com")
TOOLBOT = ("Waywr", "waywr" + "@" + "localhost")
SANITIZED_FILES = {
    er.RECIPE_PATH: RECIPE,
    er.TOOL_PATH: HERE / "rewrite_history.py",
    er.SCANNER_PATH: ROOT / "scripts" / "privacy_scan.py",
}


def private_ip() -> str:
    return ".".join(("10", "20", "30", "40"))


class RecipeTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="exact-rewrite-test-"))
        os.chmod(self.tmp, 0o700)
        self.scratch_tmp = self.tmp / "scratch-tmp"
        self.scratch_tmp.mkdir(mode=0o700)
        self.handoff_root = self.tmp / "handoff-root"
        self.src = Fixture(self.tmp)
        self.build_history()
        self.public = self.tmp / "public.git"
        subprocess.run(["git", "init", "-q", "--bare", str(self.public)], check=True, env=base_env())
        self.set_public(self.baseline)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    # Synthetic history: noreply and tool identities, a merge, two tray.cpp
    # versions with the comment, descendants, and two intermediate commits.
    def build_history(self, leak_message=False, sanitized_extra=None, recipe_bytes=None):
        s = self.src
        c0 = s.commit({"README.md": README}, "Initial commit\n", author=NOREPLY)
        c1 = s.commit({"README.md": README, TRAY: tray(1)}, "Add tray\n", parents=[c0], author=NOREPLY)
        side = s.commit({"README.md": README, "docs/a.md": b"A\n"}, "Docs\n", parents=[c0], author=TOOLBOT)
        c2 = s.commit({"README.md": README, TRAY: tray(2)}, "Tune tray\n", parents=[c1], author=NOREPLY)
        msg = f"Merge docs\n\nBuilt on {private_ip()}\n" if leak_message else "Merge docs\n"
        m = s.commit({"README.md": README, TRAY: tray(2), "docs/a.md": b"A\n"}, msg, parents=[c2, side], author=TOOLBOT)
        c3 = s.commit({"README.md": README, TRAY: tray(3), "docs/a.md": b"A\n"}, "Tray 3\n", parents=[m], author=NOREPLY)
        self.baseline = c3
        self.counts = {"commits": 6, "noreply": 4, "removals": 3, "changed": 4}
        files = {"README.md": README, TRAY: tray(3, ""), "docs/a.md": b"A\n"}
        w1 = s.commit({**files, "WIP.md": b"wip\n"}, "Worker\n", parents=[c3], author=NOREPLY)
        w2 = s.commit(files, "Integrate\n", parents=[w1], author=TOOLBOT)
        for path, real in SANITIZED_FILES.items():
            data = real.read_bytes()
            if recipe_bytes is not None and path == er.RECIPE_PATH:
                data = recipe_bytes
            files[path] = ("100755", data)
        files.update(sanitized_extra or {})
        self.sanitized = s.commit(files, "Add recipe\n", parents=[w2], author=NOREPLY)
        self.sanitized_tree = s.tree_of(self.sanitized)
        s.set_ref("refs/heads/main", self.sanitized)
        s.set_ref("refs/heads/old", c3)

    def set_public(self, oid):
        subprocess.run(
            ["git", f"--git-dir={self.public}", "fetch", "-q", str(self.src.path), f"+{oid}:refs/heads/main"],
            check=True, env=base_env(), capture_output=True,
        )

    def refs(self, git_dir_args):
        return subprocess.run(
            ["git", *git_dir_args, "for-each-ref", "--format=%(objectname) %(refname)"],
            capture_output=True, check=True, env=base_env(),
        ).stdout

    def args(self, mode="scratch", **over):
        c = {**self.counts, **over}
        argv = [
            mode, "--sanitized-commit", over.get("commit", self.sanitized),
            "--sanitized-tree", over.get("tree", self.sanitized_tree),
            "--source", str(self.src.path),
            "--synthetic-remote", str(self.public), "--expected-tip", over.get("tip", self.baseline),
            "--expect-commits", str(c["commits"]), "--expect-noreply", str(c["noreply"]),
            "--expect-removals", str(c["removals"]),
        ]
        if mode == "handoff":
            argv += ["--handoff-root", str(over.get("root", self.handoff_root))]
        return argv

    def run_recipe(self, argv):
        env = {**base_env(), "TMPDIR": str(self.scratch_tmp)}
        return subprocess.run([sys.executable, "-B", str(RECIPE), *argv], capture_output=True, text=True, env=env)

    def run_inprocess(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, {"TMPDIR": str(self.scratch_tmp)}), mock.patch.object(
            er.tempfile, "tempdir", None
        ), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = er.main(argv)
        return code, out.getvalue(), err.getvalue()

    def result(self, proc) -> dict:
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        lines = [ln for ln in proc.stdout.splitlines() if ln.startswith("{")]
        self.assertEqual(len(lines), 1, proc.stdout)
        return json.loads(lines[0])

    def assert_stopped(self, proc, fragment):
        self.assertEqual(proc.returncode, 3, proc.stdout + proc.stderr)
        self.assertIn(fragment, proc.stderr)
        self.assertNotIn(str(self.tmp), proc.stdout + proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)
        self.assertEqual(list(self.scratch_tmp.iterdir()), [])


class SuccessTests(RecipeTestCase):
    def test_scratch_run_verifies_and_cleans_up(self):
        src_before, pub_before = self.refs(["-C", str(self.src.path)]), self.refs([f"--git-dir={self.public}"])
        res = self.result(self.run_recipe(self.args()))
        self.assertEqual(res["status"], "SYNTHETIC-READY")
        f = res["facts"]
        self.assertEqual(f["baseline_commits"], 6)
        self.assertEqual(f["changed_baseline_ids"], 4)
        self.assertEqual(f["unchanged_baseline_ids"], 2)
        self.assertEqual(f["noreply_attributed_commits"], 4)
        self.assertEqual(f["tray_comment_removals"], 3)
        self.assertEqual(f["merge_commits"], 1)
        self.assertEqual(f["intermediate_commits_excluded"], 3)
        self.assertEqual(f["candidate_reachable_commits"], 7)
        self.assertEqual(res["history_scan"]["findings"], 0)
        self.assertEqual(res["preflight"], {"before": self.baseline, "after": self.baseline})
        self.assertEqual(res["protection"]["branch_protected"], "unknown")
        self.assertTrue(any("unknown" in s for s in res["cutover_stop_conditions"]))
        self.assertNotEqual(res["candidate"]["tip"], self.sanitized)
        # No scratch left, no source or "remote" ref changed.
        self.assertEqual(list(self.scratch_tmp.iterdir()), [])
        self.assertEqual(self.refs(["-C", str(self.src.path)]), src_before)
        self.assertEqual(self.refs([f"--git-dir={self.public}"]), pub_before)
        # Deterministic: the same inputs give the same candidate.
        again = self.result(self.run_recipe(self.args()))
        self.assertEqual(again["candidate"], res["candidate"])

    def test_handoff_is_private_deterministic_and_cleanable(self):
        scratch = self.result(self.run_recipe(self.args()))
        res = self.result(self.run_recipe(self.args("handoff")))
        self.assertEqual(res["candidate"], scratch["candidate"])
        run = self.handoff_root / self.sanitized
        for d in (self.handoff_root, run, run / "evidence", run / "workspace"):
            self.assertEqual(stat.S_IMODE(os.lstat(d).st_mode), 0o700, d)
        for name in ("result.json", "cutover-brief.md", "status", "history-scan.txt"):
            self.assertEqual(stat.S_IMODE(os.lstat(run / "evidence" / name).st_mode), 0o600, name)
        self.assertEqual((run / "evidence" / "status").read_text(), "SYNTHETIC-READY\n")
        brief = (run / "evidence" / "cutover-brief.md").read_text()
        tip = res["candidate"]["tip"]
        for needle in (self.baseline, tip, "SYNTHETIC RUN", "force-with-lease=refs/heads/main:" + self.baseline,
                       "STOP", "unknown", "Collaborators", "CI:", "Signatures:", "Unknown retention",
                       "Local old-ID references", "Cleanup"):
            self.assertIn(needle, brief)
        self.assertNotIn(str(self.tmp), brief)
        full = json.loads((run / "evidence" / "result.json").read_text())
        self.assertEqual(len(full["changed"]), 4)
        # refs/heads/main, refs/heads/old and the source worktree HEAD.
        self.assertEqual(full["local_refs"]["total"], 3)
        self.assertEqual(full["local_refs"]["changed_old_ids_retained_locally"], 4)
        heads = full["local_refs"]["by_namespace"]["refs/heads"]
        self.assertEqual({k: heads[k] for k in ("refs", "refs_retaining_changed_ids", "changed_old_ids_retained")},
                         {"refs": 2, "refs_retaining_changed_ids": 2, "changed_old_ids_retained": 4})
        self.assertNotIn("refs/heads/old", brief)
        # Which changed old IDs are retained, linked to the mapping, per group.
        changed_old = [o for o, _ in full["changed"]]
        for group in ("refs/heads", "worktree HEADs"):
            listed = full["local_refs"]["by_namespace"][group]["retained_changed_old_ids"]
            self.assertEqual([e["old"] for e in listed], changed_old, group)
            for e in listed:
                self.assertEqual(full["changed"][e["mapping_index"]], [e["old"], e["new"]])
                self.assertIn(f"mapping #{e['mapping_index']}: `{e['old']}` -> `{e['new']}`", brief)
        self.assertEqual(full["local_refs"]["retained_changed_old_ids"],
                         full["local_refs"]["by_namespace"]["refs/heads"]["retained_changed_old_ids"])
        self.assertNotIn(str(self.src.path), json.dumps(full["local_refs"]))
        # The recorded protection observation and the recheck command are in the brief.
        self.assertEqual(full["protection"]["observation"], "incomplete")
        self.assertIn("exact_rewrite.py recheck --sanitized-commit " + self.sanitized, brief)
        self.assertIn("--expected-protection unknown", brief)
        # Retention inventory: the audit's handles, unverified in a synthetic run.
        self.assertEqual([r["run"] for r in full["retention"]["runs"]], list(er.AUDIT_RUNS))
        for needle in (*er.AUDIT_RUNS, er.AUDIT_ARTIFACT["id"], er.AUDIT_ARTIFACT["expires"], "unverified",
                       "immediately before the cutover", "comparison value differs",
                       "never show that protection is unchanged"):
            self.assertIn(needle, brief)
        self.assertEqual(full["cutover_stop_conditions"][0], er.FRESH_READ_STOP)
        # Nothing staged is left next to the published handoff.
        self.assertEqual(sorted(os.listdir(self.handoff_root)), [self.sanitized])
        # Original-history recovery refs and the candidate stay in the workspace.
        refs = self.refs([f"--git-dir={run / 'workspace' / 'repo.git'}"]).decode()
        self.assertIn("refs/original/baseline", refs)
        self.assertIn(tip + " refs/candidate/tip", refs)
        # A second handoff for the same commit refuses; cleanup needs the marker.
        self.assert_stopped(self.run_recipe(self.args("handoff")), "already exists")
        marker = run / er.MARKER
        good = marker.read_text()
        marker.chmod(0o600)
        marker.write_text(json.dumps({"kind": "scratch"}))
        cleanup = ["cleanup", "--sanitized-commit", self.sanitized, "--handoff-root", str(self.handoff_root)]
        self.assert_stopped(self.run_recipe(cleanup), "marker does not identify")
        self.assertTrue(run.exists())
        marker.write_text(good)
        self.assertEqual(self.run_recipe(cleanup).returncode, 0)
        self.assertFalse(run.exists())


class RecheckTests(RecipeTestCase):
    CLEAN = staticmethod(lambda url: {"protected": False} if url.endswith("/branches/main") else [])

    def test_recheck_clear_and_tip_drift(self):
        recorded = er.observe_protection("example-owner", self.CLEAN)["comparison_sha256"]
        ok = er.recheck(str(self.public), "example-owner", True, self.baseline, recorded, self.CLEAN)
        self.assertEqual((ok["status"], ok["stops"], ok["observed_tip"]), ("CLEAR", [], self.baseline))
        self.set_public(self.sanitized)
        moved = er.recheck(str(self.public), "example-owner", True, self.baseline, recorded, self.CLEAN)
        self.assertEqual(moved["status"], "STOP")
        self.assertIn("not the expected tip", " ".join(moved["stops"]))

    def test_recheck_unavailable_reads_stop(self):
        recorded = er.observe_protection("example-owner", self.CLEAN)["comparison_sha256"]

        def down(url):
            raise OSError("unavailable")

        res = er.recheck(str(self.tmp / "missing"), "example-owner", True, self.baseline, recorded, down)
        self.assertEqual((res["status"], res["observed_tip"]), ("STOP", "unknown"))
        joined = " ".join(res["stops"])
        for needle in ("could not be read", "unknown", "incomplete", "differ"):
            self.assertIn(needle, joined)

    def test_recheck_cli_is_read_only_and_fails_closed(self):
        src_before, pub_before = self.refs(["-C", str(self.src.path)]), self.refs([f"--git-dir={self.public}"])
        argv = ["recheck", "--sanitized-commit", self.sanitized, "--source", str(self.src.path),
                "--synthetic-remote", str(self.public), "--expected-tip", self.baseline,
                "--expected-protection", "a" * 64]
        proc = self.run_recipe(argv)
        self.assert_stopped(proc, "do not cut over")
        out = json.loads(proc.stdout.strip().splitlines()[-1])
        self.assertEqual((out["status"], out["observed_tip"]), ("STOP", self.baseline))
        self.assertEqual(out["protection"]["observation"], "incomplete")
        self.assertEqual(self.refs(["-C", str(self.src.path)]), src_before)
        self.assertEqual(self.refs([f"--git-dir={self.public}"]), pub_before)
        # Overrides are refused without a synthetic remote.
        self.assert_stopped(self.run_recipe(["recheck", "--sanitized-commit", self.sanitized, "--source",
                                             str(self.src.path), "--expected-tip", self.baseline,
                                             "--expected-protection", "a" * 64]), "only allowed")


class TempLocationTests(RecipeTestCase):
    """TMPDIR pointing into a checkout is never written to, by any mode.

    Every directory under the temporary location is fingerprinted (entries
    and nanosecond mtimes); creating and later removing a probe file or
    directory changes a parent's mtime, so a write is detected even when the
    call refuses or cleans up afterwards.
    """

    NAMES = ("governing checkout", "linked worktree", "enclosing checkout", "symlink into the governing checkout")

    def locations(self):
        linked = self.tmp / "linked"
        self.src.git("worktree", "add", "-q", "--detach", str(linked), self.baseline)
        enclosing = Fixture(self.tmp, "enclosing")
        enclosing.commit({"README.md": b"other\n"}, "Other\n")
        cases = {}
        for name, base in (("governing checkout", self.src.path), ("linked worktree", linked),
                           ("enclosing checkout", enclosing.path / "nested")):
            target = base / "tmp-here"
            target.mkdir(parents=True)
            cases[name] = target
        link_target = self.src.path / "linked-tmp"
        link_target.mkdir()
        link = self.tmp / "tmp-symlink"
        link.symlink_to(link_target)
        cases["symlink into the governing checkout"] = link
        return cases

    @staticmethod
    def fingerprint(path: Path):
        root = path.resolve()
        out = []
        for d, dirs, files in os.walk(root):
            out.append((os.path.relpath(d, root), os.stat(d).st_mtime_ns, sorted(dirs), sorted(files)))
        return out

    def run_with_tmp(self, tmpdir: Path, argv):
        env = {**base_env(), "TMPDIR": str(tmpdir)}
        return subprocess.run([sys.executable, "-B", str(RECIPE), *argv], capture_output=True, text=True, env=env)

    def reset_locations(self):
        self.src.git("worktree", "remove", "--force", str(self.tmp / "linked"))
        for p in ("enclosing", "tmp-symlink"):
            q = self.tmp / p
            if q.is_symlink():
                q.unlink()
            elif q.exists():
                shutil.rmtree(q)
        for p in ("tmp-here", "linked-tmp"):
            shutil.rmtree(self.src.path / p)

    def check_each(self, argv, expect_ok, fragment=None):
        for name in self.NAMES:
            with self.subTest(name):
                tmpdir = self.locations()[name]
                before = self.fingerprint(tmpdir)
                time.sleep(0.01)
                proc = self.run_with_tmp(tmpdir, argv)
                if expect_ok:
                    self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                else:
                    self.assertEqual(proc.returncode, 3, proc.stdout + proc.stderr)
                    if fragment:
                        self.assertIn(fragment, proc.stderr)
                self.assertNotIn("Traceback", proc.stderr)
                self.assertNotIn(str(self.tmp), proc.stdout + proc.stderr)
                self.assertEqual(self.fingerprint(tmpdir), before, name)
                if argv[0] == "handoff" and (self.handoff_root / self.sanitized).exists():
                    cleanup = ["cleanup", "--sanitized-commit", self.sanitized,
                               "--handoff-root", str(self.handoff_root)]
                    self.assertEqual(self.run_recipe(cleanup).returncode, 0)
                self.reset_locations()

    def test_scratch_refuses_a_checkout_tmpdir_without_writing(self):
        self.check_each(self.args(), expect_ok=False)

    def test_handoff_never_writes_to_a_checkout_tmpdir(self):
        self.check_each(self.args("handoff"), expect_ok=True)

    def test_handoff_refusal_never_writes_to_a_checkout_tmpdir(self):
        self.set_public(self.sanitized)  # drift: the run stops after the preflight
        self.check_each(self.args("handoff"), expect_ok=False, fragment="stopping before the rewrite")

    def test_recheck_never_writes_to_a_checkout_tmpdir(self):
        argv = ["recheck", "--sanitized-commit", self.sanitized, "--source", str(self.src.path),
                "--synthetic-remote", str(self.public), "--expected-tip", self.baseline,
                "--expected-protection", "a" * 64]
        self.check_each(argv, expect_ok=False, fragment="do not cut over")

    def test_preflight_creates_nothing_in_process(self):
        cases = self.locations()
        tmpdir = cases["governing checkout"]
        before = self.fingerprint(tmpdir)
        time.sleep(0.01)
        with mock.patch.dict(os.environ, {"TMPDIR": str(tmpdir)}), mock.patch.object(er.tempfile, "tempdir", None), \
                mock.patch.object(er.tempfile, "mkdtemp", side_effect=AssertionError("mkdtemp")), \
                mock.patch.object(er.tempfile, "gettempdir", side_effect=AssertionError("gettempdir")):
            self.assertEqual(er.public_main_tip(str(self.public), True), self.baseline)
            res = er.recheck(str(self.public), None, True, self.baseline, "a" * 64,
                             lambda url: (_ for _ in ()).throw(OSError("down")))
        self.assertEqual(res["observed_tip"], self.baseline)
        self.assertEqual(self.fingerprint(tmpdir), before)


class LocalRefsTests(RecipeTestCase):
    def test_equal_counts_in_distinct_groups_are_distinguishable(self):
        s = self.src
        base = s.commit({"README.md": README}, "Base\n", author=NOREPLY)
        left = s.commit({"README.md": README, "l.md": b"l\n"}, "Left\n", parents=[base], author=NOREPLY)
        right = s.commit({"README.md": README, "r.md": b"r\n"}, "Right\n", parents=[base], author=NOREPLY)
        s.set_ref("refs/tags/left", left)
        s.set_ref("refs/remotes/mirror/right", right)
        changed = [(left, "1" * 40), (right, "2" * 40)]
        res = er.local_old_id_refs(s.path, changed)
        tags, remotes = res["by_namespace"]["refs/tags"], res["by_namespace"]["refs/remotes"]
        self.assertEqual(tags["changed_old_ids_retained"], remotes["changed_old_ids_retained"])
        self.assertEqual(tags["refs_retaining_changed_ids"], remotes["refs_retaining_changed_ids"])
        self.assertEqual(tags["retained_changed_old_ids"], [{"mapping_index": 0, "old": left, "new": "1" * 40}])
        self.assertEqual(remotes["retained_changed_old_ids"], [{"mapping_index": 1, "old": right, "new": "2" * 40}])
        self.assertEqual([e["old"] for e in res["retained_changed_old_ids"]], [left, right])
        dumped = json.dumps(res)
        for name in ("refs/tags/left", "mirror/right", str(s.path)):
            self.assertNotIn(name, dumped)


class StopTests(RecipeTestCase):
    def test_public_drift_before_rewrite(self):
        self.set_public(self.sanitized)
        self.assert_stopped(self.run_recipe(self.args("handoff")), "stopping before the rewrite")
        self.assertFalse((self.handoff_root / self.sanitized).exists())

    def test_unreachable_public_endpoint(self):
        shutil.rmtree(self.public)
        self.assert_stopped(self.run_recipe(self.args()), "synthetic remote must be an existing absolute directory")
        self.public.mkdir()
        self.assert_stopped(self.run_recipe(self.args()), "ls-remote (read-only public main preflight) failed")

    def assert_no_usable_handoff(self, reason_fragment=None):
        """No published handoff, READY, result, brief, workspace or candidate ref anywhere."""
        root = self.handoff_root
        self.assertFalse((root / self.sanitized).exists())
        failed = [d for d in root.iterdir()] if root.exists() else []
        for d in failed:
            self.assertTrue(d.name.startswith(f"failed-{self.sanitized}-"), d.name)
            self.assertEqual(sorted(os.listdir(d)), sorted([er.MARKER, "evidence"]))
            self.assertTrue(set(os.listdir(d / "evidence")) <= {"status", "history-scan.txt"})
            status = (d / "evidence" / "status").read_text()
            self.assertTrue(status.startswith("FAILED: "), status)
            if reason_fragment:
                self.assertIn(reason_fragment, status)
            for dirpath, dirnames, filenames in os.walk(d):
                self.assertNotIn("repo.git", dirnames)
                self.assertFalse({"result.json", "cutover-brief.md", "mapping.tsv", "summary.json"} & set(filenames))
        return failed

    def test_public_drift_during_run(self):
        seq = iter([self.baseline, self.sanitized])
        with mock.patch.object(er, "public_main_tip", side_effect=lambda *a: next(seq)):
            code, out, err = self.run_inprocess(self.args("handoff"))
        self.assertEqual(code, 3, err)
        self.assertIn("moved", err)
        self.assertNotIn('"status"', out)
        self.assertEqual(len(self.assert_no_usable_handoff("public main moved")), 1)
        seq = iter([self.baseline, self.sanitized])
        with mock.patch.object(er, "public_main_tip", side_effect=lambda *a: next(seq)):
            code, _, err = self.run_inprocess(self.args())
        self.assertEqual(code, 3, err)
        self.assertEqual(list(self.scratch_tmp.iterdir()), [])  # scratch removed after failure
        # Failure evidence is removable with cleanup, and a retry then succeeds.
        cleanup = ["cleanup", "--sanitized-commit", self.sanitized, "--handoff-root", str(self.handoff_root)]
        self.assertEqual(self.run_recipe(cleanup).returncode, 0)
        self.assertEqual(list(self.handoff_root.iterdir()), [])
        self.result(self.run_recipe(self.args("handoff")))

    def test_history_scan_failure_leaves_no_handoff(self):
        host = "http" + "://" + "build." + "internal/x"
        self.build_history(sanitized_extra={"docs/b.md": f"See {host}\n".encode()})
        self.set_public(self.baseline)
        proc = self.run_recipe(self.args("handoff"))
        self.assert_stopped(proc, "privacy history scan did not pass")
        self.assertNotIn(host, proc.stdout + proc.stderr)
        (failed,) = self.assert_no_usable_handoff("privacy history scan")
        scan = (failed / "evidence" / "history-scan.txt").read_text()
        self.assertIn("FAIL", scan)
        self.assertNotIn(host, scan)

    def test_publication_failure_leaves_no_handoff(self):
        with mock.patch.object(er, "_publish_rename", side_effect=OSError("disk")):
            code, out, err = self.run_inprocess(self.args("handoff"))
        self.assertEqual(code, 3, err)
        self.assertNotIn('"status"', out)
        self.assertEqual(len(self.assert_no_usable_handoff("internal error (OSError)")), 1)

    def test_failure_after_rename_is_withdrawn(self):
        def rename_then_fail(staging, final):
            os.rename(staging, final)
            raise er.Stop("simulated failure after publication")

        with mock.patch.object(er, "_publish_rename", side_effect=rename_then_fail):
            code, out, err = self.run_inprocess(self.args("handoff"))
        self.assertEqual(code, 3, err)
        self.assertEqual(len(self.assert_no_usable_handoff("simulated failure")), 1)

    def test_unscrubbable_failure_is_removed(self):
        seq = iter([self.baseline, self.sanitized])
        with mock.patch.object(er, "public_main_tip", side_effect=lambda *a: next(seq)), mock.patch.object(
            er, "_scrub_failed", side_effect=OSError("busy")
        ):
            code, _, err = self.run_inprocess(self.args("handoff"))
        self.assertEqual(code, 3)
        self.assertIn("could not be scrubbed and was removed", err)
        self.assertEqual(list(self.handoff_root.iterdir()), [])

    def test_scratch_cleanup_failure_is_not_success(self):
        real = er.remove_owned
        with mock.patch.object(er, "remove_owned", side_effect=er.Stop("refusing cleanup: simulated")):
            code, out, err = self.run_inprocess(self.args())
        self.assertEqual(code, 3)
        self.assertIn("scratch cleanup failed", err)
        self.assertIn("scratch cleanup also failed", err)
        self.assertNotIn('"status"', out)
        leftover = list(self.scratch_tmp.iterdir())
        self.assertEqual(len(leftover), 1)
        marker = json.loads((leftover[0] / er.MARKER).read_text())
        real(leftover[0], "scratch", token=marker["token"])

    def test_source_drift_during_run(self):
        real = er.state_snapshot
        calls = []

        def drifting(source):
            calls.append(1)
            return real(source) + ("x" if len(calls) > 1 else "")

        with mock.patch.object(er, "state_snapshot", side_effect=drifting):
            code, _, err = self.run_inprocess(self.args())
        self.assertEqual(code, 3)
        self.assertIn("source refs, HEAD or worktrees changed", err)
        self.assertEqual(list(self.scratch_tmp.iterdir()), [])

    def test_explicit_inputs_are_verified(self):
        other_tree = self.src.tree_of(self.baseline)
        self.assert_stopped(self.run_recipe(self.args(tree=other_tree)), "is not the tree of --sanitized-commit")
        self.assert_stopped(self.run_recipe(self.args(commit=self.sanitized[:12])), "full lowercase")
        self.assert_stopped(self.run_recipe(self.args(commit="f" * 40)), "cat-file (sanitized commit) failed")
        # A stale tree without this recipe cannot be bound.
        old = self.baseline
        self.assert_stopped(self.run_recipe(self.args(commit=old, tree=self.src.tree_of(old))), "cat-file")
        # Real-mode expectations cannot be overridden without a synthetic remote.
        proc = self.run_recipe(["scratch", "--sanitized-commit", self.sanitized, "--sanitized-tree",
                                self.sanitized_tree, "--source", str(self.src.path), "--expect-commits", "6"])
        self.assert_stopped(proc, "only allowed with --synthetic-remote")

    def test_recipe_must_match_sanitized_tree(self):
        self.build_history(recipe_bytes=RECIPE.read_bytes() + b"# drift\n")
        self.set_public(self.baseline)
        self.assert_stopped(self.run_recipe(self.args()), "running recipe differs")

    def test_expected_counts_are_enforced(self):
        self.assert_stopped(self.run_recipe(self.args(commits=7)), "expected 7")
        self.assert_stopped(self.run_recipe(self.args(noreply=5)), "noreply-attributed commits")
        self.assert_stopped(self.run_recipe(self.args(removals=4)), "expected 4")

    def test_history_scan_failures_stop(self):
        host = "http" + "://" + "build." + "internal/x"
        self.build_history(sanitized_extra={"docs/b.md": f"See {host}\n".encode()})
        self.set_public(self.baseline)
        self.assert_stopped(self.run_recipe(self.args()), "privacy history scan did not pass")
        self.build_history(leak_message=True)
        self.set_public(self.baseline)
        self.assert_stopped(self.run_recipe(self.args()), "privacy history scan did not pass")

    def test_project_identity_drives_the_scan_without_logging(self):
        name = "Quillon" + " Varga"
        self.src.git("config", "user.name", name)
        self.build_history(sanitized_extra={"docs/c.md": f"Notes by {name}\n".encode()})
        self.set_public(self.baseline)
        proc = self.run_recipe(self.args())
        self.assert_stopped(proc, "privacy history scan did not pass")
        self.assertNotIn(name, proc.stdout + proc.stderr)

    def test_run_directory_inside_a_checkout_refused(self):
        inside = self.src.path / "handoff"
        self.assert_stopped(self.run_recipe(self.args("handoff", root=inside)), "overlaps")
        self.assertFalse(inside.exists())


class IsolationTests(RecipeTestCase):
    """The public preflight and the history scan ignore the caller's Git context."""

    def polluted_cases(self):
        url = str(self.public)
        evil = Fixture(self.tmp, "evil")
        e = evil.commit({"README.md": b"other\n"}, "Other\n")
        evil.set_ref("refs/heads/main", e)
        evil_bare = self.tmp / "evil.git"
        subprocess.run(["git", "init", "-q", "--bare", str(evil_bare)], check=True, env=base_env())
        subprocess.run(["git", f"--git-dir={evil_bare}", "fetch", "-q", str(evil.path), f"+{e}:refs/heads/main"],
                       check=True, env=base_env(), capture_output=True)
        key = f"url.{evil_bare}.insteadOf"
        evil.git("config", key, url)
        home = self.tmp / "evil-home"
        home.mkdir()
        (home / ".gitconfig").write_text(f'[url "{evil_bare}"]\n\tinsteadOf = {url}\n')
        plain = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        return e, url, [
            ("repository-local config of the cwd", evil.path, {}),
            ("GIT_DIR", self.tmp, {"GIT_DIR": str(evil.path / ".git")}),
            ("global config in HOME", self.tmp, {"HOME": str(home)}),
            ("GIT_CONFIG_GLOBAL", self.tmp, {"GIT_CONFIG_GLOBAL": str(home / ".gitconfig")}),
            ("GIT_CONFIG_PARAMETERS", self.tmp, {"GIT_CONFIG_PARAMETERS": f"'url.{evil_bare}.insteadof'='{url}'"}),
        ], plain

    def test_preflight_ignores_caller_git_context(self):
        evil_tip, url, cases, plain = self.polluted_cases()
        for name, cwd, extra in cases:
            with self.subTest(name):
                env = {**plain, "HOME": str(self.tmp), **extra}
                # Precondition: an ordinary ls-remote here would be redirected.
                naive = subprocess.run(["git", "ls-remote", "--", url, "refs/heads/main"], cwd=cwd, env=env,
                                       capture_output=True, text=True)
                self.assertIn(evil_tip, naive.stdout, name)
                with mock.patch.dict(os.environ, extra), contextlib.chdir(cwd):
                    self.assertEqual(er.public_main_tip(url, True), self.baseline)

    def test_preflight_endpoint_is_constrained(self):
        for bad in ("https://example.com/example-owner/sumshade", "http://github.com/example-owner/sumshade",
                    "file://" + str(self.public), str(self.public), "ssh" + ":/" + "/github.com/example-owner/sumshade"):
            with self.assertRaises(er.Stop):
                er.public_main_tip(bad, False)
        with self.assertRaises(er.Stop):
            er.public_main_tip("relative/path", True)

    def scan_fixture(self):
        fx = Fixture(self.tmp, "scanfx")
        clean = fx.commit({"README.md": b"Plain notes by Zorvan Quell\n"}, "Clean\n", author=NOREPLY)
        leak = fx.commit({"README.md": f"Server {private_ip()}\n".encode()}, "Other\n", author=NOREPLY)
        fx.set_ref("refs/heads/main", clean)
        fx.set_ref("refs/heads/leak", leak)
        cand = self.tmp / "cand.git"
        subprocess.run(["git", "init", "-q", "--bare", str(cand)], check=True, env=base_env())
        subprocess.run(["git", f"--git-dir={cand}", "fetch", "-q", str(fx.path), f"+{clean}:refs/candidate/tip"],
                       check=True, env=base_env(), capture_output=True)
        run = self.tmp / "scanrun"
        run.mkdir(mode=0o700)
        (run / "evidence").mkdir(mode=0o700)
        return fx, clean, leak, cand, run

    def test_history_scan_is_fenced_to_the_candidate(self):
        fx, clean, leak, cand, run = self.scan_fixture()
        fx.git("replace", clean, leak)
        scanner = ROOT / "scripts" / "privacy_scan.py"
        polluted = {"GIT_DIR": str(fx.path / ".git"), "GIT_REPLACE_REF_BASE": "refs/replace/"}
        # Precondition: with the caller's Git context the scanner reads the
        # replacement commit from another repository and fails.
        naive = subprocess.run([sys.executable, "-B", str(scanner), f"--history={clean}", "--repo", str(cand)],
                               env={**base_env(), **polluted}, cwd=fx.path, capture_output=True, text=True)
        self.assertNotEqual(naive.returncode, 0, naive.stdout)
        with mock.patch.dict(os.environ, polluted), contextlib.chdir(fx.path):
            res = er.history_scan(run, scanner, cand, clean, self.src.path, False)
        self.assertEqual(res["findings"], 0)
        self.assertEqual(res["exit_status"], 0)
        # Intentional scanner inputs are still honoured (and not printed).
        (run / "evidence" / "history-scan.txt").unlink()
        forbid = "Zorvan" + " Quell"
        out = io.StringIO()
        with mock.patch.dict(os.environ, {"SUMSHADE_PRIVACY_FORBID": forbid}), contextlib.redirect_stdout(out):
            with self.assertRaises(er.Stop):
                er.history_scan(run, scanner, cand, clean, self.src.path, False)
        self.assertNotIn(forbid, out.getvalue())
        self.assertNotIn(forbid, (run / "evidence" / "history-scan.txt").read_text())

    def test_history_scan_refuses_substituted_objects(self):
        fx, clean, leak, cand, run = self.scan_fixture()
        scanner = ROOT / "scripts" / "privacy_scan.py"
        subprocess.run(["git", f"--git-dir={cand}", "fetch", "-q", str(fx.path), f"+{leak}:refs/heads/x"],
                       check=True, env=base_env(), capture_output=True)
        subprocess.run(["git", f"--git-dir={cand}", "update-ref", f"refs/replace/{clean}", leak],
                       check=True, env=base_env())
        with self.assertRaisesRegex(er.Stop, "replacement refs"):
            er.history_scan(run, scanner, cand, clean, self.src.path, False)
        subprocess.run(["git", f"--git-dir={cand}", "update-ref", "-d", f"refs/replace/{clean}"],
                       check=True, env=base_env())
        (cand / "objects" / "info" / "alternates").write_text(str(fx.path / ".git" / "objects") + "\n")
        with self.assertRaisesRegex(er.Stop, "alternates"):
            er.history_scan(run, scanner, cand, clean, self.src.path, False)

    def test_real_scan_requires_project_identity(self):
        fx, clean, leak, cand, run = self.scan_fixture()
        with mock.patch.object(er, "project_identity", return_value=[]):
            with self.assertRaisesRegex(er.Stop, "no project identity"):
                er.history_scan(run, ROOT / "scripts" / "privacy_scan.py", cand, clean, self.src.path, True)

    def test_project_identity_ignores_repository_overrides(self):
        self.src.git("config", "user.name", "Source Person")
        other = Fixture(self.tmp, "other")
        other.git("config", "user.name", "Other Person")
        isolated = {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
        with mock.patch.dict(os.environ, {**isolated, "GIT_DIR": str(other.path / ".git")}):
            self.assertEqual(er.project_identity(self.src.path), ["Source Person"])


class AuditBindingTests(RecipeTestCase):
    def doc(self, drop=None):
        needles = [*er.AUDIT_RUNS, er.AUDIT_ARTIFACT["id"], er.AUDIT_ARTIFACT["expires"], er.EXPECTED_PUBLIC_MAIN]
        return ("# audit\n" + "".join(f"- {n}\n" for n in needles if n != drop)).encode()

    def test_binding(self):
        with self.assertRaisesRegex(er.Stop, "missing from the sanitized tree"):
            er.audit_binding(self.src.path, self.sanitized, False)
        self.assertIn("not bound", er.audit_binding(self.src.path, self.sanitized, True))
        self.build_history(sanitized_extra={er.AUDIT_DOC: self.doc(drop=er.AUDIT_RUNS[3])})
        with self.assertRaisesRegex(er.Stop, "1 recorded retention handle"):
            er.audit_binding(self.src.path, self.sanitized, False)
        self.build_history(sanitized_extra={er.AUDIT_DOC: self.doc()})
        self.assertIn("bound to", er.audit_binding(self.src.path, self.sanitized, False))

    def test_shipped_audit_holds_the_recorded_handles(self):
        text = (ROOT / er.AUDIT_DOC).read_text()
        for needle in (*er.AUDIT_RUNS, er.AUDIT_ARTIFACT["id"], er.AUDIT_ARTIFACT["expires"], er.EXPECTED_PUBLIC_MAIN):
            self.assertIn(needle, text)


class UnitTests(unittest.TestCase):
    @staticmethod
    def hosted(branch, rules):
        """A fake read-only getter; ``None`` makes that endpoint unreadable."""

        def getter(url):
            assert url.startswith("https://api.github.com/repos/example-owner/sumshade/"), url
            body = rules if "/rules/branches/main" in url else branch
            if body is None:
                raise OSError("unavailable")
            return json.loads(json.dumps(body))

        return getter

    def test_protection_observation_is_fail_closed(self):
        known = er.observe_protection("example-owner", self.hosted({"protected": False, "name": "main"}, []))
        self.assertEqual((known["branch_protected"], known["ruleset_rules"]), (False, 0))
        self.assertEqual(known["observation"], "complete")
        self.assertRegex(known["comparison_sha256"], "^[0-9a-f]{64}$")
        self.assertEqual(er.protection_stop_conditions(known), [])
        # Even known, clean settings require a fresh read before any cutover.
        self.assertEqual(er.cutover_stop_conditions(known), [er.FRESH_READ_STOP])
        self.assertEqual(er.compare_protection(known["comparison_sha256"], known), [])

        unknown = er.observe_protection("example-owner", self.hosted(None, None))
        self.assertEqual((unknown["branch_protected"], unknown["ruleset_rules"]), ("unknown", "unknown"))
        self.assertEqual((unknown["observation"], unknown["comparison_sha256"]), ("incomplete", "unknown"))
        self.assertEqual(len(er.protection_stop_conditions(unknown)), 3)
        odd = er.observe_protection("example-owner", self.hosted({"protected": "yes"}, []))
        self.assertEqual(odd["branch_protected"], "unknown")
        self.assertEqual(odd["observation"], "incomplete")
        # A true boolean without a visible summary is not a complete observation.
        bare = er.observe_protection("example-owner", self.hosted({"protected": True}, [{"type": "deletion"}] * 2))
        self.assertEqual((bare["branch_protected"], bare["ruleset_rules"]), (True, 2))
        self.assertEqual((bare["classic_protection"], bare["observation"]), ("unknown", "incomplete"))
        self.assertEqual(len(er.protection_stop_conditions(bare)), 3)
        # A summary that contradicts "not protected" is not trusted either.
        contra = er.observe_protection("example-owner", self.hosted({"protected": False, "protection": {"enabled": True}}, []))
        self.assertEqual(contra["observation"], "incomplete")
        self.assertIn("inconsistent", " ".join(er.protection_stop_conditions(contra)))
        # A possibly truncated rules page or a malformed rule is incomplete.
        full_page = [{"type": "deletion"}] * er.RULES_PAGE
        self.assertEqual(er.observe_protection("example-owner", self.hosted({"protected": False}, full_page))
                         ["observation"], "incomplete")
        self.assertEqual(er.observe_protection("example-owner", self.hosted({"protected": False}, [{"x": 1}]))
                         ["ruleset_rules"], "unknown")

    def test_visible_rule_change_with_the_same_count_is_drift(self):
        branch = {"protected": True, "protection": {"enabled": True, "required_status_checks": {
            "enforcement_level": "non_admins", "contexts": ["build"], "checks": [{"context": "build"}]}}}
        rules = [{"type": "non_fast_forward", "ruleset_id": 7, "ruleset_source_type": "Repository"},
                 {"type": "pull_request", "parameters": {"required_approving_review_count": 1}, "ruleset_id": 7}]
        recorded = er.observe_protection("example-owner", self.hosted(branch, rules))
        self.assertEqual(recorded["observation"], "complete")
        self.assertEqual(recorded["ruleset_rule_types"], ["non_fast_forward", "pull_request"])
        # Protection that could reject the update is always a stop.
        self.assertTrue(any("protected" in x for x in er.protection_stop_conditions(recorded)))
        self.assertTrue(any("rulesets apply" in x for x in er.protection_stop_conditions(recorded)))
        # Rule order and unrelated response fields do not matter.
        noisy = [{**rules[1], "extra": "ignored"}, rules[0]]
        same = er.observe_protection("example-owner", self.hosted({**branch, "commit": {"sha": "0" * 40}}, noisy))
        self.assertEqual(same["comparison_sha256"], recorded["comparison_sha256"])
        diff_msg = "visible protection or rules differ"
        self.assertNotIn(diff_msg, " ".join(er.compare_protection(recorded["comparison_sha256"], same)))
        # Same count, same boolean, same types; one visible parameter changed.
        changed = [rules[0], {**rules[1], "parameters": {"required_approving_review_count": 0}}]
        fresh = er.observe_protection("example-owner", self.hosted(branch, changed))
        self.assertEqual((fresh["branch_protected"], fresh["ruleset_rules"], fresh["ruleset_rule_types"]),
                         (recorded["branch_protected"], recorded["ruleset_rules"], recorded["ruleset_rule_types"]))
        self.assertNotEqual(fresh["comparison_sha256"], recorded["comparison_sha256"])
        self.assertIn(diff_msg, " ".join(er.compare_protection(recorded["comparison_sha256"], fresh)))
        # A changed classic summary with the same boolean is drift too.
        b2 = {"protected": True, "protection": {"enabled": True, "required_status_checks": {
            "enforcement_level": "off", "contexts": [], "checks": []}}}
        self.assertNotEqual(er.observe_protection("example-owner", self.hosted(b2, rules))["comparison_sha256"],
                            recorded["comparison_sha256"])
        # An unavailable read never matches, whatever was recorded.
        gone = er.observe_protection("example-owner", self.hosted(branch, None))
        stops = er.compare_protection(recorded["comparison_sha256"], gone)
        self.assertIn(diff_msg, " ".join(stops))
        self.assertTrue(any("incomplete" in x for x in stops))
        # Recorded "unknown" can never be matched.
        self.assertTrue(any("no valid recorded" in x for x in er.compare_protection("unknown", gone)))

    def test_retention_inventory(self):
        changed, new, same, foreign = "a" * 40, "b" * 40, "c" * 40, "d" * 40
        history = {changed: ("changed", new), same: ("unchanged", same)}
        runs = er.AUDIT_RUNS
        heads = {runs[2]: same, runs[3]: foreign, runs[4]: changed, runs[5]: changed}
        seen = []

        def getter(url):
            seen.append(url)
            tail = url.rsplit("/", 1)[1]
            if "/actions/runs/" in url:
                if tail == runs[0]:
                    raise OSError("unreadable")
                if tail == runs[1]:
                    return {"id": int(tail), "head_sha": "not-an-id"}
                return {"id": int(tail), "head_sha": heads[tail], "raw": "never kept"}
            if url.endswith("/actions/artifacts/" + er.AUDIT_ARTIFACT["id"]):
                return {"id": int(tail), "expires_at": er.AUDIT_ARTIFACT["expires"], "expired": True,
                        "workflow_run": {"id": int(er.AUDIT_ARTIFACT["run"]), "head_sha": changed}}
            raise AssertionError(url)

        inv = er.retention_inventory("example-owner", history, "bound", getter)
        self.assertTrue(all(u.startswith("https://api.github.com/repos/example-owner/sumshade/") for u in seen))
        got = {r["run"]: (r["head"], r["mapping"]) for r in inv["runs"]}
        self.assertEqual(list(got), list(runs))
        self.assertTrue(got[runs[0]][0].startswith("unverified"))
        self.assertTrue(got[runs[1]][0].startswith("unverified"))
        self.assertEqual(got[runs[2]], (same, "unchanged (same ID in the candidate)"))
        self.assertEqual(got[runs[3]], (foreign, "not in the baseline history"))
        self.assertEqual(got[runs[4]], (changed, f"changed -> {new}"))
        a = inv["artifact"]
        self.assertEqual((a["observed_expiry"], a["expired"], a["mapping"]),
                         (er.AUDIT_ARTIFACT["expires"], True, f"changed -> {new}"))
        self.assertTrue(a["run_association"].startswith("verified"))
        self.assertNotIn("never kept", json.dumps(inv))
        mismatch = er.retention_inventory("example-owner", history, "bound",
                                          lambda url: {"id": int(url.rsplit("/", 1)[1]), "workflow_run": {"id": 1}})
        self.assertEqual(mismatch["artifact"]["run_association"], "differs from the audit")
        self.assertTrue(mismatch["artifact"]["observed_expiry"].startswith("unverified"))

        def never(url):
            raise AssertionError("no lookup for a synthetic remote")

        syn = er.retention_inventory(None, history, "not bound", never)
        self.assertTrue(all(r["head"].startswith("unverified (synthetic") for r in syn["runs"]))

    def test_cleanup_refuses_unidentified_directories(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp) / "x"
            d.mkdir()
            with self.assertRaises(er.Stop):
                er.remove_owned(d, "scratch", token="t")
            (d / er.MARKER).write_text(json.dumps({"kind": "scratch", "token": "other"}))
            with self.assertRaises(er.Stop):
                er.remove_owned(d, "scratch", token="t")
            self.assertTrue(d.exists())
            (d / er.MARKER).write_text(json.dumps({"kind": "scratch", "token": "t"}))
            er.remove_owned(d, "scratch", token="t")
            self.assertFalse(d.exists())

    def test_canonical_endpoint_shape(self):
        self.assertTrue(er.CANONICAL_URL_RE.fullmatch("https://github.com/example-owner/sumshade"))
        self.assertFalse(er.CANONICAL_URL_RE.fullmatch("https://github.com/example-owner/other"))
        self.assertFalse(er.CANONICAL_URL_RE.fullmatch("http://github.com/example-owner/sumshade"))

    def test_shipped_files_are_clean_for_the_guard(self):
        import rewrite_history as rh

        for name in ("exact_rewrite.py", "test_exact_rewrite.py"):
            self.assertFalse(rh.has_signature((HERE / name).read_bytes()), name)


if __name__ == "__main__":
    unittest.main()
