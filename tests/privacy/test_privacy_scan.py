"""Regression tests for scripts/privacy_scan.py using synthetic fixtures only.

Every leak value below is invented for the test. Credential-shaped values are
assembled at run time so that no token-shaped string is tracked.

The tests do not depend on the ambient login, home directory, host name, Git
configuration or an inherited SUMSHADE_PRIVACY_FORBID:

* every child process gets an environment built from scratch (synthetic login
  and home, no user/system Git configuration, no inherited GIT_* variables and
  no forbidden values unless a test supplies them);
* tests of matching and redaction use --no-derive with explicit synthetic
  identities;
* tests of identity derivation itself run the scanner module in process with
  controlled inputs (the host name and Git identity lookups are mocked inside
  this module only);
* the scanner and wrapper always derive the host name and FQDN when
  derivation is enabled, so every child process runs with a private test-only
  harness: a sitecustomize module written at run time to this suite's
  temporary directory and put on the child's PYTHONPATH. It replaces only
  socket.gethostname and socket.getfqdn with values supplied by the test
  (and fails if none are supplied); the real scanner file and wrapper run
  unchanged, so scan output, matching and redaction are the real ones. Normal
  wrapper and release invocations never see the harness;
* wrapper tests run the real wrapper and scanner from a synthetic repository
  whose tracked tree is controlled.
"""

import contextlib
import gzip
import importlib.util
import io
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
SCANNER = ROOT / "scripts" / "privacy_scan.py"
WRAPPER = ROOT / "scripts" / "check-privacy.sh"
FIXTURES = Path(__file__).resolve().parent / "fixtures"

# Synthetic identity values used by fixtures (not real accounts or hosts).
SYNTHETIC_VALUES = ["fixtureperson", "fixturehost", "fixture-leaker", "leak-fixture.net",
                    "buildbox.lan", "192.168.77.10", "fixture-owner", "10.20.30.40"]

# Controlled identities for child processes and derivation tests, assembled at
# run time. "runner" is the GitHub-hosted runner login (a placeholder account).
SYNTH_LOGIN = "-".join(("synthetic", "login", "q7k"))
SYNTH_HOST = "-".join(("synthetic", "host", "q7k"))
SYNTH_FQDN = SYNTH_HOST + "." + "example.invalid"
SYNTH_GIT_NAME = " ".join(("Synthetic", "Committer", "Q7k"))
SYNTH_GIT_EMAIL = "synthetic.committer.q7k" + "@" + "example.invalid"
LOGIN_SCENARIOS = (SYNTH_LOGIN, "runner")
FORBID_VAR = "SUMSHADE_PRIVACY_FORBID"
HARNESS_HOST_VAR = "SUMSHADE_SELFTEST_HOSTNAME"
HARNESS_FQDN_VAR = "SUMSHADE_SELFTEST_FQDN"

# Test-only child harness (never tracked as a module, never used outside this
# suite): controlled host name and FQDN for the real scanner process.
HARNESS_SOURCE = '''\
"""sumshade privacy self-test harness: controlled host name lookups only."""
import os
import socket


def _value(var):
    value = os.environ.get(var)
    if value is None:
        raise RuntimeError("privacy self-test harness: " + var + " is not set")
    return value


def gethostname():
    return _value("%s")


def getfqdn(name=""):
    if name:
        raise RuntimeError("privacy self-test harness: getfqdn(name) is not supported")
    return _value("%s")


gethostname.sumshade_selftest_harness = True
getfqdn.sumshade_selftest_harness = True
socket.gethostname = gethostname
socket.getfqdn = getfqdn
''' % (HARNESS_HOST_VAR, HARNESS_FQDN_VAR)

_STATE = {}


def setUpModule():
    _STATE["tmp"] = tempfile.TemporaryDirectory()
    home = Path(_STATE["tmp"].name, "-".join(("synthetic", "home", "q7k")))
    home.mkdir()
    _STATE["home"] = str(home)
    harness = Path(_STATE["tmp"].name, "harness")
    harness.mkdir()
    (harness / "sitecustomize.py").write_text(HARNESS_SOURCE)
    _STATE["harness"] = str(harness)


def tearDownModule():
    _STATE.pop("tmp").cleanup()


def synthetic_env(login=SYNTH_LOGIN, extra=None, host=SYNTH_HOST, fqdn=SYNTH_FQDN):
    """A child environment built from scratch; nothing identifying is inherited.

    Python children load the host-name harness, so the scanner sees `host`
    and `fqdn` instead of the ambient values.
    """
    env = {
        "PYTHONPATH": _STATE["harness"],
        HARNESS_HOST_VAR: host, HARNESS_FQDN_VAR: fqdn,
        "PATH": os.environ.get("PATH") or os.defpath,
        "HOME": _STATE["home"],
        "LOGNAME": login, "USER": login, "LNAME": login, "USERNAME": login,
        "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8",
        "TMPDIR": tempfile.gettempdir(),
        "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_TERMINAL_PROMPT": "0",
    }
    env.update(extra or {})
    return env


def run(*args, env=None, login=SYNTH_LOGIN, host=SYNTH_HOST, fqdn=SYNTH_FQDN):
    proc = subprocess.run([sys.executable, "-B", str(SCANNER), *args], capture_output=True,
                          text=True, env=synthetic_env(login, env, host, fqdn), check=False)
    return proc.returncode, proc.stdout + proc.stderr


def load_scanner_module():
    """Import the real scanner in process (for derivation tests with mocks)."""
    name = "sumshade_privacy_scan_under_test"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, SCANNER)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # dataclasses resolve their module by name
    saved = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(name, None)
        raise
    finally:
        sys.dont_write_bytecode = saved
    return module


@contextlib.contextmanager
def controlled_derivation(module, login=SYNTH_LOGIN, host=SYNTH_HOST, fqdn=SYNTH_FQDN,
                          git_name=SYNTH_GIT_NAME, git_email=SYNTH_GIT_EMAIL, forbid=None):
    """Controlled inputs for every identity source of derive_identities.

    Login and home come from the (replaced) process environment; host name,
    FQDN and the Git user.name/user.email lookups are mocked.
    """
    git_values = {"user.name": git_name, "user.email": git_email}

    def fake_git(repo, *args):
        if args[:1] == ("config",) and len(args) == 2:
            return git_values.get(args[1], "")
        return ""

    extra = {FORBID_VAR: forbid} if forbid is not None else {}
    with mock.patch.dict(os.environ, synthetic_env(login, extra), clear=True), \
            mock.patch.object(module.socket, "gethostname", return_value=host), \
            mock.patch.object(module.socket, "getfqdn", return_value=fqdn), \
            mock.patch.object(module, "_git", side_effect=fake_git):
        yield


def run_in_process(module, *args):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = module.main(list(args))
    return code, out.getvalue() + err.getvalue()


def git_env(extra=None):
    e = synthetic_env(extra={"GIT_AUTHOR_NAME": "Fixture", "GIT_AUTHOR_EMAIL": "fixture@example.com",
                             "GIT_COMMITTER_NAME": "Fixture",
                             "GIT_COMMITTER_EMAIL": "fixture@example.com"})
    e.update(extra or {})
    return e


def git(repo, *args, env=None):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True,
                          text=True, env=git_env(env)).stdout


def make_wrapper_checkout(repo, tracked=None):
    """A synthetic repository holding the real wrapper and scanner (untracked).

    The tracked tree is only `tracked` (name -> bytes), or empty.
    """
    repo.mkdir(parents=True, exist_ok=True)
    git(repo, "init", "-q")
    for name, data in (tracked or {}).items():
        (repo / name).write_bytes(data)
    if tracked:
        git(repo, "add", "--", *tracked)
    git(repo, "commit", "-q", "--allow-empty", "-m", "synthetic")
    (repo / "scripts").mkdir()
    for src in (SCANNER, WRAPPER):
        shutil.copyfile(src, repo / "scripts" / src.name)
    return repo


def run_wrapper(checkout, *args, env=None, login=SYNTH_LOGIN, host=SYNTH_HOST, fqdn=SYNTH_FQDN):
    proc = subprocess.run(["bash", str(checkout / "scripts" / WRAPPER.name), "--skip-self-tests", *args],
                          capture_output=True, text=True, env=synthetic_env(login, env, host, fqdn),
                          check=False)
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
        # Explicit synthetic identities stand in for the derived ones, under
        # the synthetic and the hosted-runner login.
        ident = ["--identity", SYNTH_HOST, "--identity", SYNTH_FQDN, "--identity", SYNTH_GIT_NAME,
                 "--identity", SYNTH_GIT_EMAIL, "--identity", _STATE["home"]]
        for login in LOGIN_SCENARIOS:
            with self.subTest(login=login):
                code, out = run("--no-derive", "--identity", login, *ident,
                                "--path", str(FIXTURES / "negative"), login=login)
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
        # Real scanner process; the login comes only from the supplied environment.
        path = str(FIXTURES / "positive" / "identity.txt")
        code, out = run("--path", path, login="fixtureperson")
        self.assertEqual(code, 1, out)
        self.assertIn("local_identity", categories(out))
        self.assertRedacted(out)

    def test_host_name_is_derived_from_harness_in_child_scanner(self):
        # Real scanner process with derivation: the host name and FQDN come
        # only from the test harness, so a fixture value is found only when
        # the harness supplies it.
        path = str(FIXTURES / "positive" / "identity.txt")
        code, out = run("--path", path)
        self.assertEqual(code, 0, out)
        for host, fqdn in (("fixturehost", SYNTH_FQDN),
                           ("fixturehost.example.invalid", "fixturehost.example.invalid"),
                           (SYNTH_HOST, "fixturehost")):  # FQDN lookup only
            with self.subTest(host=host, fqdn=fqdn):
                code, out = run("--path", path, host=host, fqdn=fqdn)
                self.assertEqual(code, 1, out)
                self.assertEqual(categories(out), {"local_identity": 1}, out)
                self.assertRedacted(out)

    def test_generic_identities_are_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp, "doc.md")
            p.write_text("The GitHub runner as root builds with the tester account.\n")
            code, out = run("--no-derive", "--identity", "runner", "--identity", "root",
                            "--identity", "tester", "--path", str(p),
                            env={FORBID_VAR: "runner\nlocalhost"}, login="runner")
            self.assertEqual(code, 0, out)

    def test_inherited_identity_and_forbidden_values_are_not_passed_on(self):
        inherited_forbid = "/srv/" + "-".join(("inherited", "forbid", "q7k"))
        inherited_login = "-".join(("inherited", "login", "q7k"))
        hostile = {FORBID_VAR: inherited_forbid, "LOGNAME": inherited_login,
                   "USER": inherited_login, "HOME": "/srv/" + inherited_login,
                   "GIT_DIR": "/srv/" + inherited_login, "GIT_CONFIG_GLOBAL": "/srv/" + inherited_login}
        with mock.patch.dict(os.environ, hostile):
            env = synthetic_env()
            for key, value in hostile.items():
                self.assertNotEqual(env.get(key), value, key)
            self.assertNotIn(FORBID_VAR, env)
            with tempfile.TemporaryDirectory() as tmp:
                p = Path(tmp, "notes.txt")
                p.write_text(f"seen {inherited_forbid}/src\n")
                code, out = run("--no-derive", "--path", str(p))
                self.assertEqual(code, 0, out)
                # The same value supplied explicitly is still detected.
                code, out = run("--no-derive", "--path", str(p), env={FORBID_VAR: inherited_forbid})
                self.assertEqual(categories(out), {"local_identity": 1}, out)
                self.assertRedacted(out, inherited_forbid)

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


class HarnessTests(Base):
    """The child harness replaces the ambient host lookups, and only those."""

    PROBE = ("import socket, sys; "
             "print(socket.gethostname()); print(socket.getfqdn()); "
             "print(getattr(socket.gethostname, 'sumshade_selftest_harness', False)); "
             "print(getattr(socket.getfqdn, 'sumshade_selftest_harness', False))")

    def probe(self, python, **kwargs):
        return subprocess.run([python, "-B", "-c", self.PROBE], capture_output=True, text=True,
                              env=synthetic_env(**kwargs), check=False)

    def test_scanner_and_wrapper_interpreters_use_controlled_host(self):
        # sys.executable runs the scanner directly; the wrapper runs the
        # python3 found on the child PATH.
        pythons = [sys.executable]
        path_python = shutil.which("python3", path=synthetic_env()["PATH"])
        if path_python:
            pythons.append(path_python)
        collision = "".join(("check", "out"))
        for python in pythons:
            for host, fqdn in ((SYNTH_HOST, SYNTH_FQDN), (collision, collision + ".example.invalid")):
                with self.subTest(python=Path(python).name, host=host):
                    proc = self.probe(python, host=host, fqdn=fqdn)
                    self.assertEqual(proc.returncode, 0, proc.stderr)
                    self.assertEqual(proc.stdout.splitlines(), [host, fqdn, "True", "True"])

    def test_harness_fails_closed_without_values(self):
        env = synthetic_env()
        del env[HARNESS_HOST_VAR]
        del env[HARNESS_FQDN_VAR]
        proc = subprocess.run([sys.executable, "-B", str(SCANNER), "--path", str(FIXTURES / "negative")],
                              capture_output=True, text=True, env=env, check=False)
        self.assertNotEqual(proc.returncode, 0, proc.stdout)
        self.assertIn(HARNESS_HOST_VAR, proc.stderr)
        # --no-derive never consults the host name, harness values or not.
        proc = subprocess.run([sys.executable, "-B", str(SCANNER), "--no-derive", "--path",
                               str(FIXTURES / "negative")],
                              capture_output=True, text=True, env=env, check=False)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_harness_is_not_inherited_from_the_test_process(self):
        # The harness is only in child environments built by this module.
        self.assertNotIn(_STATE["harness"], os.environ.get("PYTHONPATH", ""))
        self.assertFalse(getattr(__import__("socket").gethostname, "sumshade_selftest_harness", False))


class DerivationTests(Base):
    """Identity derivation in process, with every source controlled."""

    @classmethod
    def setUpClass(cls):
        cls.mod = load_scanner_module()

    def test_derived_values_come_only_from_controlled_sources(self):
        with controlled_derivation(self.mod):
            values = self.mod.derive_identities(ROOT, [], True)
        self.assertEqual(values, [SYNTH_LOGIN, SYNTH_HOST, SYNTH_FQDN, _STATE["home"],
                                  SYNTH_GIT_NAME, SYNTH_GIT_EMAIL])
        with controlled_derivation(self.mod, host=SYNTH_FQDN, fqdn=SYNTH_FQDN):
            values = self.mod.derive_identities(None, [], True)
        self.assertEqual(values, [SYNTH_LOGIN, SYNTH_FQDN, SYNTH_HOST, _STATE["home"]])

    def test_no_derive_and_forbidden_values(self):
        forbid = "/srv/" + "-".join(("synthetic", "forbid", "q7k"))
        with controlled_derivation(self.mod):
            self.assertEqual(self.mod.derive_identities(ROOT, [], False), [])
        with controlled_derivation(self.mod, forbid=f"{forbid}\n\n  {forbid}-b  \n"):
            self.assertEqual(self.mod.derive_identities(ROOT, ["fixtureperson"], False),
                             ["fixtureperson", forbid, forbid + "-b"])

    def test_runner_scenario_is_generic(self):
        with controlled_derivation(self.mod, login="runner", host="localhost",
                                   fqdn="localhost.localdomain", git_name="", git_email=""):
            self.assertEqual(self.mod.derive_identities(ROOT, [], True), [_STATE["home"]])

    def test_derived_identity_matches_and_is_redacted(self):
        path = str(FIXTURES / "positive" / "identity.txt")
        for kwargs in ({"login": "fixtureperson"}, {"host": "fixturehost"},
                       {"fqdn": "fixturehost.example.invalid", "host": "fixturehost.example.invalid"},
                       {"git_name": "fixtureperson"}):
            with self.subTest(**kwargs), controlled_derivation(self.mod, **kwargs):
                code, out = run_in_process(self.mod, "--path", path)
            self.assertEqual(code, 1, out)
            self.assertEqual(categories(out), {"local_identity": 1}, out)
            self.assertRedacted(out)

    def test_portable_examples_and_tree_pass_with_derivation(self):
        # Portable examples and this tracked tree must pass with derivation
        # enabled for the synthetic and the hosted-runner login.
        for login in LOGIN_SCENARIOS:
            with self.subTest(login=login), controlled_derivation(self.mod, login=login):
                code, out = run_in_process(self.mod, "--path", str(FIXTURES / "negative"))
                self.assertEqual(code, 0, out)
                code, out = run_in_process(self.mod, "--tracked", str(ROOT))
                self.assertEqual(code, 0, out)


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
        # The real wrapper derives identities (including the ambient host
        # name), so it runs from a synthetic checkout with an empty tracked
        # tree and scans a minimal archive.
        with tempfile.TemporaryDirectory() as tmp:
            checkout = make_wrapper_checkout(Path(tmp, "checkout"))
            d = Path(tmp, "fixtureperson-dir")
            d.mkdir()
            a = d / "fixturehost-sumshade.tar.gz"
            make_archive(a, {"a": b"x\n"})
            leaky = d / "fixturehost-leaky.tar.gz"
            make_archive(leaky, {"a": b"x\n", "b": b"Built in /home/fixture-leaker/src\n"})
            missing = d / "fixturehost-missing.tar.gz"
            for login in LOGIN_SCENARIOS:
                for args, code in ((["--archive", str(a)], 0),
                                   (["--archive", str(leaky)], 1),
                                   (["--archive", str(missing)], 1),
                                   (["--history", "fixtureperson-no-such-rev"], 1)):
                    with self.subTest(login=login, args=args[0], code=code, name=Path(args[1]).name):
                        out_code, out = run_wrapper(checkout, *args, login=login)
                        self.assertEqual(out_code, code, out)
                        self.assertRedacted(out, str(d), tmp)

    def test_unreadable_archive_is_an_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = Path(tmp, "a.tar.gz")
            a.write_bytes(b"not an archive")
            code, out = run("--no-derive", "--archive", str(a))
        self.assertEqual(code, 2, out)


class GitTests(Base):
    def git(self, repo, *args, env=None):
        git(repo, *args, env=env)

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
        # The repository itself must be clean under the rules and explicit
        # synthetic identities (the wrapper's tracked-tree phase is the real
        # gate with this machine's derived values).
        code, out = run("--no-derive", "--identity", "fixtureperson", "--identity", "fixturehost",
                        "--tracked", str(ROOT))
        self.assertEqual(code, 0, out)


def physical_base():
    """A temporary base directory whose physical path the rules do not flag."""
    mod = load_scanner_module()
    for base in (tempfile.gettempdir(), "/tmp", "/var/tmp"):
        real = os.path.realpath(base)
        if os.path.isdir(real) and os.access(real, os.W_OK) and not mod.Scanner([]).scan_line(real + "/"):
            return real
    return None


class CheckoutRootTests(Base):
    """The exact physical checkout root, forbidden, is found in a tracked file."""

    def setUp(self):
        base = physical_base()
        if base is None:
            self.skipTest("no temporary directory outside a personal home path")
        self._tmp = tempfile.TemporaryDirectory(dir=base)
        self.addCleanup(self._tmp.cleanup)
        tmp = Path(self._tmp.name)
        # Reach the checkout through a symlink so the logical path differs
        # from the physical root that is forbidden.
        real_parent = tmp / "-".join(("phys", "q7k"))
        real_parent.mkdir()
        alias = tmp / "-".join(("alias", "q7k"))
        alias.symlink_to(real_parent, target_is_directory=True)
        self.logical = alias / "-".join(("checkout", "q7k"))
        self.logical.mkdir()
        self.root = os.path.realpath(self.logical)
        self.assertNotEqual(str(self.logical), self.root)
        self.tracked = {"p.txt": (self.root + "/out\n").encode()}

    def check_pair(self, control, forbidden):
        code, out = control
        self.assertEqual(code, 0, out)
        self.assertEqual(categories(out), {}, out)
        self.assertIn("PASS", out)
        code, out = forbidden
        self.assertEqual(code, 1, out)
        self.assertEqual(categories(out), {"local_identity": 1}, out)
        self.assertIn("p.txt:1: local_identity", out)
        for value in (self.root, self._tmp.name, os.path.realpath(self._tmp.name)):
            self.assertNotIn(value, out)
        self.assertRedacted(out)

    def test_scanner_detects_forbidden_physical_checkout_root(self):
        repo = make_wrapper_checkout(self.logical, self.tracked)
        toplevel = git(repo, "rev-parse", "--show-toplevel").strip()
        self.assertEqual(toplevel, self.root)
        for login in LOGIN_SCENARIOS:
            with self.subTest(login=login):
                self.check_pair(run("--no-derive", "--tracked", str(repo), login=login),
                                run("--no-derive", "--tracked", str(repo), login=login,
                                    env={FORBID_VAR: toplevel}))

    def test_collision_prone_host_name_is_controlled(self):
        # A host name equal to a component of the checkout path would make
        # the control fail; it is found only when the harness supplies it,
        # never from the ambient host.
        checkout = make_wrapper_checkout(self.logical, self.tracked)
        collision = "".join(("check", "out"))
        for login in LOGIN_SCENARIOS:
            with self.subTest(login=login):
                code, out = run_wrapper(checkout, login=login)
                self.assertEqual(code, 0, out)
                for kwargs in ({"host": collision, "fqdn": collision + ".example.invalid"},
                               {"host": SYNTH_HOST, "fqdn": collision}):
                    with self.subTest(**kwargs):
                        code, out = run_wrapper(checkout, login=login, **kwargs)
                        self.assertEqual(code, 1, out)
                        self.assertEqual(categories(out), {"local_identity": 1}, out)
                        self.assertIn("p.txt:1: local_identity", out)
                        self.assertNotIn(self.root, out)
                        self.assertRedacted(out)
                        code, out = run("--tracked", str(checkout), login=login, **kwargs)
                        self.assertEqual(categories(out), {"local_identity": 1}, out)

    def test_wrapper_detects_forbidden_physical_checkout_root(self):
        checkout = make_wrapper_checkout(self.logical, self.tracked)
        for login in LOGIN_SCENARIOS:
            with self.subTest(login=login):
                control = run_wrapper(checkout, login=login)
                forbidden = run_wrapper(checkout, login=login, env={FORBID_VAR: self.root})
                self.check_pair(control, forbidden)
                self.assertIn("check-privacy.sh: FAIL", forbidden[1])


if __name__ == "__main__":
    unittest.main()
