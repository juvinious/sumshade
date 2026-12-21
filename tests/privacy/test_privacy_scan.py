"""Regression tests for scripts/privacy_scan.py using synthetic fixtures only.

Every leak value below is invented for the test. Credential-shaped values are
assembled at run time so that no token-shaped string is tracked.
"""

import gzip
import io
import os
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCANNER = ROOT / "scripts" / "privacy_scan.py"
FIXTURES = Path(__file__).resolve().parent / "fixtures"

# Synthetic identity values used by fixtures (not real accounts or hosts).
SYNTHETIC_VALUES = ["fixtureperson", "fixturehost", "fixture-leaker", "leak-fixture.net",
                    "buildbox.lan", "192.168.77.10", "fixture-owner", "10.20.30.40"]


def run(*args, env=None):
    full_env = dict(os.environ)
    full_env.pop("SUMSHADE_PRIVACY_FORBID", None)
    full_env.update(env or {})
    proc = subprocess.run([sys.executable, "-B", str(SCANNER), *args], capture_output=True,
                          text=True, env=full_env, check=False)
    return proc.returncode, proc.stdout + proc.stderr


def categories(output):
    cats = {}
    for line in output.splitlines():
        if line.startswith("privacy_scan: ") and "(" in line and line.split(": ")[1] in (
            "credential", "personal_home_path", "local_identity", "scm_ssh_remote",
            "contact_email", "private_network", "archive_metadata", "commit_identity"):
            _, cat, rest = line.split(": ", 2)
            cats[cat] = int(rest.split(" ")[0])
    return cats


class Base(unittest.TestCase):
    def assertRedacted(self, output, *values):
        for value in list(values) + SYNTHETIC_VALUES:
            self.assertNotIn(value.lower(), output.lower(), "scanner output must not echo matched text")


class FixtureTests(Base):
    def test_negative_fixtures_pass(self):
        # Also with identity derivation from this machine enabled.
        for extra in (["--no-derive"], []):
            code, out = run(*extra, "--path", str(FIXTURES / "negative"))
            self.assertEqual(code, 0, out)
            self.assertIn("PASS", out)

    def test_each_positive_fixture_is_detected(self):
        expected = {
            "home_paths.txt": "personal_home_path",
            "contact.md": "contact_email",
            "private_network.md": "private_network",
        }
        for name, cat in expected.items():
            with self.subTest(name=name):
                code, out = run("--no-derive", "--path", str(FIXTURES / "positive" / name))
                self.assertEqual(code, 1, out)
                self.assertIn(cat, categories(out))
                self.assertRedacted(out)

    def test_ssh_remote_is_detected_and_redacted(self):
        # The fabricated scp-style address and remote setting name are built
        # at run time so that no tracked file contains an address-shaped
        # string (the history-rewrite guard scans every reachable blob).
        setting = ".".join(["remote", "origin", "url"])
        address = "git" + "@" + "leak-fixture.net" + ":" + "fixture-owner/sumshade.git"
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp, "remote.txt")
            p.write_text(f"{setting} = {address}\n")
            code, out = run("--no-derive", "--path", str(p))
        self.assertEqual(code, 1, out)
        self.assertEqual(categories(out), {"scm_ssh_remote": 1}, out)
        self.assertRedacted(out, address, setting)

    def test_private_network_counts(self):
        _, out = run("--no-derive", "--path", str(FIXTURES / "positive" / "private_network.md"))
        self.assertEqual(categories(out)["private_network"], 6)

    def test_identity_is_compared_in_memory(self):
        path = str(FIXTURES / "positive" / "identity.txt")
        code, out = run("--no-derive", "--path", path)
        self.assertEqual(code, 0, out)
        code, out = run("--no-derive", "--identity", "fixtureperson", "--path", path)
        self.assertEqual(code, 1, out)
        self.assertEqual(categories(out), {"local_identity": 1})
        code, out = run("--no-derive", "--identity-env", "FIXTURE_ID", "--path", path,
                        env={"FIXTURE_ID": "fixturehost"})
        self.assertEqual(categories(out), {"local_identity": 1})
        self.assertRedacted(out)

    def test_login_name_is_derived_from_environment(self):
        path = str(FIXTURES / "positive" / "identity.txt")
        code, out = run("--path", path, env={"LOGNAME": "fixtureperson", "USER": "fixtureperson"})
        self.assertEqual(code, 1, out)
        self.assertIn("local_identity", categories(out))
        self.assertRedacted(out)

    def test_generic_identities_are_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp, "doc.md")
            p.write_text("The GitHub runner as root builds with the tester account.\n")
            code, out = run("--path", str(p), env={"LOGNAME": "runner", "USER": "runner"})
            self.assertEqual(code, 0, out)

    def test_forbid_environment_variable(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp, "notes.txt")
            p.write_text("source dir /srv/synthetic-checkout-7731/src\n")
            code, out = run("--no-derive", "--path", str(p),
                            env={"SUMSHADE_PRIVACY_FORBID": "/srv/synthetic-checkout-7731/src"})
            self.assertEqual(code, 1, out)
            self.assertRedacted(out, "synthetic-checkout-7731")

    def test_credential_is_urgent_and_redacted(self):
        token = "gh" + "p_" + "Q" * 18 + "7" * 18
        key_header = "-----BEGIN " + "OPENSSH PRIVATE" + " KEY-----"
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "a.env").write_text(f"export TOKEN={token}\n")
            Path(tmp, "b.pem").write_text(key_header + "\n")
            Path(tmp, "c.ini").write_text("password = 'fixture-not-a-password'\n")
            code, out = run("--no-derive", "--path", tmp)
        self.assertEqual(code, 1, out)
        self.assertEqual(categories(out)["credential"], 3)
        self.assertIn("URGENT", out)
        self.assertRedacted(out, token, "OPENSSH", "fixture-not-a-password")

    def test_private_path_in_file_name_is_redacted(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "fixtureperson-notes.txt").write_text("clean\n")
            Path(tmp, "clean.txt").write_text("clean\n")
            code, out = run("--no-derive", "--identity", "fixtureperson", "--path", tmp)
        self.assertEqual(code, 1, out)
        self.assertIn("<redacted path #1>:name: local_identity", out)
        self.assertRedacted(out)


def make_archive(path, members, *, uname="", gzip_name=False):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w", format=tarfile.GNU_FORMAT) as tar:
        for name, data in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mode = 0o755
            info.uname = uname
            info.gname = uname
            tar.addfile(info, io.BytesIO(data))
    with open(path, "wb") as raw:
        with gzip.GzipFile(filename="payload.tar" if gzip_name else "", mode="wb", fileobj=raw, mtime=0) as gz:
            gz.write(buf.getvalue())


class ArchiveTests(Base):
    top = "sumshade-v0.0.0-linux-x86_64/"

    def clean_members(self):
        elf = b"\x7fELF\x02\x01\x01\x00" + b"\x00" * 64 + b"https://github.com/example-owner/sumshade\x00"
        elf += "Version v0.0.0".encode("utf-16-le") + b"\x00\x00"
        return {
            self.top + "bin/sumshade": elf,
            self.top + "share/applications/sumshade.desktop": b"[Desktop Entry]\nExec=sumshade\n",
            self.top + "INSTALL.txt": b"Bind /home/you/.local/bin/sumshade\n",
        }

    def test_clean_archive_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = Path(tmp, "a.tar.gz")
            make_archive(a, self.clean_members())
            code, out = run("--no-derive", "--archive", str(a))
        self.assertEqual(code, 0, out)

    def test_executable_and_docs_are_scanned(self):
        members = self.clean_members()
        # ASCII path in the executable, UTF-16 path (QStringLiteral) and a doc leak.
        members[self.top + "bin/sumshade"] += b"/home/fixture-leaker/src/app/main.cpp\x00"
        members[self.top + "bin/sumshade"] += "/srv/synth-src-4410/app".encode("utf-16-le") + b"\x00\x00"
        members[self.top + "INSTALL.txt"] += b"Contact fixture.person@leak-fixture.net\n"
        with tempfile.TemporaryDirectory() as tmp:
            a = Path(tmp, "a.tar.gz")
            make_archive(a, members)
            code, out = run("--no-derive", "--archive", str(a),
                            env={"SUMSHADE_PRIVACY_FORBID": "/srv/synth-src-4410"})
        self.assertEqual(code, 1, out)
        self.assertEqual(categories(out),
                         {"personal_home_path": 1, "local_identity": 1, "contact_email": 1})
        self.assertIn(self.top + "bin/sumshade:binary: personal_home_path", out)
        self.assertRedacted(out, "synth-src-4410")

    def test_archive_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = Path(tmp, "a.tar.gz")
            make_archive(a, self.clean_members(), uname="fixtureperson", gzip_name=True)
            code, out = run("--no-derive", "--archive", str(a))
        self.assertEqual(code, 1, out)
        self.assertEqual(categories(out)["archive_metadata"], 7)  # gzip name + 3 x (uname, gname)
        self.assertIn("<archive>:gzip: archive_metadata", out)
        self.assertRedacted(out)

    def test_archive_name_is_never_printed(self):
        with tempfile.TemporaryDirectory() as tmp:
            for base, name_finding in (("sumshade-fixtureperson.tar.gz", True),
                                       ("sumshade-v9.9.9-linux-x86_64.tar.gz", False)):
                a = Path(tmp, base)
                make_archive(a, self.clean_members(), gzip_name=True)
                code, out = run("--no-derive", "--identity", "fixtureperson", "--archive", str(a))
                self.assertEqual(code, 1, out)
                self.assertIn("<archive>:gzip: archive_metadata", out)
                self.assertEqual("<redacted archive name>:name: local_identity" in out, name_finding, out)
                self.assertNotIn(base, out)
                self.assertNotIn(tmp, out)
                self.assertRedacted(out)

    def test_wrapper_redacts_archive_paths_and_revisions(self):
        wrapper = ROOT / "scripts" / "check-privacy.sh"
        env = dict(os.environ, SUMSHADE_PRIVACY_FORBID="")
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp, "fixtureperson-dir")
            d.mkdir()
            a = d / "fixturehost-sumshade.tar.gz"
            make_archive(a, self.clean_members())
            missing = d / "fixturehost-missing.tar.gz"
            for args, code in ((["--archive", str(a)], 0),
                               (["--archive", str(missing)], 1),
                               (["--history", "fixtureperson-no-such-rev"], 1)):
                with self.subTest(args=args[0], code=code):
                    proc = subprocess.run(["bash", str(wrapper), "--skip-self-tests", *args],
                                          capture_output=True, text=True, env=env, check=False)
                    out = proc.stdout + proc.stderr
                    self.assertEqual(proc.returncode, code, out)
                    self.assertRedacted(out, str(d))

    def test_unreadable_archive_is_an_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = Path(tmp, "a.tar.gz")
            a.write_bytes(b"not an archive")
            code, out = run("--no-derive", "--archive", str(a))
        self.assertEqual(code, 2, out)


class GitTests(Base):
    def git(self, repo, *args, env=None):
        e = dict(os.environ, GIT_AUTHOR_NAME="Fixture", GIT_AUTHOR_EMAIL="fixture@example.com",
                 GIT_COMMITTER_NAME="Fixture", GIT_COMMITTER_EMAIL="fixture@example.com",
                 GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
        e.update(env or {})
        subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, env=e)

    def test_tracked_and_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            self.git(repo, "init", "-q")
            (repo / "README.md").write_text("Built in /home/fixture-leaker/src\n")
            (repo / "untracked.txt").write_text("fixture.person@leak-fixture.net\n")
            self.git(repo, "add", "README.md")
            self.git(repo, "commit", "-q", "-m", "first")
            code, out = run("--no-derive", "--tracked", str(repo))
            self.assertEqual(categories(out), {"personal_home_path": 1}, out)  # untracked ignored

            (repo / "README.md").write_text("Built in /home/you/src\n")
            self.git(repo, "commit", "-q", "-am", "scrub")
            code, out = run("--no-derive", "--tracked", str(repo))
            self.assertEqual(code, 0, out)
            # The earlier blob is still reachable from HEAD.
            code, out = run("--no-derive", "--history", "HEAD", "--repo", str(repo))
            self.assertEqual(categories(out), {"personal_home_path": 1}, out)

            self.git(repo, "commit", "-q", "--allow-empty", "-m", "see http://buildbox.lan/x",
                     env={"GIT_AUTHOR_EMAIL": "fixture.person@leak-fixture.net"})
            code, out = run("--no-derive", "--history", "HEAD", "--repo", str(repo))
            self.assertEqual(categories(out),
                             {"personal_home_path": 1, "private_network": 1, "commit_identity": 1}, out)
            self.assertRedacted(out)

    def make_repo(self, tmp, files):
        repo = Path(tmp)
        self.git(repo, "init", "-q")
        for rel, data in files.items():
            path = Path(os.fsdecode(os.path.join(os.fsencode(repo), os.fsencode(rel))))
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        self.git(repo, "add", "-A")
        self.git(repo, "commit", "-q", "-m", "fixtures")
        return repo

    LEAK = b"Built in /home/fixture-leaker/src\n"

    def test_shared_blob_inside_and_outside_exclusion(self):
        # The same leaking blob at an excluded fixture path and at an ordinary
        # path sorting before or after it: it must be found in every case,
        # independent of the order in which Git lists objects.
        for other in ("aaa/copy.txt", "tests/privacy/fixtures/a.txt", "zzz/copy.txt"):
            with self.subTest(other=other), tempfile.TemporaryDirectory() as tmp:
                repo = self.make_repo(tmp, {"tests/privacy/fixtures/positive/a.txt": self.LEAK,
                                            other: self.LEAK})
                _, out = run("--no-derive", "--tracked", str(repo))
                self.assertEqual(categories(out), {"personal_home_path": 1}, out)
                _, out = run("--no-derive", "--history", "HEAD", "--repo", str(repo))
                self.assertEqual(categories(out), {"personal_home_path": 1}, out)
                self.assertRedacted(out)
        # Only inside the exclusion: nothing to report.
        with tempfile.TemporaryDirectory() as tmp:
            repo = self.make_repo(tmp, {"tests/privacy/fixtures/positive/a.txt": self.LEAK,
                                        "tests/privacy/test_privacy_scan.py": self.LEAK})
            for mode in (["--tracked", str(repo)], ["--history", "HEAD", "--repo", str(repo)]):
                code, out = run("--no-derive", *mode)
                self.assertEqual(code, 0, out)

    def test_shared_blob_in_an_earlier_commit_only(self):
        # The leaking copy outside the exclusion exists only in history.
        with tempfile.TemporaryDirectory() as tmp:
            repo = self.make_repo(tmp, {"tests/privacy/fixtures/positive/a.txt": self.LEAK,
                                        "docs/old.txt": self.LEAK})
            self.git(repo, "rm", "-q", "docs/old.txt")
            self.git(repo, "commit", "-q", "-m", "drop")
            code, out = run("--no-derive", "--tracked", str(repo))
            self.assertEqual(code, 0, out)
            _, out = run("--no-derive", "--history", "HEAD", "--repo", str(repo))
            self.assertEqual(categories(out), {"personal_home_path": 1}, out)

    def test_clean_blob_reused_at_identifying_path(self):
        clean = b"nothing to see\n"
        with tempfile.TemporaryDirectory() as tmp:
            repo = self.make_repo(tmp, {"notes.txt": clean, "fixtureperson-notes/notes.txt": clean})
            ident = ["--no-derive", "--identity", "fixtureperson"]
            _, out = run(*ident, "--tracked", str(repo))
            self.assertEqual(categories(out), {"local_identity": 1}, out)
            # The directory entry and the file path are both reported; the
            # shared clean blob is scanned once and reports nothing.
            _, out = run(*ident, "--history", "HEAD", "--repo", str(repo))
            self.assertEqual(categories(out), {"local_identity": 2}, out)
            self.assertIn("<redacted path #1>:name: local_identity", out)
            self.assertIn("<redacted path #2>:name: local_identity", out)
            self.assertRedacted(out)

    def test_identifying_path_renamed_away_is_found_in_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = self.make_repo(tmp, {"fixturehost.cfg": b"x\n"})
            self.git(repo, "mv", "fixturehost.cfg", "portable.cfg")
            self.git(repo, "commit", "-q", "-m", "rename")
            ident = ["--no-derive", "--identity", "fixturehost"]
            code, out = run(*ident, "--tracked", str(repo))
            self.assertEqual(code, 0, out)
            _, out = run(*ident, "--history", "HEAD", "--repo", str(repo))
            self.assertEqual(categories(out), {"local_identity": 1}, out)
            self.assertRedacted(out)

    def test_paths_with_unusual_characters(self):
        files = {
            b"dir with space/new\nline-fixtureperson.txt": b"clean\n",
            b"tab\tname.txt": self.LEAK,
            b"latin-\xe9-\xff.txt": self.LEAK.replace(b"leaker", b"leaker2"),
            b"-leading-dash.txt": b"clean\n",
            "quote\"s\u00e9.txt".encode(): b"clean\n",
        }
        with tempfile.TemporaryDirectory() as tmp:
            repo = self.make_repo(tmp, files)
            ident = ["--no-derive", "--identity", "fixtureperson"]
            _, out = run(*ident, "--tracked", str(repo))
            self.assertEqual(categories(out), {"local_identity": 1, "personal_home_path": 2}, out)
            _, out = run(*ident, "--history", "HEAD", "--repo", str(repo))
            self.assertEqual(categories(out), {"local_identity": 1, "personal_home_path": 2}, out)
            for mode in (["--tracked", str(repo)], ["--history", "HEAD", "--repo", str(repo)]):
                _, out = run(*ident, *mode)
                self.assertRedacted(out)
                for line in out.splitlines():
                    self.assertRegex(line, r"^(privacy_scan: |\S.*:(\d+|name|binary|header): [a-z_]+$)")
                    self.assertTrue(line.isascii() and line.isprintable(), repr(line))
            # A clean path with control characters is displayed escaped.
            _, out = run("--no-derive", "--tracked", str(repo))
            self.assertIn("tab\\x{9}name.txt:1: personal_home_path", out)

    def test_exclusions_are_narrow(self):
        names = ("tests/privacy/fixtures/positive/a.txt",          # excluded (directory prefix)
                 "tests/privacy/fixtures/positive/sub/b.txt",      # excluded (directory prefix)
                 "tests/privacy/test_privacy_scan.py",             # excluded (exact path)
                 "tests/privacy/fixtures/negative/b.txt",
                 "tests/privacy/fixtures/positive-extra/c.txt",    # sibling sharing the prefix name
                 "tests/privacy/fixtures/positive.txt",
                 "tests/privacy/test_privacy_scan.py.orig",        # starts with the exact file name
                 "tests/privacy/test_privacy_scan.pyc",
                 "other/tests/privacy/test_privacy_scan.py")
        with tempfile.TemporaryDirectory() as tmp:
            # Distinct contents so that each scanned path contributes a finding.
            # An earlier commit has a directory where the excluded file is now.
            repo = self.make_repo(tmp, {"tests/privacy/test_privacy_scan.py/inner.txt":
                                        b"Built in /home/fixture-leaker-inner/src\n"})
            self.git(repo, "rm", "-q", "-r", "tests/privacy/test_privacy_scan.py")
            for i, n in enumerate(names):
                (repo / n).parent.mkdir(parents=True, exist_ok=True)
                (repo / n).write_bytes(b"Built in /home/fixture-leaker%d/src\n" % i)
            self.git(repo, "add", "-A")
            self.git(repo, "commit", "-q", "-m", "fixtures")
            _, out = run("--no-derive", "--tracked", str(repo))
            self.assertEqual(categories(out), {"personal_home_path": 6}, out)
            _, out = run("--no-derive", "--history", "HEAD", "--repo", str(repo))
            self.assertEqual(categories(out), {"personal_home_path": 7}, out)

    def test_commit_identity_headers(self):
        ident = ["--no-derive", "--identity", "fixtureperson", "--identity", "fixturehost"]
        cases = [
            # (author name, author e-mail, expected categories)
            ("Fixture Maintainer", "fixture@example.com", {}),
            ("Waywr", "waywr@localhost", {}),
            # Public attribution: noreply login and the matching display name.
            ("fixtureperson", "4242+fixtureperson@users.noreply.github.com", {}),
            ("FixturePerson", "fixtureperson@users.noreply.github.com", {}),
            # Private display name with an otherwise allowed address.
            ("fixtureperson", "fixture@example.com", {"local_identity": 1}),
            # Targeted identifier inside an allowed address.
            ("Fixture", "fixturehost@example.com", {"local_identity": 1}),
            ("Fixture", "dev.fixtureperson@build.test", {"local_identity": 1}),
            # Public login does not exempt other identifiers in the same header.
            ("fixtureperson on fixturehost", "1+fixtureperson@users.noreply.github.com",
             {"local_identity": 1}),
            ("fixtureperson", "1+someone-else@users.noreply.github.com", {"local_identity": 1}),
            # Malformed noreply-looking address and private domains.
            ("Fixture", "x+y+z@users.noreply.github.com.leak-fixture.net", {"commit_identity": 1}),
            ("Fixture", "fixture.person@leak-fixture.net", {"commit_identity": 1}),
            ("Fixture /home/fixture-leaker", "fixture@example.com", {"personal_home_path": 1}),
        ]
        for name, email, expected in cases:
            with self.subTest(name=name, email=email), tempfile.TemporaryDirectory() as tmp:
                repo = Path(tmp)
                self.git(repo, "init", "-q")
                self.git(repo, "commit", "-q", "--allow-empty", "-m", "empty",
                         env={"GIT_AUTHOR_NAME": name, "GIT_AUTHOR_EMAIL": email})
                code, out = run(*ident, "--history", "HEAD", "--repo", str(repo))
                self.assertEqual(categories(out), expected, out)
                self.assertEqual(code, 1 if expected else 0, out)
                self.assertRedacted(out, email)

    def test_committer_and_tagger_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            self.git(repo, "init", "-q")
            self.git(repo, "commit", "-q", "--allow-empty", "-m", "empty",
                     env={"GIT_COMMITTER_NAME": "fixtureperson"})
            self.git(repo, "tag", "-a", "-m", "release", "v0.0.1",
                     env={"GIT_COMMITTER_EMAIL": "fixture.person@leak-fixture.net"})
            _, out = run("--no-derive", "--identity", "fixtureperson", "--history", "v0.0.1",
                         "--repo", str(repo))
            self.assertEqual(categories(out), {"local_identity": 1, "commit_identity": 1}, out)
            self.assertRedacted(out)

    def test_positive_fixtures_are_excluded_from_tracked_scan(self):
        code, out = run("--tracked", str(ROOT))
        # The repository itself must be clean (this is the tracked-tree gate).
        self.assertEqual(code, 0, out)


if __name__ == "__main__":
    unittest.main()
