#!/usr/bin/env python3
"""Synthetic tests for verify_handoff.py.

Each test builds a SYNTHETIC-READY handoff with exact_rewrite.py against a
fabricated source and a fabricated read-only "public" repository (no network)
under a private temporary directory, then verifies it read-only or tampers
with a copy of one aspect. Synthetic outcomes are SYNTHETIC-VERIFIED and are
never a statement about the real handoff.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import test_exact_rewrite as ter  # noqa: E402
import verify_handoff as vh  # noqa: E402
from test_rewrite_history import base_env  # noqa: E402

VERIFIER = HERE / "verify_handoff.py"


class HandoffCase(ter.RecipeTestCase):
    def setUp(self):
        super().setUp()
        proc = self.run_recipe(self.args("handoff"))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.handoff = self.handoff_root / self.sanitized
        self.result_path = self.handoff / "evidence" / "result.json"
        self.full = json.loads(self.result_path.read_text())
        self.candidate = self.full["candidate"]["tip"]

    def vargs(self, **over):
        c = self.counts
        argv = [
            "--sanitized-commit", over.get("commit", self.sanitized),
            "--sanitized-tree", over.get("tree", self.sanitized_tree),
            "--candidate", over.get("candidate", self.candidate),
            "--source", str(self.src.path),
            "--handoff-root", str(over.get("root", self.handoff_root)),
        ]
        if over.get("synthetic", True):
            argv += ["--synthetic", "--expected-tip", self.baseline, "--expect-commits", str(c["commits"]),
                     "--expect-noreply", str(c["noreply"]), "--expect-removals", str(c["removals"])]
        return argv

    def verify(self, argv=None, tmpdir=None):
        env = {**base_env(), "TMPDIR": str(tmpdir or self.scratch_tmp)}
        return subprocess.run([sys.executable, "-B", str(VERIFIER), *(argv or self.vargs())],
                              capture_output=True, text=True, env=env)

    def assert_ok(self, proc) -> dict:
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assert_clean_output(proc)
        lines = [ln for ln in proc.stdout.splitlines() if ln.startswith("{")]
        self.assertEqual(len(lines), 1)
        return json.loads(lines[0])

    def assert_stop(self, proc, fragment):
        self.assertEqual(proc.returncode, 3, proc.stdout + proc.stderr)
        self.assertIn(fragment, proc.stderr)
        self.assert_clean_output(proc)
        self.assertFalse(any(ln.startswith("{") for ln in proc.stdout.splitlines()))

    def assert_clean_output(self, proc):
        text = proc.stdout + proc.stderr
        self.assertNotIn("Traceback", text)
        for private in (str(self.tmp), str(Path.home()), "refs/original", "refs/candidate", "refs/heads/old"):
            self.assertNotIn(private, text)
        self.assertEqual(list(self.scratch_tmp.iterdir()), [], "verification scratch left behind")

    def edit_json(self, path: Path, change):
        data = json.loads(path.read_text())
        change(data)
        path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")

    def ws_git(self, *args):
        return subprocess.run(["git", f"--git-dir={self.handoff / 'workspace' / 'repo.git'}", *args],
                              check=True, capture_output=True, env=base_env())


class SuccessTests(HandoffCase):
    def test_synthetic_handoff_verifies_read_only(self):
        before = vh.handoff_snapshot(self.handoff)
        src_before = self.refs(["-C", str(self.src.path)])
        res = self.assert_ok(self.verify())
        self.assertEqual(res["status"], "SYNTHETIC-VERIFIED")
        self.assertTrue(res["synthetic"])
        self.assertEqual(res["handoff_status"], "SYNTHETIC-READY")
        self.assertEqual(res["candidate"]["tip"], self.candidate)
        self.assertEqual(res["facts"], self.full["facts"])
        self.assertEqual(res["facts"]["tray_comment_removals"], 3)
        self.assertEqual(res["history_scan"]["findings"], 0)
        self.assertEqual(res["network_reads"], 0)
        hosted = res["hosted_metadata"]
        self.assertEqual((hosted["runs_recorded"], hosted["runs_with_verified_head"]), (6, 0))
        self.assertEqual(hosted["artifact_verified_fields"], [])
        self.assertIn("forks", hosted["unknown_external_copies"])
        self.assertTrue(res["local_old_id_refs"]["now_matches_recorded"])
        # Read-only: the handoff (content, modes, mtimes) and source refs are unchanged.
        self.assertEqual(vh.handoff_snapshot(self.handoff), before)
        self.assertEqual(self.refs(["-C", str(self.src.path)]), src_before)
        # Repeatable.
        self.assertEqual(self.assert_ok(self.verify()), res)

    def test_default_root_resolution(self):
        state = self.tmp / "state"
        state.mkdir(mode=0o700)
        shutil.move(str(self.handoff_root), str(state / "sumshade-privacy-history"))
        argv = [a for a in self.vargs() if a not in ("--handoff-root", str(self.handoff_root))]
        env = {**base_env(), "TMPDIR": str(self.scratch_tmp), "XDG_STATE_HOME": str(state)}
        proc = subprocess.run([sys.executable, "-B", str(VERIFIER), *argv], capture_output=True, text=True, env=env)
        self.assertEqual(self.assert_ok(proc)["status"], "SYNTHETIC-VERIFIED")

    def test_local_drift_is_reported_not_failed(self):
        self.src.set_ref("refs/heads/extra", self.baseline)
        res = self.assert_ok(self.verify())
        self.assertFalse(res["local_old_id_refs"]["now_matches_recorded"])


class InputTests(HandoffCase):
    def test_mismatched_inputs(self):
        self.assert_stop(self.verify(self.vargs(candidate=self.baseline)), "refs are not exactly")
        self.assert_stop(self.verify(self.vargs(tree=self.src.tree_of(self.baseline))), "is not the tree of")
        self.assert_stop(self.verify(self.vargs(commit="0" * 40)), "cat-file")
        self.assert_stop(self.verify(self.vargs(candidate="abc")), "full lowercase")

    def test_missing_handoff(self):
        self.assert_stop(self.verify(self.vargs(root=self.tmp / "nowhere")), "handoff root does not exist")
        shutil.rmtree(self.handoff)
        self.assert_stop(self.verify(), "no published handoff")

    def test_real_expectations_reject_a_synthetic_handoff(self):
        proc = self.verify(self.vargs(synthetic=False))
        self.assertEqual(proc.returncode, 3)
        self.assert_clean_output(proc)
        # Even with the right status text, a synthetic result is not a real one.
        (self.handoff / "evidence" / "status").write_text("READY\n")
        self.assert_stop(self.verify(), "status is not SYNTHETIC-READY")

    def test_overrides_need_synthetic(self):
        argv = self.vargs(synthetic=False) + ["--expect-commits", "6"]
        self.assert_stop(self.verify(argv), "only allowed with --synthetic")

    def test_scratch_inside_a_checkout_is_refused_without_writing(self):
        inside = self.src.path / "tmp-here"
        inside.mkdir()
        before = sorted(os.listdir(inside))
        proc = self.verify(tmpdir=inside)
        self.assertEqual(proc.returncode, 3)
        self.assertIn("overlaps the source repository or a protected checkout", proc.stderr)
        self.assertEqual(sorted(os.listdir(inside)), before)


    # Scratch setup failures are injected into a child interpreter that runs
    # the unmodified verifier with one helper patched; nothing is patched in
    # the tracked files or in this process.
    INJECT = r"""
import os, shutil, sys
sys.path.insert(0, sys.argv[1])
import exact_rewrite as er
import verify_handoff as vh
mode = sys.argv[2]
real_write, real_mkdir, real_rmtree = er.write_private, er.make_private_dir, shutil.rmtree

def write_private(path, data):
    if path.name == er.MARKER:
        if mode == "marker-partial":
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            os.write(fd, b'{"kind": ')
            os.close(fd)
        if mode.startswith("marker"):
            raise OSError(28, "injected")
    return real_write(path, data)

def make_private_dir(path):
    if path.name == er.RUN_TMP and mode in ("after-marker", "cleanup-fails"):
        if mode == "cleanup-fails":
            shutil.rmtree = lambda *a, **k: None
        raise OSError(28, "injected")
    return real_mkdir(path)

er.write_private, er.make_private_dir = write_private, make_private_dir
sys.exit(vh.main(sys.argv[3:]))
"""

    def verify_injected(self, mode):
        env = {**base_env(), "TMPDIR": str(self.scratch_tmp)}
        return subprocess.run([sys.executable, "-B", "-c", self.INJECT, str(HERE), mode, *self.vargs()],
                              capture_output=True, text=True, env=env)

    def assert_setup_failure_cleaned(self, mode):
        before = self.handoff_tree()
        proc = self.verify_injected(mode)
        # assert_stop also asserts that no scratch is left behind.
        self.assert_stop(proc, "verification scratch setup failed (OSError); scratch removed")
        self.assertNotIn("VERIFIED", proc.stdout)
        self.assertEqual(self.handoff_tree(), before)

    def handoff_tree(self):
        return sorted((str(p.relative_to(self.handoff)), p.is_dir() or p.read_bytes())
                      for p in self.handoff.rglob("*") if not p.is_symlink())

    def test_scratch_setup_failure_before_marker_is_cleaned(self):
        self.assert_setup_failure_cleaned("marker-missing")

    def test_scratch_setup_failure_with_partial_marker_is_cleaned(self):
        self.assert_setup_failure_cleaned("marker-partial")

    def test_scratch_setup_failure_after_marker_is_cleaned(self):
        self.assert_setup_failure_cleaned("after-marker")

    def test_unconfirmed_scratch_cleanup_fails_closed(self):
        proc = self.verify_injected("cleanup-fails")
        try:
            self.assertEqual(proc.returncode, 3, proc.stdout + proc.stderr)
            self.assertIn("setup failed (OSError) and its removal could not be confirmed", proc.stderr)
            self.assertFalse(any(ln.startswith("{") for ln in proc.stdout.splitlines()))
            self.assertNotIn("Traceback", proc.stderr)
            self.assertNotIn(str(self.tmp), proc.stdout + proc.stderr)
            left = [p for p in self.scratch_tmp.iterdir() if p.name.startswith(vh.SCAN_DIR_PREFIX)]
            self.assertEqual(len(left), 1)
        finally:
            for p in self.scratch_tmp.iterdir():
                shutil.rmtree(p)


class EvidenceTests(HandoffCase):
    def test_not_ready(self):
        (self.handoff / "evidence" / "status").write_text("FAILED: x\n")
        self.assert_stop(self.verify(), "status is not SYNTHETIC-READY")

    def test_missing_evidence(self):
        for name in ("history-scan.txt", "cutover-brief.md"):
            with self.subTest(name):
                p = self.handoff / "evidence" / name
                data = p.read_bytes()
                p.unlink()
                self.assert_stop(self.verify(), "evidence is incomplete")
                p.write_bytes(data)
                p.chmod(0o600)

    def test_non_private_storage(self):
        self.result_path.chmod(0o644)
        self.assert_stop(self.verify(), "group or others")
        self.result_path.chmod(0o600)
        self.handoff.chmod(0o750)
        self.assert_stop(self.verify(), "mode-0700")
        self.handoff.chmod(0o700)
        self.handoff_root.chmod(0o755)
        self.assert_stop(self.verify(), "handoff root is not a private")
        self.handoff_root.chmod(0o700)
        (self.handoff / "evidence" / "link").symlink_to(self.result_path)
        self.assert_stop(self.verify(), "symbolic link")

    def test_unexpected_entries_and_marker(self):
        tmp = self.handoff / "tmp"
        tmp.mkdir(mode=0o700)
        self.assert_stop(self.verify(), "unexpected entries")
        tmp.rmdir()
        marker = self.handoff / ".sumshade-exact-rewrite"
        marker.write_text(json.dumps({"kind": "scratch", "token": "0" * 32, "sanitized_commit": self.sanitized}))
        self.assert_stop(self.verify(), "marker does not identify")

    def test_tool_copy_must_equal_sanitized_tree(self):
        with open(self.handoff / "tools" / "rewrite_history.py", "ab") as fh:
            fh.write(b"# changed\n")
        self.assert_stop(self.verify(), "tool copy in the handoff differs")

    def test_repository_config_and_hooks(self):
        self.ws_git("config", "core.fsmonitor", "true")
        self.assert_stop(self.verify(), "outside the allowlist")
        self.ws_git("config", "--unset", "core.fsmonitor")
        hook = self.handoff / "workspace" / "repo.git" / "hooks" / "post-checkout"
        hook.write_text("#!/bin/sh\n")
        hook.chmod(0o700)
        self.assert_stop(self.verify(), "active hook")

    def test_refs_must_be_exact(self):
        self.ws_git("update-ref", "refs/candidate/tip", self.full["candidate"]["rewritten_baseline"])
        self.assert_stop(self.verify(), "refs are not exactly")
        self.ws_git("update-ref", "refs/candidate/tip", self.candidate)
        self.ws_git("update-ref", "refs/candidate/extra", self.candidate)
        self.assert_stop(self.verify(), "refs are not exactly")


class ConsistencyTests(HandoffCase):
    def test_mapping_inconsistent(self):
        path = self.handoff / "workspace" / "evidence" / "mapping.tsv"
        lines = path.read_text().splitlines()
        changed = [i for i, ln in enumerate(lines) if ln.endswith("\tchanged")]
        a, b = changed[0], changed[1]
        oa, na, sa = lines[a].split("\t")
        ob, nb, sb = lines[b].split("\t")
        lines[a], lines[b] = "\t".join((oa, nb, sa)), "\t".join((ob, na, sb))
        path.write_text("\n".join(lines) + "\n")
        self.assert_stop(self.verify(), "verify (trusted copy) failed")

    def test_final_row_missing(self):
        path = self.handoff / "workspace" / "evidence" / "mapping.tsv"
        lines = path.read_text().splitlines()
        path.write_text("\n".join(lines[:-1]) + "\n")
        self.assert_stop(self.verify(), "verify (trusted copy) failed")

    def test_recorded_counts_inconsistent(self):
        self.edit_json(self.result_path, lambda d: d["facts"].update(signed_changed_commits=1))
        self.assert_stop(self.verify(), "recorded counts differ")

    def test_changed_list_inconsistent(self):
        self.edit_json(self.result_path, lambda d: d["changed"].reverse())
        self.assert_stop(self.verify(), "changed-commit list differs")

    def test_local_inventory_inconsistent(self):
        def change(d):
            e = d["local_refs"]["by_namespace"]["refs/heads"]["retained_changed_old_ids"][0]
            e["new"] = d["changed"][1][1]
        self.edit_json(self.result_path, change)
        self.assert_stop(self.verify(), "does not match the changed-commit mapping")

    def test_local_inventory_counts_inconsistent(self):
        self.edit_json(self.result_path, lambda d: d["local_refs"].update(total=d["local_refs"]["total"] + 1))
        self.assert_stop(self.verify(), "totals disagree")

    def test_hosted_metadata_claims_in_a_synthetic_handoff(self):
        def change(d):
            d["retention"]["runs"][0].update(head=self.baseline, mapping="unchanged (same ID in the candidate)")
        self.edit_json(self.result_path, change)
        self.assert_stop(self.verify(), "claims verified hosted metadata")

    def test_retention_handles_must_be_the_audit(self):
        self.edit_json(self.result_path, lambda d: d["retention"]["runs"].pop())
        self.assert_stop(self.verify(), "six recorded run handles")
        self.edit_json(self.result_path, lambda d: d["retention"]["runs"].append(
            {"run": vh.er.AUDIT_RUNS[-1], "head": vh.UNVERIFIED_SYNTHETIC, "mapping": vh.UNVERIFIED_SYNTHETIC}))
        self.edit_json(self.result_path, lambda d: d["retention"]["artifact"].update(recorded_expiry="2030-01-01T00:00:00Z"))
        self.assert_stop(self.verify(), "not the audit's recorded artifact")

    def test_stop_conditions_must_follow_protection(self):
        self.edit_json(self.result_path, lambda d: d["cutover_stop_conditions"].pop())
        self.assert_stop(self.verify(), "stop conditions do not follow")

    def test_brief_inconsistent(self):
        brief = self.handoff / "evidence" / "cutover-brief.md"
        text = brief.read_text()
        for old, new in (("--force-with-lease=refs/heads/main:", "--force "),
                         ("STOP if the update is rejected", "Retry if the update is rejected"),
                         (self.full["changed"][0][1], self.full["changed"][1][1])):
            with self.subTest(old):
                brief.write_text(text.replace(old, new, 1))
                self.assert_stop(self.verify(), "cutover brief does not match")
        brief.write_text(text + "\nextra\n")
        self.assert_stop(self.verify(), "cutover brief does not match")

    def test_recorded_history_scan_must_be_clean(self):
        p = self.handoff / "evidence" / "history-scan.txt"
        p.write_text(p.read_text().replace("PASS: no findings", "FAIL"))
        self.assert_stop(self.verify(), "recorded history scan")

    def test_evidence_with_a_leak_fails_the_evidence_scan(self):
        leak = ter.private_ip()
        self.edit_json(self.handoff / "workspace" / "evidence" / "summary.json",
                       lambda d: d.update(boundary=d["boundary"] + " " + leak))
        proc = self.verify()
        self.assert_stop(proc, "evidence did not pass")
        self.assertNotIn(leak, proc.stdout + proc.stderr)


class UnitTests(unittest.TestCase):
    def test_shipped_files_are_clean_for_the_guard(self):
        import rewrite_history as rh

        for name in ("verify_handoff.py", "test_verify_handoff.py"):
            self.assertFalse(rh.has_signature((HERE / name).read_bytes()), name)

    def test_check_brief_names_every_required_item(self):
        names = {"expected public main tip", "replacement tip and tree", "explicit expected-tip lease",
                 "drift stop (recheck)", "rejected-update stop", "public read-back", "collaborator impact",
                 "CI impact", "signatures", "artifact and expiry", "local old-ID groups"}
        src = (HERE / "verify_handoff.py").read_text()
        for name in names:
            self.assertIn(f'"{name}"', src)


if __name__ == "__main__":
    unittest.main()
