#!/usr/bin/env python3
"""Synthetic tests for rewrite_history.py.

Every fixture is fabricated inside throwaway Git repositories under a private
temporary directory. No project repository, ref or private value is used.

Fabricated SSH addresses and remote setting names are assembled at runtime so
that this file, which is shipped in the sanitized tree, never contains an
address-shaped string itself and passes the tool's reachable-object guard.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
TOOL = HERE / "rewrite_history.py"
sys.path.insert(0, str(HERE))
import rewrite_history as rh  # noqa: E402

TRAY = "app/tray/tray.cpp"
HTTPS = "https://forge.example.invalid/example-owner/demo"
AT, COLON = "@", ":"


def fake_ssh(path: str = "example-owner/demo.git", user: str = "git") -> str:
    """A fabricated scp-style address, built at runtime."""
    return user + AT + "forge.example.invalid" + COLON + path


FAKE_SETTING = ".".join(("remote", "upstream", "url"))
SSH_COMMENT = (
    f"// The demo main branch tracks upstream/main; {FAKE_SETTING} is\n"
    f"// {fake_ssh()}. Keep the canonical HTTPS link in the\n"
    "// binary so About also works in source archives.\n"
)
SHIPPED = (
    "README.md", "check.sh", "rewrite_history.py", "test_rewrite_history.py",
    "exact_rewrite.py", "test_exact_rewrite.py", "verify_handoff.py", "test_verify_handoff.py",
)
NEUTRAL_COMMENT = "// Canonical public project address used by the About dialog.\n"
SSH_RE = re.compile(rb"[A-Za-z0-9._-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}:")


def tray(version: int, comment: str = SSH_COMMENT, eol: str = "\n") -> bytes:
    text = (
        '#include "tray.hpp"\n\nnamespace {\n\n'
        + comment
        + f'constexpr auto repositoryUrl = "{HTTPS}";\n'
        + f"constexpr int historyMenuLimit = {version};\n\n}} // namespace\n"
    )
    return text.replace("\n", eol).encode()


README = f"# Demo\n\nSource: {HTTPS}\nMaintained by Example Person.\n".encode()


def base_env() -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update({"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull, "LC_ALL": "C"})
    return env


class Fixture:
    """Builds commits with plumbing so every byte of metadata is controlled."""

    def __init__(self, root: Path, name: str = "source"):
        self.path = root / name
        subprocess.run(["git", "init", "-q", "-b", "main", str(self.path)], check=True, env=base_env())
        self.clock = 1700000000

    def git(self, *args, input_bytes=None, env=None) -> str:
        proc = subprocess.run(
            ["git", "-C", str(self.path), *args],
            input=input_bytes,
            capture_output=True,
            env=env or base_env(),
        )
        if proc.returncode:
            raise AssertionError(proc.stderr.decode())
        return proc.stdout.decode().strip()

    def blob(self, data: bytes) -> str:
        return self.git("hash-object", "-w", "--stdin", input_bytes=data)

    def tree(self, files: dict) -> str:
        """files: {path: bytes | (mode, bytes)}"""
        dirs: dict = {}
        for path, value in files.items():
            mode, data = value if isinstance(value, tuple) else ("100644", value)
            node = dirs
            parts = path.split("/")
            for part in parts[:-1]:
                node = node.setdefault(part, {})
            node[parts[-1]] = (mode, data)
        return self._mktree(dirs)

    def _mktree(self, node: dict) -> str:
        lines = []
        for name, value in node.items():
            if isinstance(value, dict):
                lines.append(f"040000 tree {self._mktree(value)}\t{name}")
            else:
                mode, data = value
                kind = "commit" if mode == "160000" else "blob"
                oid = data if kind == "commit" else self.blob(data)
                lines.append(f"{mode} {kind} {oid}\t{name}")
        return self.git("mktree", input_bytes=("\n".join(lines) + "\n").encode())

    def commit(self, files: dict, message: str, parents=(), author=None, committer=None, tz="+0000") -> str:
        self.clock += 60
        author = author or ("Example Person", "person@users.noreply.example.invalid")
        committer = committer or author
        env = base_env()
        env.update(
            {
                "GIT_AUTHOR_NAME": author[0],
                "GIT_AUTHOR_EMAIL": author[1],
                "GIT_AUTHOR_DATE": f"{self.clock} {tz}",
                "GIT_COMMITTER_NAME": committer[0],
                "GIT_COMMITTER_EMAIL": committer[1],
                "GIT_COMMITTER_DATE": f"{self.clock + 7} {tz}",
            }
        )
        args = ["commit-tree", self.tree(files)]
        for p in parents:
            args += ["-p", p]
        return self.git(*args, input_bytes=message.encode(), env=env)

    def raw_commit(self, raw: bytes) -> str:
        return self.git("hash-object", "-t", "commit", "-w", "--stdin", input_bytes=raw)

    def set_ref(self, name: str, oid: str):
        self.git("update-ref", name, oid)

    def tree_of(self, commit: str) -> str:
        return self.git("rev-parse", f"{commit}^{{tree}}")


def snapshot(path: Path) -> str:
    """Hash every file's path, mode and bytes under path."""
    digest = hashlib.sha256()
    for dirpath, dirnames, filenames in os.walk(path):
        dirnames.sort()
        for name in sorted(filenames + dirnames):
            full = Path(dirpath) / name
            st = os.lstat(full)
            digest.update(str(full.relative_to(path)).encode() + oct(st.st_mode).encode())
            if stat.S_ISREG(st.st_mode):
                digest.update(full.read_bytes())
    return digest.hexdigest()


class ToolTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="privacy-history-test-"))
        os.chmod(self.tmp, 0o700)
        self.src = Fixture(self.tmp)
        self.msg = self.tmp / "final-message.txt"
        self.msg.write_text("Remove identifying content from the tracked tree\n")

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def run_tool(self, *args) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(TOOL), *args], capture_output=True, text=True)

    def rewrite(self, baseline, sanitized_commit, workspace=None, final=True, extra=()):
        workspace = workspace or self.tmp / "ws"
        args = [
            "rewrite",
            "--source", str(self.src.path),
            "--baseline", baseline,
            "--sanitized-commit", sanitized_commit,
            "--sanitized-tree", self.src.tree_of(sanitized_commit),
            "--workspace", str(workspace),
        ]
        if final:
            args += [
                "--final-author", "Example Person <person@users.noreply.example.invalid>",
                "--final-date", "1800000000 +0000",
                "--final-message-file", str(self.msg),
            ]
        else:
            args.append("--no-final-commit")
        return self.run_tool(*args, *extra)

    def ws_git(self, *args, ws=None) -> str:
        ws = ws or self.tmp / "ws"
        return subprocess.run(
            ["git", f"--git-dir={ws / 'repo.git'}", *args], capture_output=True, check=True, env=base_env()
        ).stdout.decode().strip()

    def ws_bytes(self, *args, ws=None) -> bytes:
        ws = ws or self.tmp / "ws"
        return subprocess.run(
            ["git", f"--git-dir={ws / 'repo.git'}", *args], capture_output=True, check=True, env=base_env()
        ).stdout

    def summary(self, ws=None) -> dict:
        ws = ws or self.tmp / "ws"
        return json.loads((ws / "evidence" / "summary.json").read_text())

    def mapping(self, ws=None) -> dict:
        ws = ws or self.tmp / "ws"
        rows = (ws / "evidence" / "mapping.tsv").read_text().splitlines()[1:]
        return {r.split("\t")[0]: tuple(r.split("\t")[1:]) for r in rows}

    def assert_ok(self, proc):
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def assert_refused(self, proc, fragment):
        self.assertEqual(proc.returncode, 3, proc.stdout + proc.stderr)
        self.assertIn(fragment, proc.stderr)
        self.assertNotIn("example-owner/demo.git", proc.stderr)
        # Diagnostics never carry raw paths (the fixtures all live under tmp).
        self.assertNotIn(str(self.tmp), proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)

    def assert_no_candidate(self, ws=None):
        """A failed run leaves no candidate ref and no success evidence."""
        ws = ws or self.tmp / "ws"
        refs = self.ws_git("for-each-ref", "--format=%(refname)", ws=ws).split()
        self.assertFalse([r for r in refs if r.startswith("refs/candidate/")], refs)
        self.assertIn(rh.REF_BASELINE, refs)  # private recovery copy is kept
        self.assertFalse((ws / "evidence" / "mapping.tsv").exists())
        self.assertFalse((ws / "evidence" / "summary.json").exists())
        status = (ws / "evidence" / "status").read_text()
        self.assertTrue(status.startswith("FAILED: "), status)
        self.assertNotIn(str(self.tmp), status)
        return status


class TransformTests(unittest.TestCase):
    def test_removes_only_comment_block(self):
        new, info = rh.transform_target(tray(1))
        self.assertEqual(new, tray(1, comment=""))
        self.assertEqual(info, {"first_line": 5, "removed_lines": 3})
        rh.check_removal_shape(tray(1), new)

    def test_crlf_preserved(self):
        new, info = rh.transform_target(tray(1, eol="\r\n"))
        self.assertEqual(new, tray(1, comment="", eol="\r\n"))

    def test_clean_blob_untouched(self):
        self.assertEqual(rh.transform_target(tray(1, NEUTRAL_COMMENT)), (tray(1, NEUTRAL_COMMENT), None))

    def test_unknown_shapes_refused(self):
        block = tray(1).replace(b"// The demo", b"/* The demo").replace(b"archives.\n", b"archives. */\n")
        for data in (
            block,  # block comment form
            tray(1) + f"// also {fake_ssh('other/x.git')}\n".encode(),  # second occurrence
            tray(1).replace(b"constexpr auto repositoryUrl", b"auto repositoryUrl"),  # no anchor
            tray(1) + tray(2),  # two anchors
        ):
            with self.assertRaises(rh.Refusal):
                rh.transform_target(data)


class RewriteTests(ToolTestCase):
    def linear_history(self):
        s = self.src
        c0 = s.commit({"README.md": README}, "Initial commit\n")
        c1 = s.commit({"README.md": README, TRAY: tray(1)}, "Add tray\n", parents=[c0])
        c2 = s.commit({"README.md": README, TRAY: tray(2)}, "Tune tray\n", parents=[c1])
        c3 = s.commit({"README.md": README + b"More.\n", TRAY: tray(2)}, "Docs only\n", parents=[c2])
        c4 = s.commit(
            {"README.md": README + b"More.\n", TRAY: tray(3, NEUTRAL_COMMENT)}, "Reword comment\n", parents=[c3]
        )
        s.set_ref("refs/heads/main", c4)
        return [c0, c1, c2, c3, c4]

    def test_exact_content_scope_with_final_commit(self):
        commits = self.linear_history()
        files = {"README.md": README + b"More.\n", TRAY: tray(3, NEUTRAL_COMMENT), "docs/new.md": b"Scrubbed.\n"}
        sanitized = self.src.commit(files, "Scrub\n", parents=[commits[-1]])
        self.src.set_ref("refs/heads/scrub", sanitized)
        before = snapshot(self.src.path)

        proc = self.rewrite(commits[-1], sanitized)
        self.assert_ok(proc)
        self.assertEqual(snapshot(self.src.path), before, "source repository was modified")

        ws = self.tmp / "ws"
        self.assertEqual(stat.S_IMODE(os.stat(ws).st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(os.stat(ws / "repo.git").st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(os.stat(ws / "evidence").st_mode), 0o700)
        for name in ("mapping.tsv", "summary.json", "status"):
            self.assertEqual(stat.S_IMODE(os.stat(ws / "evidence" / name).st_mode), 0o600)
        self.assertEqual((ws / "evidence" / "status").read_text(), "OK\n")
        self.assertEqual(self.ws_git("rev-parse", rh.REF_CANDIDATE), self.summary()["candidate_tip"])

        summary = self.summary()
        mapping = self.mapping()
        self.assertEqual(summary["history"]["baseline_commits"], 5)
        self.assertEqual(summary["history"]["changed"], 4)
        self.assertEqual(summary["history"]["unchanged"], 1)
        self.assertEqual(mapping[commits[0]], (commits[0], "unchanged"))
        for c in commits[1:]:
            self.assertEqual(mapping[c][1], "changed")
        final = summary["final_sanitized_tree_commit"]
        self.assertEqual(mapping["-"], (final, "final-sanitized-tree"))
        self.assertEqual(summary["candidate_tip"], final)
        self.assertEqual(self.ws_git("rev-parse", f"{final}^{{tree}}"), self.src.tree_of(sanitized))
        self.assertEqual(self.ws_git("rev-parse", f"{final}^"), summary["history"]["rewritten_baseline"])
        self.assertEqual(len(summary["rewritten_blobs"]), 2)
        self.assertTrue(all(b["removed_lines"] == 3 for b in summary["rewritten_blobs"]))

        for old in commits[1:]:
            new = mapping[old][0]
            diff = self.ws_git("diff-tree", "-r", "--name-only", "--no-commit-id", old, new)
            if old in commits[1:4]:
                self.assertEqual(diff, TRAY)
                new_tray = self.ws_bytes("cat-file", "blob", f"{new}:{TRAY}")
                self.assertNotRegex(new_tray, SSH_RE)
                self.assertIn(f'repositoryUrl = "{HTTPS}"'.encode(), new_tray)
            else:
                self.assertEqual(diff, "")
            self.assertEqual(self.ws_git("rev-parse", f"{old}:README.md"), self.ws_git("rev-parse", f"{new}:README.md"))

        # Nothing reachable from the candidate carries the SSH address; the
        # original history remains only in the private recovery ref.
        self.assertNotRegex(self.ws_bytes("log", "-p", "--format=%B", final), SSH_RE)
        self.assertRegex(self.ws_bytes("log", "-p", rh.REF_BASELINE), SSH_RE)
        # Evidence is outside the candidate tree.
        self.assertNotIn("evidence", self.ws_git("ls-tree", "-r", "--name-only", final))
        self.assertNotRegex((ws / "evidence" / "summary.json").read_bytes(), SSH_RE)

        # Independent re-verification and determinism of a second fresh run.
        verify = self.run_tool(
            "verify", "--workspace", str(ws), "--baseline", commits[-1],
            "--sanitized-tree", self.src.tree_of(sanitized), "--candidate", final,
        )
        self.assert_ok(verify)
        self.assertIn("not a privacy scan", verify.stdout)
        self.assert_ok(self.rewrite(commits[-1], sanitized, workspace=self.tmp / "ws2"))
        self.assertEqual(self.summary(self.tmp / "ws2")["candidate_tip"], final)

    def test_already_clean_history_is_noop(self):
        s = self.src
        c0 = s.commit({"README.md": README}, "Initial\n")
        c1 = s.commit({"README.md": README, TRAY: tray(1, NEUTRAL_COMMENT)}, "Add tray\n", parents=[c0])
        s.set_ref("refs/heads/main", c1)

        proc = self.rewrite(c1, c1, final=False)
        self.assert_ok(proc)
        summary = self.summary()
        self.assertEqual(summary["history"]["changed"], 0)
        self.assertEqual(summary["history"]["unchanged"], 2)
        self.assertEqual(summary["candidate_tip"], c1)
        self.assertIsNone(summary["final_sanitized_tree_commit"])
        self.assertEqual(summary["rewritten_blobs"], [])

        # With a final tree that differs, only the final commit is new.
        files = {"README.md": README + b"x\n", TRAY: tray(1, NEUTRAL_COMMENT)}
        sanitized = s.commit(files, "Scrub\n", parents=[c1])
        s.set_ref("refs/heads/scrub", sanitized)
        self.assert_ok(self.rewrite(c1, sanitized, workspace=self.tmp / "ws2"))
        summary = self.summary(self.tmp / "ws2")
        self.assertEqual(summary["history"]["rewritten_baseline"], c1)
        self.assertEqual(summary["history"]["changed"], 0)
        self.assertNotEqual(summary["candidate_tip"], c1)

    def test_affected_descendants_and_merge_topology(self):
        s = self.src
        root = s.commit({"README.md": README}, "Root\n")
        docs = s.commit({"README.md": README + b"docs\n"}, "Docs branch\n", parents=[root])
        feat = s.commit({"README.md": README, TRAY: tray(1)}, "Feature adds tray\n", parents=[root])
        other = s.commit({"README.md": README, "x.txt": b"x\n"}, "Other branch\n", parents=[root])
        merge = s.commit({"README.md": README + b"docs\n", TRAY: tray(1)}, "Merge feature\n", parents=[docs, feat])
        octo = s.commit(
            {"README.md": README + b"docs\n", TRAY: tray(2), "x.txt": b"x\n"},
            "Octopus\n",
            parents=[merge, other, docs],
        )
        tip = s.commit({"README.md": README + b"docs\n", TRAY: tray(2), "x.txt": b"x\n"}, "Empty change\n", parents=[octo])
        s.set_ref("refs/heads/main", tip)

        sanitized_files = {"README.md": README + b"docs\n", TRAY: tray(2, ""), "x.txt": b"x\n"}
        sanitized = s.commit(sanitized_files, "Scrub\n", parents=[tip])
        s.set_ref("refs/heads/scrub", sanitized)

        # The rewritten tip already equals the sanitized tree: no final commit.
        self.assert_ok(self.rewrite(tip, sanitized, final=False))
        summary = self.summary()
        mapping = self.mapping()
        self.assertIsNone(summary["final_sanitized_tree_commit"])
        self.assertEqual(summary["history"]["merge_commits"], 2)
        for c in (root, docs, other):
            self.assertEqual(mapping[c], (c, "unchanged"))
        for c in (feat, merge, octo, tip):
            self.assertEqual(mapping[c][1], "changed")
        self.assertEqual(self.ws_git("rev-parse", f"{mapping[merge][0]}^@").split(), [docs, mapping[feat][0]])
        self.assertEqual(
            self.ws_git("rev-parse", f"{mapping[octo][0]}^@").split(), [mapping[merge][0], other, docs]
        )
        self.assertEqual(
            self.ws_git("rev-list", "--topo-order", "--parents", summary["candidate_tip"]).count(" "),
            self.ws_git("rev-list", "--topo-order", "--parents", tip).count(" "),
        )
        self.assertEqual(self.ws_git("log", "--format=%s", summary["candidate_tip"]),
                         self.ws_git("log", "--format=%s", tip))

    def test_metadata_modes_and_attribution_preserved(self):
        s = self.src
        files = {
            "README.md": README,
            TRAY: tray(1),
            "scripts/run.sh": ("100755", b"#!/bin/sh\necho run\n"),
            "link": ("120000", b"README.md"),
            "vendor/lib": ("160000", "1" * 40),
        }
        c1 = s.commit(
            files, "Add tray\n\nBody line one.\nCo-authored-by: Helper <helper@example.invalid>",
            author=("Example Person", "person@users.noreply.example.invalid"),
            committer=("Tool Identity", "tool@localhost.invalid"), tz="-0730",
        )
        latin = (
            f"tree {s.tree({**files, TRAY: tray(2)})}\nparent {c1}\n"
            "author Ex\xe9mple Person <person@users.noreply.example.invalid> 1700001000 +0545\n"
            "committer Tool Identity <tool@localhost.invalid> 1700001001 +0545\n"
            "encoding ISO-8859-1\n\nR\xe9sum\xe9 tweak\n"
        ).encode("latin-1")
        c2 = s.raw_commit(latin)
        s.set_ref("refs/heads/main", c2)
        sanitized = s.commit({**files, TRAY: tray(2, "")}, "Scrub\n", parents=[c2])
        s.set_ref("refs/heads/scrub", sanitized)

        self.assert_ok(self.rewrite(c2, sanitized, final=False))
        mapping = self.mapping()
        for old in (c1, c2):
            new = mapping[old][0]
            self.assertNotEqual(old, new)
            old_raw = self.ws_bytes("cat-file", "commit", old)
            new_raw = self.ws_bytes("cat-file", "commit", new)
            strip = lambda raw: [l for l in raw.split(b"\n") if not l.startswith((b"tree ", b"parent "))]
            self.assertEqual(strip(old_raw), strip(new_raw))
            self.assertEqual(
                self.ws_git("ls-tree", "-r", old).replace(self.ws_git("rev-parse", f"{old}:{TRAY}"), "X"),
                self.ws_git("ls-tree", "-r", new).replace(self.ws_git("rev-parse", f"{new}:{TRAY}"), "X"),
            )
        self.assertIn(b"Co-authored-by: Helper", self.ws_bytes("cat-file", "commit", mapping[c1][0]))
        self.assertIn(HTTPS.encode(), self.ws_bytes("cat-file", "blob", f"{mapping[c2][0]}:README.md"))

    def test_sanitized_tip_tree_mismatch(self):
        commits = self.linear_history()
        files = {"README.md": README, TRAY: tray(3, NEUTRAL_COMMENT)}
        sanitized = self.src.commit(files, "Scrub\n", parents=[commits[-1]])
        self.src.set_ref("refs/heads/scrub", sanitized)

        proc = self.rewrite(commits[-1], sanitized, final=False)
        self.assert_refused(proc, "does not equal the sanitized tree")
        self.assert_no_candidate()

        wrong = self.run_tool(
            "rewrite", "--source", str(self.src.path), "--baseline", commits[-1],
            "--sanitized-commit", sanitized, "--sanitized-tree", self.src.tree_of(commits[-1]),
            "--workspace", str(self.tmp / "ws2"), "--no-final-commit",
        )
        self.assert_refused(wrong, "does not match --sanitized-tree")

        self.assert_ok(self.rewrite(commits[-1], sanitized, workspace=self.tmp / "ws3"))
        tip = self.summary(self.tmp / "ws3")["candidate_tip"]
        verify = self.run_tool(
            "verify", "--workspace", str(self.tmp / "ws3"), "--baseline", commits[-1],
            "--sanitized-tree", self.src.tree_of(commits[-1]), "--candidate", tip,
        )
        self.assert_refused(verify, "does not equal the sanitized tree")

    def test_tampered_candidate_rejected_by_verify(self):
        commits = self.linear_history()
        self.assert_ok(self.rewrite(commits[-1], commits[-1], final=False))
        ws = self.tmp / "ws"
        mapping_path = ws / "evidence" / "mapping.tsv"
        rows = mapping_path.read_text().splitlines()
        # Replace the rewritten tip with a copy whose message differs.
        old, new, _ = rows[-1].split("\t")
        raw = self.ws_bytes("cat-file", "commit", new).replace(b"Reword comment", b"Reworded comment")
        forged = subprocess.run(
            ["git", f"--git-dir={ws / 'repo.git'}", "hash-object", "-t", "commit", "-w", "--stdin"],
            input=raw, capture_output=True, check=True, env=base_env(),
        ).stdout.decode().strip()
        rows[-1] = f"{old}\t{forged}\tchanged"
        os.chmod(mapping_path, 0o600)
        mapping_path.write_text("\n".join(rows) + "\n")
        verify = self.run_tool(
            "verify", "--workspace", str(ws), "--baseline", commits[-1],
            "--sanitized-tree", self.src.tree_of(commits[-1]), "--candidate", forged,
        )
        self.assert_refused(verify, "differs from")


class SafetyTests(ToolTestCase):
    def simple(self):
        c = self.src.commit({"README.md": README, TRAY: tray(1)}, "Add tray\n")
        self.src.set_ref("refs/heads/main", c)
        sanitized = self.src.commit({"README.md": README, TRAY: tray(1, "")}, "Scrub\n", parents=[c])
        self.src.set_ref("refs/heads/scrub", sanitized)
        return c, sanitized

    def test_refuses_workspace_inside_source_or_checkout(self):
        c, sanitized = self.simple()
        before = snapshot(self.src.path)
        self.assert_refused(self.rewrite(c, sanitized, workspace=self.src.path / "ws"), "overlaps")
        self.assert_refused(self.rewrite(c, sanitized, workspace=self.src.path / ".git" / "ws"), "overlaps")
        other = Fixture(self.tmp, "governing")
        self.assert_refused(self.rewrite(c, sanitized, workspace=other.path / "ws"), "inside a Git checkout")
        protected = self.tmp / "protected"
        protected.mkdir()
        self.assert_refused(
            self.rewrite(c, sanitized, workspace=protected / "ws", extra=("--protect", str(protected))), "overlaps"
        )
        self.assertFalse((protected / "ws").exists())
        self.assertEqual(snapshot(self.src.path), before)

    def test_refuses_workspace_reuse(self):
        c, sanitized = self.simple()
        self.assert_ok(self.rewrite(c, sanitized))
        ws_before = snapshot(self.tmp / "ws")
        self.assert_refused(self.rewrite(c, sanitized), "already exists")
        self.assertEqual(snapshot(self.tmp / "ws"), ws_before)
        (self.tmp / "empty").mkdir()
        self.assert_refused(self.rewrite(c, sanitized, workspace=self.tmp / "empty"), "already exists")

    def test_refuses_unexpected_inputs(self):
        c, sanitized = self.simple()
        self.assert_refused(self.rewrite(c[:12], sanitized), "full lowercase object ID")
        self.assert_refused(self.rewrite("f" * 40, sanitized), "git fetch failed")
        tree_proc = self.run_tool(
            "rewrite", "--source", str(self.src.path), "--baseline", c, "--sanitized-commit", sanitized,
            "--sanitized-tree", self.src.tree_of(sanitized), "--workspace", str(self.tmp / "wsx"),
        )
        self.assert_refused(tree_proc, "--final-author")
        self.assertFalse((self.tmp / "wsx").exists())

    def test_refuses_signature_in_unexpected_path(self):
        c0 = self.src.commit({"docs/notes.md": f"Clone {fake_ssh()}\n".encode()}, "Notes\n")
        c1 = self.src.commit({"docs/notes.md": b"Clean\n"}, "Clean\n", parents=[c0])
        self.src.set_ref("refs/heads/main", c1)
        self.assert_refused(self.rewrite(c1, c1, final=False), "outside the known target")

    def test_signed_commits(self):
        s = self.src
        sig = (
            "gpgsig -----BEGIN PGP SIGNATURE-----\n \n FABRICATEDSIGNATURE\n -----END PGP SIGNATURE-----\n"
        )
        def signed(tree, parent=None):
            head = f"tree {tree}\n" + (f"parent {parent}\n" if parent else "")
            ident = "Example Person <person@users.noreply.example.invalid> 1700000000 +0000"
            return s.raw_commit(f"{head}author {ident}\ncommitter {ident}\n{sig}\nSigned\n".encode())

        # A signed commit that needs no change keeps its exact bytes and ID.
        early = signed(s.tree({"README.md": README}))
        later = s.commit({"README.md": README, TRAY: tray(1)}, "Add tray\n", parents=[early])
        s.set_ref("refs/heads/main", later)
        sanitized = s.commit({"README.md": README, TRAY: tray(1, "")}, "Scrub\n", parents=[later])
        s.set_ref("refs/heads/scrub", sanitized)
        self.assert_ok(self.rewrite(later, sanitized, final=False))
        self.assertEqual(self.mapping()[early], (early, "unchanged"))

        # A signed commit that would have to change is refused.
        bad = signed(s.tree({"README.md": README, TRAY: tray(1)}), early)
        s.set_ref("refs/heads/signed", bad)
        proc = self.rewrite(bad, sanitized, workspace=self.tmp / "ws2", final=False)
        self.assert_refused(proc, "categories: signature")
        self.assertNotIn("gpgsig", proc.stderr)
        self.assert_no_candidate(self.tmp / "ws2")



class RepairRegressionTests(ToolTestCase):
    def base_history(self):
        s = self.src
        c0 = s.commit({"README.md": README}, "Initial commit\n")
        c1 = s.commit({"README.md": README, TRAY: tray(1)}, "Add tray\n", parents=[c0])
        s.set_ref("refs/heads/main", c1)
        return c1

    def shipped_files(self) -> dict:
        files = {}
        for name in SHIPPED:
            path = HERE / name
            mode = "100755" if os.stat(path).st_mode & stat.S_IXUSR else "100644"
            files[f"tools/privacy-history/{name}"] = (mode, path.read_bytes())
        return files

    def test_shipped_files_pass_the_guard(self):
        for name in SHIPPED:
            data = (HERE / name).read_bytes()
            self.assertFalse(rh.has_signature(data), name)
        # The guard itself is not weakened: runtime-built values still hit.
        self.assertTrue(rh.SSH_ADDRESS_RE.search(fake_ssh().encode()))
        self.assertTrue(rh.SSH_ADDRESS_RE.search(("ssh:" + "//" + "git" + AT + "h.example.invalid/x").encode()))
        self.assertTrue(rh.REMOTE_SETTING_RE.search(FAKE_SETTING.encode()))

    def test_shipped_tool_files_in_sanitized_tree_end_to_end(self):
        c1 = self.base_history()
        files = {"README.md": README, TRAY: tray(1, ""), **self.shipped_files()}
        sanitized = self.src.commit(files, "Scrub and add tooling\n", parents=[c1])
        self.src.set_ref("refs/heads/scrub", sanitized)

        self.assert_ok(self.rewrite(c1, sanitized))
        summary = self.summary()
        tip = summary["candidate_tip"]
        self.assertEqual(self.ws_git("rev-parse", rh.REF_CANDIDATE), tip)
        listed = self.ws_git("ls-tree", "-r", "--name-only", tip).split()
        for name in SHIPPED:
            self.assertIn(f"tools/privacy-history/{name}", listed)
        verify = self.run_tool(
            "verify", "--workspace", str(self.tmp / "ws"), "--baseline", c1,
            "--sanitized-tree", self.src.tree_of(sanitized), "--candidate", tip,
        )
        self.assert_ok(verify)

        # A fabricated address in an ordinary reachable file is still refused,
        # after construction, and leaves no usable candidate behind.
        leaky = self.src.commit(
            {**files, "docs/ordinary.md": f"Mirror: {fake_ssh()}\n".encode()}, "Leak\n", parents=[c1]
        )
        self.src.set_ref("refs/heads/leaky", leaky)
        proc = self.rewrite(c1, leaky, workspace=self.tmp / "ws2")
        self.assert_refused(proc, "contains an SSH Git address")
        self.assertNotIn("ordinary.md", proc.stderr)
        self.assertIn("contains an SSH Git address", self.assert_no_candidate(self.tmp / "ws2"))

    def test_source_change_after_construction_leaves_no_candidate(self):
        c1 = self.base_history()
        sanitized = self.src.commit({"README.md": README, TRAY: tray(1, "")}, "Scrub\n", parents=[c1])
        self.src.set_ref("refs/heads/scrub", sanitized)
        real = rh.source_ref_snapshot
        calls = []

        def drifting(source):
            calls.append(source)
            return real(source) + (b"drift" if len(calls) > 1 else b"")

        stderr, stdout = io.StringIO(), io.StringIO()
        old_umask = os.umask(0o022)
        os.umask(old_umask)
        try:
            with mock.patch.object(rh, "source_ref_snapshot", drifting), \
                    contextlib.redirect_stderr(stderr), contextlib.redirect_stdout(stdout):
                code = rh.main([
                    "rewrite", "--source", str(self.src.path), "--baseline", c1,
                    "--sanitized-commit", sanitized, "--sanitized-tree", self.src.tree_of(sanitized),
                    "--workspace", str(self.tmp / "ws"), "--no-final-commit",
                ])
        finally:
            os.umask(old_umask)
        self.assertEqual(code, 3)
        self.assertEqual(len(calls), 2)
        self.assertIn("changed during the run", stderr.getvalue())
        self.assertEqual(stdout.getvalue(), "")
        self.assertNotIn("OK", (self.tmp / "ws" / "evidence" / "status").read_text())
        self.assert_no_candidate()

    def test_source_queries_fail_closed(self):
        unborn = Fixture(self.tmp, "unborn")
        with self.assertRaises(rh.Refusal):
            rh.source_ref_snapshot(unborn.path)
        plain = self.tmp / "plain"
        plain.mkdir()
        with self.assertRaises(rh.Refusal):
            rh.source_ref_snapshot(plain)
        with self.assertRaises(rh.Refusal) as ctx:
            rh.source_locations(plain)
        self.assertNotIn(str(self.tmp), str(ctx.exception))

    def test_diagnostics_redact_paths_headers_and_git_errors(self):
        sensitive = "sentinel-user-0xfab"
        s = self.src
        c0 = s.commit({f"home/{sensitive}/notes.md": f"Clone {fake_ssh()}\n".encode()}, "Notes\n")
        s.set_ref("refs/heads/main", c0)
        proc = self.rewrite(c0, c0, final=False)
        self.assert_refused(proc, "outside the known target")
        self.assertNotIn(sensitive, proc.stderr)
        self.assertNotIn(sensitive, self.assert_no_candidate())

        # An unknown header on a commit that must change is named by category only.
        base = s.commit({"README.md": README}, "Base\n")
        ident = "Example Person <person@users.noreply.example.invalid> 1700000000 +0000"
        odd = s.raw_commit(
            f"tree {s.tree({'README.md': README, TRAY: tray(1)})}\nparent {base}\n"
            f"author {ident}\ncommitter {ident}\nx-{sensitive} value\n\nOdd\n".encode()
        )
        s.set_ref("refs/heads/odd", odd)
        proc = self.rewrite(odd, odd, workspace=self.tmp / "ws2", final=False)
        self.assert_refused(proc, "categories: unrecognized")
        self.assertNotIn(sensitive, proc.stderr)
        self.assertNotIn(sensitive, self.assert_no_candidate(self.tmp / "ws2"))

        # A Git error (missing object) reports the subcommand and status only.
        proc = self.rewrite("e" * 40, c0, workspace=self.tmp / "ws3", final=False)
        self.assert_refused(proc, "git fetch failed with status")
        self.assertNotIn("fatal", proc.stderr)
        self.assertNotIn("upload-pack", proc.stderr)
        status = (self.tmp / "ws3" / "evidence" / "status").read_text()
        self.assertNotIn(str(self.tmp), status)
        self.assertNotIn("fatal", status)

        # An unreadable input file at a sensitive path is not echoed.
        self.msg = self.tmp / sensitive / "message.txt"
        proc = self.rewrite(c0, c0, workspace=self.tmp / "ws4")
        self.assert_refused(proc, "final message file could not be read")
        self.assertNotIn(sensitive, proc.stderr)
        self.assertFalse((self.tmp / "ws4").exists())

    def test_symlink_target_with_memoised_blob_refused(self):
        s = self.src
        c1 = s.commit({"README.md": README, TRAY: tray(1)}, "Add tray\n")
        # Same blob ID, now as a symlink entry at the target path.
        c2 = s.commit({"README.md": README, TRAY: ("120000", tray(1))}, "Symlink tray\n", parents=[c1])
        self.assertEqual(
            s.git("rev-parse", f"{c1}:{TRAY}"), s.git("rev-parse", f"{c2}:{TRAY}")
        )
        s.set_ref("refs/heads/main", c2)
        sanitized = s.commit({"README.md": README, TRAY: tray(1, "")}, "Scrub\n", parents=[c2])
        s.set_ref("refs/heads/scrub", sanitized)
        proc = self.rewrite(c2, sanitized)
        self.assert_refused(proc, "not a regular file")
        self.assert_no_candidate()


if __name__ == "__main__":
    unittest.main()
