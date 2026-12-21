#!/usr/bin/env python3
"""Redacting privacy scanner for Sumshade sources, history and release archives.

Usage (see docs/testing.md, "Privacy regression check"):

    privacy_scan.py --tracked [REPO]          tracked files (paths and contents)
    privacy_scan.py --history REV [--repo R]  every path (files and directories)
                                              and blob in every commit tree
                                              reachable from REV, plus commit/tag
                                              messages and identity headers
    privacy_scan.py --archive FILE.tar.gz     member names, tar/gzip metadata and
                                              every member's contents, including
                                              the executable (ASCII and UTF-16)
    privacy_scan.py --path FILE_OR_DIR        arbitrary files (fixtures)

Output never contains matched text. Each finding is reported as
``LOCATION:LINE: CATEGORY`` where LOCATION is the scanned path (with control
and non-ASCII characters escaped) only when that path is itself free of
findings; otherwise it is ``<redacted path #N>``. History objects are shown by
abbreviated object ID and archives never by their file name.
A category summary with counts follows. Exit status: 0 clean, 1 findings,
2 usage or input error.

Besides generic patterns, the scanner derives identity values in process from
the current environment (login name, host name, home directory and the Git
user.name/user.email of the scanned repository) and from values supplied with
``--identity`` or the newline-separated SUMSHADE_PRIVACY_FORBID environment
variable. Those values are compared in memory only; they are never printed and
never stored in rules or fixtures. Generic values (for example ``runner`` or
``root``) and values shorter than four characters are ignored to avoid false
positives on CI machines.
"""

from __future__ import annotations

import argparse
import collections
import getpass
import gzip
import io
import os
import re
import socket
import subprocess
import sys
import tarfile
from dataclasses import dataclass, field
from pathlib import Path

# ---------------------------------------------------------------------------
# Rules. Every rule is generic; no project-specific private value appears here.

# Placeholder or service account names that are portable in examples:
# /home/you (documentation), /home/tester (container user in CI and the Docker
# check), /home/runner (GitHub-hosted runner), and conventional placeholders.
PLACEHOLDER_ACCOUNTS = frozenset(
    {
        "you", "user", "username", "your-user", "yourname", "me", "tester",
        "runner", "example", "sumshade", "builder", "ubuntu", "nobody", "alice",
        "bob", "jane", "john", "jdoe", "someone", "name", "linuxbrew",
    }
)
# Derived identity values that are too generic to be identifying.
GENERIC_IDENTITIES = PLACEHOLDER_ACCOUNTS | frozenset(
    {
        "root", "admin", "localhost", "home", "build", "test", "tests", "github",
        "sumshade", "docker", "container", "debian", "fedora", "linux", "waywr",
        "local", "desktop", "laptop", "server", "noreply",
    }
)
# Domains reserved for documentation (RFC 2606/6761) or public placeholders.
ALLOWED_EMAIL_DOMAIN = re.compile(
    r"(?:^|\.)(?:example\.(?:com|org|net)|example|test|invalid|"
    r"users\.noreply\.github\.com)$",
    re.I,
)
# Non-personal automation identity used for tool-authored commits.
ALLOWED_COMMIT_IDENTITIES = frozenset({"waywr@localhost"})
# Synthetic-only leak material for the scanner's own regression tests. These
# files contain invented values and are excluded from --tracked/--history only;
# the self-tests prove the fixtures are detected. An entry ending in "/" is a
# directory prefix; any other entry is an exact path (see is_excluded).
DEFAULT_EXCLUDES = ("tests/privacy/fixtures/positive/", "tests/privacy/test_privacy_scan.py")
PRIVATE_TLDS = ("local", "lan", "internal", "intranet", "corp", "home.arpa", "localdomain", "home", "private")

SEG = r"[A-Za-z0-9_][A-Za-z0-9_.-]*"
RE_HOME = re.compile(
    r"(?<![\w$}.\-])(?:/var)?/(?:home|Users)/(" + SEG + r")"
    r"|(?<![\w])[A-Za-z]:\\\\?(?:Users|Documents and Settings)\\\\?(" + SEG + r")",
)
RE_SSH_REMOTE = re.compile(r"\b[\w.-]+@[\w.-]+\.[A-Za-z]{2,}:[\w.~-]+/[\w.-]+")
RE_EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]+@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,})\b")
RE_URL_HOST = re.compile(r"\b[a-z][a-z0-9+.-]*://(?:[^/\s@]+@)?(\[[0-9a-fA-F:]+\]|[A-Za-z0-9.-]+)", re.I)
RE_IPV4 = re.compile(r"(?<![\d.])(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})(?![\d.])")
RE_CREDENTIAL = re.compile(
    r"\bgh[pousr]_[A-Za-z0-9]{30,}\b"
    r"|\bgithub_pat_[A-Za-z0-9_]{30,}\b"
    r"|\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"
    r"|\bxox[abposr]-[A-Za-z0-9-]{10,}\b"
    r"|\bAIza[0-9A-Za-z_-]{35}\b"
    r"|\bglpat-[A-Za-z0-9_-]{20,}\b"
    r"|-----BEGIN (?:[A-Z]+ )*PRIVATE KEY-----"
    r"|(?i:\b(?:password|passwd|secret|api[_-]?key|access[_-]?token|auth[_-]?token)\b\s*[:=]\s*[\"'][^\"'\s$]{8,}[\"'])"
)
# Contexts that legitimately contain a public account name: the canonical
# public repository URL (About link, docs) and GitHub noreply addresses.
RE_PUBLIC_CONTEXT = re.compile(
    r"github\.com/[A-Za-z0-9-]+/sumshade\b|\b\d+\+[A-Za-z0-9-]+@users\.noreply\.github\.com\b",
    re.I,
)

CATEGORY_HELP = {
    "credential": "possible credential (URGENT: revoke/rotate; a rewrite is not revocation)",
    "personal_home_path": "absolute home directory of a non-placeholder account",
    "local_identity": "value derived from this machine/user/Git identity or a forbidden value",
    "scm_ssh_remote": "SSH remote URL (developer-local Git configuration)",
    "contact_email": "e-mail address outside documentation/noreply domains",
    "private_network": "private/internal host, URL or address",
    "archive_metadata": "archive records owner names, absolute members or an original file name",
    "commit_identity": "commit author/committer e-mail outside noreply/automation identities",
}


@dataclass
class Report:
    findings: list = field(default_factory=list)
    labels: dict = field(default_factory=dict)
    scanned: int = 0

    def add(self, location: str, line, category: str) -> None:
        self.findings.append((location, line, category))

    def redact(self, location: str) -> str:
        n = self.labels.setdefault(location, len(self.labels) + 1)
        return f"<redacted path #{n}>"


@dataclass
class Scanner:
    identities: list

    def _identity_regexes(self):
        regs = []
        for value in self.identities:
            # Word boundaries only where the value itself starts/ends with a
            # word character, so paths still match inside longer strings.
            left = r"(?<![A-Za-z0-9])" if value[0].isalnum() else ""
            right = r"(?![A-Za-z0-9])" if value[-1].isalnum() else ""
            regs.append(re.compile(left + re.escape(value) + right, re.I))
        return regs

    def __post_init__(self):
        self._ident = self._identity_regexes()

    def scan_text(self, text: str):
        """Yield (line_number, category) for a decoded text."""
        for lineno, line in enumerate(text.splitlines(), 1):
            for category in self.scan_line(line):
                yield lineno, category

    def scan_line(self, line: str):
        cats = []
        if RE_CREDENTIAL.search(line):
            cats.append("credential")
        for m in RE_HOME.finditer(line):
            seg = (m.group(1) or m.group(2) or "").lower()
            if seg not in PLACEHOLDER_ACCOUNTS:
                cats.append("personal_home_path")
        if RE_SSH_REMOTE.search(line):
            cats.append("scm_ssh_remote")
        stripped = RE_SSH_REMOTE.sub(" ", line)
        for m in RE_EMAIL.finditer(stripped):
            if not ALLOWED_EMAIL_DOMAIN.search(m.group(1)):
                cats.append("contact_email")
        for m in RE_URL_HOST.finditer(line):
            if _private_host(m.group(1)):
                cats.append("private_network")
        for m in RE_IPV4.finditer(line):
            if _private_ipv4([int(x) for x in m.groups()]):
                cats.append("private_network")
        public = RE_PUBLIC_CONTEXT.sub(" ", line)
        for reg in self._ident:
            if reg.search(public):
                cats.append("local_identity")
        return cats


def _private_ipv4(octets) -> bool:
    if any(o > 255 for o in octets):
        return False
    a, b = octets[0], octets[1]
    return a == 10 or (a == 172 and 16 <= b <= 31) or (a == 192 and b == 168) or (a == 169 and b == 254)


def _private_host(host: str) -> bool:
    host = host.strip("[]").rstrip(".").lower()
    if not host or host == "localhost":
        return False
    m = RE_IPV4.fullmatch(host)
    if m:
        return _private_ipv4([int(x) for x in m.groups()])
    if ":" in host:  # IPv6 literal: unique-local or link-local.
        return host.startswith(("fc", "fd", "fe80"))
    if "." not in host:
        return True  # single-label intranet host
    return any(host == t or host.endswith("." + t) for t in PRIVATE_TLDS)


# ---------------------------------------------------------------------------
# Identity derivation (in process only).


def _git(repo, *args) -> str:
    try:
        out = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=False)
    except OSError:
        return ""
    return out.stdout.strip() if out.returncode == 0 else ""


def derive_identities(repo, extra, derive: bool):
    values = []
    if derive:
        try:
            values.append(getpass.getuser())
        except Exception:  # noqa: BLE001 - no login name is fine
            pass
        host = socket.gethostname()
        values += [host, host.split(".")[0]]
        try:
            values.append(socket.getfqdn())
        except OSError:
            pass
        home = os.path.expanduser("~")
        if home not in ("/", "/root") and home.count("/") >= 2:
            values.append(home)
        if repo is not None:
            values += [_git(repo, "config", "user.name"), _git(repo, "config", "user.email")]
    values += list(extra)
    values += [v for v in os.environ.get("SUMSHADE_PRIVACY_FORBID", "").split("\n")]
    out = []
    for v in values:
        v = (v or "").strip()
        if len(v) < 4 or v.lower() in GENERIC_IDENTITIES or v.lower().endswith(".localdomain") and v.split(".")[0].lower() in GENERIC_IDENTITIES:
            continue
        if v.lower() in ALLOWED_COMMIT_IDENTITIES:
            continue
        if v not in out:
            out.append(v)
    return out


# ---------------------------------------------------------------------------
# Content decoding.

RE_ASCII_RUN = re.compile(rb"[\x20-\x7e\t]{4,}")
RE_UTF16_RUN = re.compile(rb"(?:[\x20-\x7e]\x00){4,}")


def decode_blob(data: bytes):
    """Return (text, is_binary). Binary data is reduced to printable runs."""
    if b"\x00" not in data[:8192]:
        return data.decode("utf-8", "replace"), False
    runs = [m.group().decode("ascii") for m in RE_ASCII_RUN.finditer(data)]
    runs += [m.group().decode("utf-16-le") for m in RE_UTF16_RUN.finditer(data)]
    return "\n".join(runs), True


RE_UNSAFE_DISPLAY = re.compile(r"[^\x21-\x7e ]")


def display(text: str) -> str:
    """Escape control, non-ASCII and undecodable characters for one-line output."""
    return RE_UNSAFE_DISPLAY.sub(lambda m: "\\x{%x}" % ord(m.group()), text)


def scan_blob(scanner: Scanner, report: Report, location: str, data: bytes, path_text: str | None = None):
    report.scanned += 1
    path_cats = list(scanner.scan_line(path_text if path_text is not None else location))
    if path_cats:
        label = report.redact(location)
        for cat in path_cats:
            report.add(label, "name", cat)
    else:
        label = display(location)
    text, binary = decode_blob(data)
    for lineno, cat in scanner.scan_text(text):
        report.add(label, "binary" if binary else lineno, cat)


def scan_name(scanner: Scanner, report: Report, path: str) -> None:
    """Scan a path (file or directory name) without contents."""
    report.scanned += 1
    cats = scanner.scan_line(path)
    if cats:
        label = report.redact(path)
        for cat in cats:
            report.add(label, "name", cat)


# ---------------------------------------------------------------------------
# Sources.


def is_excluded(rel: str, excludes) -> bool:
    """An exclude ending in "/" is a directory prefix; anything else is an exact path."""
    for e in excludes:
        if e.endswith("/"):
            if rel.startswith(e):
                return True
        elif rel == e:
            return True
    return False


def _fs_path(raw: bytes) -> str:
    return raw.decode("utf-8", "surrogateescape")


def scan_tracked(scanner, report, repo: Path, excludes):
    out = subprocess.run(["git", "-C", str(repo), "ls-files", "-z"], capture_output=True, check=True).stdout
    for raw in out.split(b"\0"):
        if not raw:
            continue
        rel = _fs_path(raw)
        if is_excluded(rel, excludes):
            continue
        p = repo / rel
        if p.is_symlink():
            data = os.fsencode(os.readlink(p))
        elif p.is_file():
            data = p.read_bytes()
        else:
            scan_name(scanner, report, rel)  # e.g. a gitlink
            continue
        scan_blob(scanner, report, rel, data)


class CatFile:
    """A `git cat-file --batch` reader returning (type, data)."""

    def __init__(self, repo: Path):
        self.proc = subprocess.Popen(
            ["git", "-C", str(repo), "cat-file", "--batch"], stdin=subprocess.PIPE, stdout=subprocess.PIPE
        )

    def read(self, oid: str):
        self.proc.stdin.write(oid.encode() + b"\n")
        self.proc.stdin.flush()
        header = self.proc.stdout.readline().split()
        if len(header) != 3:
            raise ValueError("missing object")
        size = int(header[2])
        data = self.proc.stdout.read(size)
        self.proc.stdout.read(1)
        return header[1].decode(), data

    def close(self):
        self.proc.stdin.close()
        self.proc.wait()


def _tree_entries(cat: CatFile, tree_oid: str, cache: dict):
    """All entries below a tree as (relative path bytes, mode, oid), trees included.

    Parsed from raw tree objects, so names with any byte except NUL and "/"
    are preserved exactly. Memoized per tree object.
    """
    if tree_oid in cache:
        return cache[tree_oid]
    kind, data = cat.read(tree_oid)
    if kind != "tree":
        raise ValueError("not a tree")
    hash_len = len(tree_oid) // 2
    result = []
    i = 0
    while i < len(data):
        sp = data.index(b" ", i)
        nul = data.index(b"\0", sp)
        mode = data[i:sp].decode()
        name = data[sp + 1:nul]
        oid = data[nul + 1:nul + 1 + hash_len].hex()
        i = nul + 1 + hash_len
        result.append((name, mode, oid))
        if mode in ("40000", "040000"):
            result += [(name + b"/" + sub, m, o) for sub, m, o in _tree_entries(cat, oid, cache)]
    cache[tree_oid] = result
    return result


RE_IDENT_HEADER = re.compile(rb"^(author|committer|tagger) (.*)<([^>]*)>")
RE_NOREPLY = re.compile(r"(?:\d+\+)?([A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)@users\.noreply\.github\.com")


def identity_header_categories(scanner: Scanner, name: str, email: str):
    """Policy for one author/committer/tagger header.

    The e-mail must be a well-formed GitHub noreply address, the automation
    identity, or use a documentation domain (else ``commit_identity``). Name
    and e-mail are additionally scanned for targeted identifiers and the other
    rules. Only the public login of a noreply address in the same header is
    exempt, as public attribution; other text in the name is still scanned.
    """
    cats = []
    noreply = RE_NOREPLY.fullmatch(email.strip())
    email_text = email
    if noreply or email.strip().lower() in ALLOWED_COMMIT_IDENTITIES:
        email_text = ""
    elif "@" not in email or not ALLOWED_EMAIL_DOMAIN.search(email.rpartition("@")[2].strip()):
        cats.append("commit_identity")
    name_text = name
    if noreply:
        login = re.escape(noreply.group(1))
        name_text = re.sub(r"(?<![A-Za-z0-9])" + login + r"(?![A-Za-z0-9])", " ", name, flags=re.I)
    for text in (name_text, email_text):
        # The e-mail policy above replaces the generic contact rule.
        cats += [c for c in scanner.scan_line(text) if c != "contact_email"]
    return cats


def _scan_object_header(scanner, report, location: str, head: bytes):
    """Scan commit/tag headers: identities everywhere, embedded mergetag text."""
    in_sig = False
    for hline in head.split(b"\n"):
        cont = hline.startswith(b" ")
        if not cont:
            in_sig = hline.startswith((b"gpgsig", b"gpgsig-sha256"))
        if in_sig:
            continue
        body = hline[1:] if cont else hline
        if not cont and hline.startswith(b"mergetag "):
            body = hline[len(b"mergetag "):]
        m = RE_IDENT_HEADER.match(body)
        if m:
            name = m.group(2).decode("utf-8", "replace").strip()
            email = m.group(3).decode("utf-8", "replace")
            for cat in identity_header_categories(scanner, name, email):
                report.add(location, "header", cat)
        elif cont or hline.startswith(b"mergetag "):
            for cat in scanner.scan_line(body.decode("utf-8", "replace")):
                report.add(location, "header", cat)


def _scan_commit_or_tag(scanner, report, kind: str, oid: str, data: bytes):
    location = f"{kind} {oid[:12]}"
    report.scanned += 1
    head, _, message = data.partition(b"\n\n")
    _scan_object_header(scanner, report, location, head)
    text = message.decode("utf-8", "replace")
    for lineno, cat in scanner.scan_text(text):
        report.add(location, lineno, cat)


def scan_history(scanner, report, repo: Path, rev: str, excludes):
    """Scan everything reachable from REV.

    Every reachable commit's full tree is walked. Each distinct non-excluded
    path (files, symlinks, gitlinks and directories) is scanned by name, and
    each distinct blob reachable from at least one non-excluded path is
    scanned once by content. The result does not depend on Git's object
    order. Commit and tag messages and identity headers are scanned too.
    """
    git = ["git", "-C", str(repo)]
    start = subprocess.run(
        git + ["rev-parse", "--verify", "--quiet", "--end-of-options", rev + "^{object}"],
        capture_output=True, check=True,
    ).stdout.decode().strip()
    commits = subprocess.run(
        git + ["rev-list", "--end-of-options", start], capture_output=True, check=True
    ).stdout.decode().split()
    cat = CatFile(repo)
    try:
        # Annotated tag chain named by REV.
        oid = start
        while True:
            kind, data = cat.read(oid)
            if kind != "tag":
                break
            _scan_commit_or_tag(scanner, report, "tag", oid, data)
            m = re.match(rb"object ([0-9a-f]+)", data)
            if not m:
                break
            oid = m.group(1).decode()

        paths = set()
        blobs = set()
        cache = {}
        seen_trees = set()
        for commit in commits:
            kind, data = cat.read(commit)
            _scan_commit_or_tag(scanner, report, "commit", commit, data)
            m = re.match(rb"tree ([0-9a-f]+)", data)
            if not m or m.group(1) in seen_trees:
                continue
            seen_trees.add(m.group(1))
            for raw, mode, entry_oid in _tree_entries(cat, m.group(1).decode(), cache):
                rel = _fs_path(raw)
                if is_excluded(rel, excludes):
                    continue
                paths.add(rel)
                if mode in ("100644", "100755", "100664", "120000"):
                    blobs.add(entry_oid)

        for rel in sorted(paths):
            scan_name(scanner, report, rel)
        for oid in sorted(blobs):
            _, data = cat.read(oid)
            scan_blob(scanner, report, f"blob {oid[:12]}", data, path_text="")
    finally:
        cat.close()


def scan_archive(scanner, report, archive: Path):
    raw = archive.read_bytes()
    report.scanned += 1
    for cat in scanner.scan_line(archive.name):
        report.add("<redacted archive name>", "name", cat)
    if raw[:2] == b"\x1f\x8b" and len(raw) > 3 and raw[3] & 0x08:
        report.add("<archive>", "gzip", "archive_metadata")  # FNAME recorded
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:*") as tar:
        for member in tar.getmembers():
            name = member.name
            label = display(name) if not scanner.scan_line(name) else report.redact(name)
            if name.startswith("/") or ".." in Path(name).parts:
                report.add(report.redact(name), "name", "archive_metadata")
            for owner in (member.uname, member.gname):
                if owner and owner not in ("root",):
                    report.add(label, "owner", "archive_metadata")
            if member.issym() or member.islnk():
                scan_blob(scanner, report, name, member.linkname.encode())
            elif member.isfile():
                f = tar.extractfile(member)
                scan_blob(scanner, report, name, f.read() if f else b"")
            else:
                scan_blob(scanner, report, name, b"")


def scan_paths(scanner, report, paths):
    for base in paths:
        base = Path(base)
        files = [base] if base.is_file() else sorted(p for p in base.rglob("*") if p.is_file())
        for p in files:
            rel = p.name if p == base else str(p.relative_to(base))  # displayed escaped
            scan_blob(scanner, report, rel, p.read_bytes())


# ---------------------------------------------------------------------------


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Redacting privacy scanner (never prints matched text).")
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--tracked", nargs="?", const=".", metavar="REPO")
    mode.add_argument("--history", metavar="REV")
    mode.add_argument("--archive", metavar="FILE")
    mode.add_argument("--path", nargs="+", metavar="PATH")
    ap.add_argument("--repo", default=".", help="repository for --history, and Git identity source for other modes (default: .)")
    ap.add_argument("--identity", action="append", default=[], help="extra forbidden value (compared in memory)")
    ap.add_argument("--identity-env", action="append", default=[], metavar="VAR",
                    help="read an extra forbidden value from environment variable VAR")
    ap.add_argument("--no-derive", action="store_true", help="do not derive identities from this machine")
    ap.add_argument("--exclude", action="append", default=None,
                    help="path to skip in --tracked/--history: DIR/ skips everything below DIR, "
                         "anything else one exact path (default: synthetic self-test material)")
    ap.add_argument("--quiet", action="store_true", help="print only the summary")
    args = ap.parse_args(argv)

    excludes = args.exclude if args.exclude is not None else list(DEFAULT_EXCLUDES)
    extra = list(args.identity) + [os.environ.get(v, "") for v in args.identity_env]
    repo = None
    if args.tracked is not None:
        repo = Path(args.tracked)
    elif args.history is not None:
        repo = Path(args.repo)
    # Git identity for archives and plain paths comes from --repo (default: .).
    identity_repo = repo if repo is not None else Path(args.repo)
    scanner = Scanner(derive_identities(identity_repo, extra, not args.no_derive))
    report = Report()
    try:
        if args.tracked is not None:
            scan_tracked(scanner, report, repo, excludes)
            what = "tracked files"
        elif args.history is not None:
            scan_history(scanner, report, repo, args.history, excludes)
            what = "history objects"
        elif args.archive is not None:
            scan_archive(scanner, report, Path(args.archive))
            what = "archive members"
        else:
            scan_paths(scanner, report, args.path)
            what = "files"
    except (OSError, subprocess.CalledProcessError, tarfile.TarError, gzip.BadGzipFile, ValueError) as exc:
        print(f"privacy_scan: cannot scan input ({type(exc).__name__})", file=sys.stderr)
        return 2

    if not args.quiet:
        for location, line, category in report.findings:
            print(f"{display(str(location))}:{line}: {category}")
    counts = collections.Counter(c for _, _, c in report.findings)
    print(f"privacy_scan: scanned {report.scanned} {what}; "
          f"{len(scanner.identities)} derived/forbidden identity value(s) compared in memory")
    if not counts:
        print("privacy_scan: PASS: no findings")
        return 0
    for cat in sorted(counts):
        print(f"privacy_scan: {cat}: {counts[cat]} ({CATEGORY_HELP[cat]})")
    if counts.get("credential"):
        print("privacy_scan: URGENT: possible credential found; revoke or rotate it now. "
              "Removing it from files or history does not revoke it.")
    print(f"privacy_scan: FAIL: {sum(counts.values())} finding(s)")
    return 1


if __name__ == "__main__":
    sys.exit(main())
