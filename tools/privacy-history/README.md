# Local history rewrite tool (privacy)

`rewrite_history.py` builds a candidate replacement for public `main` in a
fresh, private local workspace. It never writes to the source repository,
never pushes and never updates project, governing or remote refs.

It uses only the Python 3 standard library and the `git` command line.

## Contract

The redacted audit (`docs/privacy-exposure.md`, section 6) sets out one
historical content edit, and the tool makes only that edit:

- In `app/tray/tray.cpp`, remove the contiguous `//` comment block directly
  above the line `constexpr auto repositoryUrl = "https://…";`, when that
  block holds an SSH Git address (scp-style "user, at sign, host, colon,
  path", or a URL with the `ssh` scheme). In public
  history this is the comment that describes a local SSH remote setting. The
  audit found it in four blob versions.

Everything else is kept byte for byte:

- the canonical HTTPS `repositoryUrl` line and every other line of
  `tray.cpp`, including CRLF line endings
- all other paths and blobs, tree entry modes and entry order (including
  executable files, symlinks and gitlinks)
- commit messages, author and committer names, emails, dates and time
  zones, the `encoding` header, and parent order (including merges and
  octopus merges)
- commits whose tree and parents do not change keep their original IDs,
  including any signature they carry

The tool does not hard-code any private value. It finds the comment by its
shape, and it checks for *any* SSH Git address or `remote.<name>.url`
setting name.

The shipped tool files are part of the sanitized tree, so they must pass the
tool's own reachable-object guard. None of them contains a literal address:
the tests assemble fabricated addresses at runtime, and the guard's regular
expression writes the scheme separator as a repetition. A test confirms
this for every shipped file, and an end-to-end test puts the real files in a
sanitized tree. No path is exempt from the guard.

### Refusals (exit status 3)

The tool stops, and does not produce a candidate, when:

- `--baseline`, `--sanitized-commit` or `--sanitized-tree` is not a full
  lowercase object ID, cannot be fetched, or is not a commit. It also stops
  when the sanitized commit's tree does not equal `--sanitized-tree`.
- the workspace already exists (even if it is empty), its parent is missing,
  or it would sit inside or around the source repository, its Git
  directory, any `--protect` path, or any other Git checkout or Git
  directory
- a commit that must be rewritten carries a signature (`gpgsig`,
  `gpgsig-sha256`), a `mergetag` or any other header the tool cannot
  preserve
- an SSH address or remote-URL setting name appears in baseline history
  anywhere other than the known `tray.cpp` comment block, or in a `tray.cpp`
  shape it does not recognise (for example a block comment, a second
  occurrence, a missing or duplicated HTTPS anchor, or a symlink or binary
  file)
- an unknown tree entry mode appears, or the fetched history is shallow
- the rewritten baseline tree differs from the sanitized tree and
  `--no-final-commit` was given
- any verification step fails (see below), `git fsck --strict` fails, or
  the source repository's refs or `HEAD` changed during the run. A source
  ref or `HEAD` query that fails (including an unborn `HEAD`) is also a
  refusal.

The candidate refs, `mapping.tsv`, `summary.json` and the `OK` status are
written only after every check has passed: candidate verification,
`git fsck --strict`, and the before/after source snapshot comparison. The
two candidate refs are created together in one `update-ref` transaction.
After a refusal the workspace holds no `refs/candidate/*` ref and no
mapping or summary. It keeps only the private recovery refs
(`refs/original/*`), unreferenced objects, and `evidence/status` with
`FAILED: <reason>`.

Diagnostics and the status file are redacted. They give a failure category,
validated object IDs, and for Git failures only the subcommand and exit
status. They never include file paths, ref names, commit header names (only
the categories `signature`, `signed-merge-tag` or `unrecognized`), Git
stderr or blob content. Unexpected errors are reported as
`internal error (<exception type>)`. Delete a failed workspace yourself, and
use a new path for the next run.

## Invocation

```sh
python3 tools/privacy-history/rewrite_history.py rewrite \
    --source <path to source repository, read only> \
    --baseline <full ID of the frozen baseline commit> \
    --sanitized-commit <full ID of a commit whose tree is the sanitized tree> \
    --sanitized-tree <full ID of that sanitized tree> \
    --workspace <new path; must not exist> \
    [--protect <governing checkout path>]... \
    ( --no-final-commit \
    | --final-author 'Name <email>' [--final-committer 'Name <email>'] \
      --final-date '<unix-seconds> <+|-HHMM>' --final-message-file <file> )

python3 tools/privacy-history/rewrite_history.py verify \
    --workspace <workspace> --baseline <id> --sanitized-tree <id> --candidate <id>
```

`rewrite` does the following:

1. It creates the workspace as a new mode-0700 directory. Everything under
   it is created with umask 077.
2. It fetches only the baseline and sanitized commits from the source into
   a new bare repository, `repo.git`. Fetching runs `upload-pack`, which
   only reads the source. Git runs with system and global config disabled
   and replace objects ignored.
3. It rewrites commits in topological order, from parents to children.
4. If the rewritten baseline tree already equals the sanitized tree, the
   rewritten baseline is the candidate. Otherwise it adds one **final
   sanitized-tree commit** with that tree, using the explicit author, date
   and message you supplied, so the result can be repeated. That commit's
   only parent is the rewritten baseline. It is reported separately from
   the rewritten historical commits.
5. It verifies the candidate, runs `git fsck --strict`, and compares the
   source snapshot. Only then does it write the evidence, create the
   candidate refs and write `OK`.

`verify` repeats the checks for an existing workspace from first
principles, using `evidence/mapping.tsv`:

- The mapping covers exactly the baseline commits.
- The rewritten history is a one-to-one image of the baseline, in the same
  topological order, with parents mapped in order.
- Each new commit matches its old commit byte for byte, except for the
  `tree` and `parent` lines.
- Every tree difference is the expected `tray.cpp` comment removal: one
  contiguous run of `//` lines directly above the unchanged HTTPS anchor,
  with modes unchanged.
- The final commit, if there is one, has only `tree`, one `parent`,
  `author` and `committer` headers, and its parent is the rewritten
  baseline.
- The candidate tip tree equals `--sanitized-tree`.
- No blob or commit reachable from the candidate holds an SSH Git address.

Exit status: 0 success, 2 usage error, 3 refusal or verification failure.

## Workspace and evidence

```text
<workspace>/            mode 0700
  repo.git/             private bare repository
    refs/original/baseline           original history (recovery copy)
    refs/original/sanitized-commit   source of the sanitized tree
    refs/candidate/rewritten-baseline
    refs/candidate/tip               the candidate
  evidence/             mode 0700, files 0600
    mapping.tsv   old<TAB>new<TAB>status for every baseline commit
                  (changed | unchanged), plus "-<TAB><id><TAB>final-sanitized-tree"
                  when a final commit was added
    summary.json  inputs, counts (baseline_commits, changed, unchanged,
                  merge_commits), rewritten blob IDs with line numbers and
                  removed-line counts, final commit, candidate tip and tree,
                  verification results, boundary statement
    status        OK or FAILED: <reason>
```

The evidence lives outside the candidate tree and is never committed, so
the candidate ID does not depend on it. The workspace holds the original
history under `refs/original/*`. Treat the whole workspace as a private,
local-only recovery copy: never push it, publish it or copy it into a
checkout. Copy only redacted facts from `summary.json` and `mapping.tsv`
(IDs and counts) into reports.

## Boundary: transformation check vs. privacy scan

This tool proves only two things. The narrow historical transformation was
applied exactly, with everything else preserved. The candidate tip tree
equals the supplied sanitized tree. Its SSH-address check over
candidate-reachable objects is a guard for that one transformation. It is
**not** a privacy scan.

The later exact-candidate assignment must also run the project's privacy
scan (the categories in `docs/privacy-exposure.md`, section 2) over every
object reachable from `refs/candidate/tip`. That includes blobs at every
path, path names, commit messages and author and committer metadata. For
example, use `git --git-dir=<workspace>/repo.git rev-list --objects
refs/candidate/tip` as the object list. Record the results separately from
this tool's evidence.

## Use in the exact-candidate assignment

This task did not create the real candidate. `exact_rewrite.py` (next
section) performs every step below and adds the preflight and independent
checks; use it. When the candidate is created:

- Use `--baseline 477ef8947b5c099fc77f2e70efc0a96031575fdd`, the public
  `main` tip observed by the audit. Confirm that it has not moved first.
- Use as `--sanitized-commit` the integrated commit that holds the approved
  sanitized tree, and pass its tree ID as `--sanitized-tree`. Both must be
  reachable in the source repository.
- Use as `--source` the project repository, which is only read. Do not use
  the audit mirror or downloads. Pass the project root and every governing
  worktree as `--protect`.
- Put the workspace at a new path outside every checkout. For example, run
  `d=$(mktemp -d)` and pass `--workspace "$d/candidate"`.
- If the sanitized tree differs from the rewritten baseline, supply the
  final commit identity, a fixed date and a message file explicitly.
- Run `verify` again, then the separate privacy scan. Report from
  `summary.json`: the candidate tip, the old-to-new mapping, the
  changed/unchanged counts, and whether a final commit was added. The
  cutover brief must list the changed commit IDs. Signatures are not
  affected, because the audit found 0 signed commits.

## Exact rewrite recipe (`exact_rewrite.py`)

`exact_rewrite.py` is the executor-compatible entry point for the real
candidate. It wraps `rewrite_history.py` and the project privacy scanner
(`scripts/privacy_scan.py`) without changing or weakening either, and adds
the bindings, preflight and independent checks below. It uses only Python 3,
the standard library and `git`.

### Prerequisites

- Python 3.10 or newer (3.11 or newer for the tests) and Git on `PATH`.
- Run it from a checkout of the integrated commit you pass as
  `--sanitized-commit` (its own bytes must equal the recipe in that tree).
- The project repository must contain the expected public main commit and
  the sanitized commit. By default `--source` is the repository that holds
  the running file (the common Git directory's top level). It is only read.
- Direct anonymous outbound HTTPS to `github.com` and `api.github.com` for
  the read-only preflight and inventory. No token, credential helper, SSH key,
  proxy setting or configured remote is used. Proxies are not inherited; a
  run that cannot reach the host directly stops (preflight) or records
  `unknown`/`unverified` (protection and inventory). TLS trust locations
  (`SSL_CERT_FILE`, `SSL_CERT_DIR`) are honoured.
- A project identity (`user.name` and/or `user.email` as `git config`
  resolves it for the source repository, which may come from the user's own
  config) so the history scan can apply the project's identity rules. It is
  read with every repository-selecting `GIT_*` variable removed (only
  `GIT_CONFIG_GLOBAL`, `GIT_CONFIG_SYSTEM` and `GIT_CONFIG_NOSYSTEM` are
  honoured), passed to the scanner through environment variables, never on
  the command line, and never printed.
- `TMPDIR` (scratch) and the handoff root must be outside every Git
  checkout. The recipe never writes to `TMPDIR` before checking it: the
  preflight and `recheck` create no file or directory at all, and the
  scratch location is resolved (symlinks included) and checked against the
  protected checkouts and by unfenced Git discovery before `mkdtemp`.
  Children of a run (rewrite, verify, Git, scanner) get a `TMPDIR` inside
  the private run directory, never the caller's.

### Executor argv

```sh
# Usable candidate, kept privately (handoff mode):
python3 -B tools/privacy-history/exact_rewrite.py handoff \
    --sanitized-commit <full integrated commit ID> \
    --sanitized-tree <full ID of that commit's tree>

# Same checks, throwaway workspace removed afterwards (scratch mode):
python3 -B tools/privacy-history/exact_rewrite.py scratch \
    --sanitized-commit <ID> --sanitized-tree <ID>
```

Both IDs are required and must be full 40-hex IDs. Nothing is inferred from
branch names, `HEAD` or an earlier preview. Optional: `--source PATH`,
`--protect PATH` (repeatable) and, for handoff, `--handoff-root DIR`.

Exit status: 0 ready, 2 usage error, 3 stop. Stdout carries progress lines
and one final JSON line with only IDs, counts and the protection
observation. Diagnostics are redacted (no paths, URLs, ref names or raw
responses).

### What a run does, in order

1. **Binds the inputs.** `--sanitized-commit` must be a commit whose tree is
   `--sanitized-tree`, and must descend from the expected public main
   `477ef8947b5c099fc77f2e70efc0a96031575fdd`. The recipe file in that tree
   must equal the running recipe. `rewrite_history.py` and
   `scripts/privacy_scan.py` are extracted from that same tree and those
   copies are run.
2. **Finds the endpoint.** The canonical public HTTPS endpoint is the single
   `repositoryUrl` anchor in `app/tray/tray.cpp` of the sanitized tree (the
   address verified in `docs/privacy-exposure.md`). It must have the GitHub
   `https` form for `<OWNER>/sumshade` and must equal the anchor at the
   baseline.
3. **Read-only preflight.** `git ls-remote --refs <endpoint>
   refs/heads/main`, creating no directory or file (nothing under `TMPDIR`
   or anywhere else). Git runs from `/` with an explicit `GIT_DIR` below
   `/dev/null`, so it neither discovers nor opens any repository whatever
   the caller's directory or an enclosing checkout; a `git rev-parse
   --git-dir` under the same environment must fail first. Git gets a
   minimal environment: no `GIT_*` variables from the caller,
   `HOME`/`XDG_CONFIG_HOME`/`TMPDIR` pointing below `/dev/null` (so no user
   config, `.netrc` or credential file can be read), system and global
   config disabled, no credential helper, askpass or prompt,
   `protocol.allow=never` except `https`, and no redirects. The endpoint
   must have the exact canonical form before Git is started. The run stops
   before rewriting if the tip cannot be read or differs from the expected
   tip.
   Branch protection and rulesets are read with anonymous GitHub REST `GET`s
   (`/branches/main`, `/rules/branches/main?per_page=100`). Kept: the
   `protected` flag, how much classic protection is visible (`not
   protected`, `protected (public summary only; details not visible)` or
   `unknown`), the number and sorted types of the effective rules, whether
   the observation is `complete`, and `comparison_sha256`: a SHA-256 over
   the canonical JSON of the visible classic summary (`protected` plus the
   `protection` object) and of every visible effective rule (`type`,
   `parameters`, `ruleset_id`, `ruleset_source_type`, `ruleset_source`,
   order-independent). Raw responses are never stored or printed. The
   observation is `incomplete` (digest `unknown`) if either read fails, is
   malformed, may be truncated (a full page), or if `protected` is true
   without a visible enabled summary, or false with a contradicting one. A
   true boolean or an unchanged rule count is never taken as proof that
   protection is unchanged; only an equal digest of a complete observation
   is. Incomplete, unknown, protected or ruled is a stop condition for any
   future cutover (not for building the candidate).
4. **Fresh private staging directory.** Handoff: the run is built in
   `<handoff root>/.staging-<sanitized commit>-<token>` and is published as
   `<handoff root>/<sanitized commit>` only after every gate has passed. The
   root defaults to `$XDG_STATE_HOME/sumshade-privacy-history` (or
   `~/.local/state/sumshade-privacy-history`); the published name must not
   exist yet. Scratch: a new `mktemp` directory under `TMPDIR` (read from
   the environment and resolved without Python's `gettempdir()`, which
   would probe it by writing a file). Both are mode 0700,
   carry a marker file, and must not overlap the source, its Git directory,
   the recipe's own checkout, any worktree listed by `git worktree list` or
   any `--protect` path. All of those are passed to `rewrite_history.py` as
   `--protect`.
5. **Rewrite.** `rewrite_history.py rewrite` with the final sanitized-tree
   commit made by the established integration identity
   `Waywr <waywr@localhost>`, the fixed message
   `Sanitize tracked files for public release`, and the deterministic date
   of the sanitized commit's committer timestamp. The same inputs always
   give the same candidate ID.
6. **Independent verification.** A separate `rewrite_history.py verify`
   process, then the recipe's own checks on the workspace:
   - `git fsck --strict --full` (workspace, candidate, baseline)
   - the candidate tip tree equals `--sanitized-tree` exactly
   - the mapping is one-to-one over exactly the 90 baseline commits; the
     changed baseline IDs equal an independently computed set (commits whose
     `tray.cpp` holds the SSH comment, plus all their descendants), and the
     added final commit is counted separately
   - parents map in order, author/committer lines and messages are
     identical, the 46 noreply-attributed commits are still 46
   - exactly 4 distinct historical `tray.cpp` rewrites, each a removal of
     one contiguous `//` block holding the SSH address directly above the
     unchanged canonical HTTPS anchor; the anchor is kept at the tip
   - the final commit has exactly the fixed identity, date and message
   - the candidate reaches exactly the rewritten baseline plus the final
     commit; no commit between the baseline and the sanitized commit
     (intermediate worker or integration commits) is reachable
7. **Project history scan.** `privacy_scan.py --history <candidate>` on the
   workspace repository, with the project identity configured as above. The
   scanner is fenced to the candidate repository: it runs with `python3 -I`
   in an empty private directory, `GIT_DIR` set to the workspace repository,
   no other caller `GIT_*` variable, system and global Git config disabled
   and `GIT_NO_REPLACE_OBJECTS=1`; the run stops first if that repository
   holds replacement refs, grafts, alternates or a shallow file. Only the
   intentional scanner inputs pass through: `HOME`, `USER`, `LOGNAME` (the
   scanner's own derived identities) and `SUMSHADE_PRIVACY_FORBID`.
   Any finding, or any status other than a clean pass, stops the run. The
   scanner's own redacted output is kept privately in the run directory;
   only the object count is echoed.
8. **Retention inventory.** The six Actions run IDs and the artifact ID and
   expiry recorded in `docs/privacy-exposure.md` are constants in the
   recipe, and a real run stops unless that document at the sanitized
   commit still holds all of them (and the expected tip). Each handle is
   then read with an anonymous REST `GET` (`/actions/runs/<id>`,
   `/actions/artifacts/<id>`); only the head commit ID, the artifact's
   expiry, expired flag and run association are kept, and each head ID is
   classified against the mapping (`changed -> <new>`, unchanged, or not in
   the baseline history). Anything unreadable is recorded as `unverified`;
   no token is requested and nothing is guessed. Local refs and worktree
   HEADs that retain changed old IDs are grouped per namespace
   (`refs/heads`, `refs/remotes`, `refs/waywr`, ...) and `worktree HEADs`,
   never by ref name or checkout path. Each group records its ref count,
   retaining ref count, and the deduplicated list of the changed old IDs it
   retains, in mapping order, each with its mapping index and new ID; the
   union over all groups is recorded too. Groups with equal counts are
   therefore still distinguishable.
9. **Postflight.** Public main is read again (same isolation) and must still
   be the expected tip. An opaque digest of all source refs, `HEAD` and the
   worktree list must equal the one taken before the run. Otherwise the run
   stops.
10. **Publication.** Handoff only: `result.json`, the brief and `READY` are
   written into the staging directory, which is then renamed into place and
   re-checked (candidate ref and status). Scratch: the directory is removed;
   if removal fails the run exits 3 and prints no result.

Any stop leaves no usable result. Scratch is removed. A handoff never
reaches its published name; whatever was staged (or published, if the
failure came after the rename) is reduced to the marker,
`evidence/status` = `FAILED: <reason>` and, when present, the scanner's
redacted `evidence/history-scan.txt`, and renamed to
`<handoff root>/failed-<sanitized commit>-<token>`. The workspace (and with
it every candidate ref, the mapping and the recovery refs, which the source
repository still holds), `result.json`, the brief and `READY` are deleted.
If that reduction fails, the whole directory is removed instead (after its
marker is checked). `cleanup` removes failure directories too.

### Handoff contents (private, local only)

```text
<handoff root>/<sanitized commit>/   mode 0700
  .sumshade-exact-rewrite            marker (kind, random token, sanitized commit)
  tools/                             tool and scanner copies from the sanitized tree
  workspace/repo.git                 refs/original/* (recovery copy), refs/candidate/*
  workspace/evidence/                mapping.tsv, summary.json, status (from the tool)
  evidence/result.json               redacted IDs, counts, checks, protection, scan counts
  evidence/history-scan.txt          the scanner's redacted output
  evidence/cutover-brief.md          the untracked cutover brief
  evidence/status                    READY
```

A failure directory (`failed-<sanitized commit>-<token>`) holds only the
marker, `evidence/status` (`FAILED: ...`) and possibly
`evidence/history-scan.txt`.

Never push the workspace, copy it into a checkout or publish the mapping.
The replacement ID and the brief are computed outside the tree they describe
and are never committed.

### Cutover brief

`evidence/cutover-brief.md` is generated, redacted and untracked. It lists:

- the verified remote (as "the canonical repositoryUrl" plus a hash prefix),
  the expected tip, the tips observed before and after the run, the
  replacement tip and tree, the rewritten baseline and the separately
  reported final commit
- counts, and every changed commit as `old -> new`
- the exact-tip lease (`--force-with-lease=refs/heads/main:<expected>`) as a
  command template for after approval, using the URL directly (no remote is
  configured)
- the recorded protection observation (flag, classic visibility, rule
  count and types, completeness, comparison value) and stop conditions: the
  `recheck` below must exit 0 immediately before any approved cutover, even
  though values were observed during the run; a different tip, an
  unavailable or incomplete read, a different comparison value (even with
  the same count), or any protection or rule that could prevent the update
  stops the cutover. A recorded `unknown` can never match. Also any rejected
  update (stale lease, protection, rulesets, hooks; no plain `--force`, no
  bypass, no settings change)
- public read-back: `ls-remote` must show the replacement tip, a fresh
  anonymous clone must have the sanitized tree, and
  `scripts/check-privacy.sh --history HEAD` must pass in it
- collaborator resynchronisation, CI effects (Linux CI runs on the new tip;
  old runs and the artifact keep old IDs), signature impact (signed commits
  among the changed IDs), the known hosted old-ID references bound to the
  audit (each of the six recorded run IDs with its verified head ID and
  mapping status, the artifact ID with recorded and observed expiry, run
  association, head and mapping status; unverified entries marked as
  such; the push activity log and events feed), local old-ID references
  grouped by ref namespace and worktree HEADs (refs, retaining refs, and
  which changed old IDs are retained, each as `mapping #<n>: old -> new`
  linked to the numbered mapping list), unknown retention (forks, clones,
  caches, host retention)
- cleanup: scratch removes itself; the handoff is removed after the cutover
  decision with
  `exact_rewrite.py cleanup --sanitized-commit <ID> [--handoff-root DIR]`,
  which deletes the published handoff, failure directories and stale
  staging directories for that commit, each only if it is owned by the
  current user and its marker names a handoff for that commit

### Repeating the observation before a cutover (`recheck`)

Immediately before any separately approved cutover, from a checkout of the
sanitized commit, with the same prerequisites as a run (no token):

```sh
python3 -B tools/privacy-history/exact_rewrite.py recheck \
    --sanitized-commit <ID> \
    --expected-protection <protection.comparison_sha256 from evidence/result.json>
```

It reads the canonical endpoint from the sanitized tree, repeats the
isolated `ls-remote` of `refs/heads/main` and the same anonymous protection
observation, and prints one JSON line (expected and observed tip, the
redacted observation, the stop list). It never writes, configures a remote
or asks for credentials. Exit 0 (`CLEAR`) only if public main is still the
expected tip, the observation is complete, its comparison value equals the
recorded one, and no protection or rule could prevent the update; otherwise
exit 3 (`STOP`): do not cut over, do not change settings, do not seek
credentials. Protection that is present always stops; covering it needs a
separately approved plan outside this recipe.

### Test-only options

`--synthetic-remote`, `--expected-tip` and `--expect-commits/-noreply/-removals`
exist only for the synthetic tests. They must be given together, replace the
public preflight with a local repository (file transport only, same
isolation), skip the protection lookup (`unknown`) and the hosted inventory
(`unverified`), do not require the audit document, and mark the result `SYNTHETIC-READY` and the brief
"SYNTHETIC RUN: not valid for any cutover". The real expectations cannot be
overridden without them.

## Verifying a retained handoff (`verify_handoff.py`)

`verify_handoff.py` is the executor-compatible, read-only check of a handoff
that `exact_rewrite.py handoff` has already published. It does not
regenerate the handoff, does not change its files or refs, publishes
nothing and makes no network read. It inspects the files and Git objects
themselves, not any earlier stdout.

### Prerequisites

- Python 3.10 or newer (3.11 or newer for the tests) and Git on `PATH`.
- Run it from a checkout whose `tools/privacy-history/exact_rewrite.py`
  equals the recipe in the sanitized tree (for example a checkout of the
  sanitized commit or of a later commit that left the recipe unchanged).
  Otherwise it stops.
- The project repository (default: the repository that holds the running
  file; `--source PATH` overrides it) must contain the expected public main
  commit and the sanitized commit. It is only read. The rewrite tool and
  the scanner that are executed are extracted from the sanitized commit in
  that repository. The copies in the handoff are compared with them but
  never executed.
- The published handoff at `<handoff root>/<sanitized commit>`. The root
  resolves as for the recipe: `--handoff-root DIR` if given, otherwise
  `$XDG_STATE_HOME/sumshade-privacy-history` or
  `~/.local/state/sumshade-privacy-history`.
- A project identity (`user.name`/`user.email` as for the recipe) so the
  privacy scans can apply the project's identity rules. A real run stops
  without one.
- `TMPDIR` (default `/tmp`) outside every checkout. The scratch directory
  for the trusted tool copies and scans is a new mode-0700 directory there.
  It is checked before creation and always removed. If it cannot be
  removed, the check fails.
- No other process may change the project's refs, `HEAD` or worktrees
  during the run (about two seconds for the real handoff). A change makes
  the check stop, and it can be run again.

### Executor argv

```sh
python3 -B tools/privacy-history/verify_handoff.py \
    --sanitized-commit <full ID of the handoff's sanitized commit> \
    --sanitized-tree <full ID of that commit's tree> \
    --candidate <full ID of the replacement tip recorded in the handoff> \
    [--handoff-root DIR] [--source PATH]
```

The three IDs are required and must be full 40-hex IDs. Nothing is inferred
from branch names, `HEAD` or the handoff itself. Exit status: 0 verified,
2 usage error, 3 stop. Diagnostics are redacted. They contain no paths, raw
ref names, identities or matching material.

Safe expected output for a valid real handoff: progress lines that start
with `verify-handoff: ok:` (IDs, counts and check names only), followed by
one JSON line with `"status": "VERIFIED"`, `"synthetic": false`,
`"handoff_status": "READY"`, the inputs, candidate tip and rewritten
baseline, the counts (`baseline_commits` 90, `changed_baseline_ids`,
`noreply_attributed_commits` 46, `tray_comment_removals` 4,
`signed_changed_commits`, ...), the history scan object count with 0
findings, the recorded protection observation, `hosted_metadata`,
`local_old_id_refs` and `"network_reads": 0`. Any failure prints only
`verify-handoff: STOP: <reason>` on stderr and no JSON line.

### What it checks

1. **Inputs.** The sanitized commit is a commit whose tree is
   `--sanitized-tree`, and it descends from the expected public main
   `477ef8947b5c099fc77f2e70efc0a96031575fdd`. The recipe in that tree
   equals this checkout's recipe. The canonical endpoint, the audit binding
   and the final commit date are taken from that commit.
2. **Real, private storage.** The handoff root is a private directory owned
   by the current user. The handoff is mode 0700, and every entry is owned
   by the user with no group or other bits. There are no symlinks or
   special files. The layout is exact (marker, `evidence/`, `tools/`,
   `workspace/`, `final-message.txt`), with no staging leftovers or foreign
   files. Evidence files are mode 0600. The marker names a handoff for this
   commit. `evidence/status` is exactly `READY` (a `SYNTHETIC-READY`
   handoff never passes a real check), and the tool status is `OK`. The
   tool copies equal the sanitized tree.
3. **Repository.** `repo.git` is bare. Its config holds only allowlisted
   settings. It has no active hooks, no replacement refs, grafts,
   alternates or shallow file. Its refs are exactly the two candidate refs
   and the two recovery refs, with the expected IDs, and they agree with
   `summary.json`. The candidate tree equals `--sanitized-tree`.
4. **Recorded result.** The inputs, status, mode, recipe version, preflight
   tips (expected tip before and after) and candidate in `result.json` and
   `summary.json` match the explicit inputs.
5. **Transformation.** The trusted copy of `rewrite_history.py verify`
   runs on the workspace. Then the recipe's independent checks run again:
   `git fsck --strict --full`, the one-to-one mapping over every baseline
   commit in topological order plus the final row, the independently
   computed changed set, parents, attribution and messages, noreply count,
   exactly the expected comment removals above the unchanged HTTPS anchor,
   the fixed final commit and the excluded intermediate commits. The counts,
   the changed list and the check list must equal `result.json`.
6. **Privacy scans.** The project scanner (the trusted copy, fenced as in
   the recipe) scans all history reachable from the candidate. It must
   pass and cover the recorded number of objects. The recorded scan output
   must be a clean pass, and the redacted evidence files (marker, status,
   result, brief, scan output, mapping, summary, message) must pass a
   `--path` scan. Evidence must not contain the source, root, handoff or
   home path.
7. **Inventory.** The stop conditions follow from the recorded protection
   observation. The retention inventory is bound to the audit at the
   sanitized commit, holds exactly the six recorded run IDs and the
   recorded artifact and expiry, and each verified head's mapping status
   matches the mapping. Unverified entries must be marked as such, and a
   synthetic handoff may not claim any observed hosted metadata. Each local
   old-ID group lists changed old IDs that match the mapping index and new
   ID, deduplicated and in mapping order. The group counts, the union and
   the totals must agree.
8. **Brief.** `cutover-brief.md` must be exactly what the recipe renders
   from the verified result. The check also confirms the named items: the
   expected and replacement tips and tree, the explicit
   `--force-with-lease=refs/heads/main:<expected>`, the `recheck` drift and
   protection stop, the rejected-update stop, the public read-back (tip,
   tree, privacy check), collaborator and CI effects, signatures, the six
   run handles, the artifact and expiry, local old-ID groups, unknown
   retention, and every changed `old -> new` pair.
9. **Unchanged.** A digest of every handoff entry (name, mode, size, mtime,
   content) and of the project's refs, `HEAD` and worktrees must be the same
   before and after the run.

In `hosted_metadata`, `runs_with_verified_head` and
`artifact_verified_fields` count only items that were observed anonymously
during the handoff run. They are not re-read here.
`runs_recorded_only_unverified` counts audit handles that were recorded but
could not be observed. `not_enumerable` (push activity log, events feed) and
`unknown_external_copies` (forks, clones, caches, host retention) are never
verified. `local_old_id_refs.recorded` describes the handoff's own
inventory. `now_retaining_refs` and `now_matches_recorded` report the
current local refs for information only. New local branches and worktrees
change them, and they are not a failure.

### Test-only options

`--synthetic` with `--expected-tip` and `--expect-commits/-noreply/-removals`
verifies a `SYNTHETIC-READY` handoff built by the recipe's synthetic mode.
The output is then `SYNTHETIC-VERIFIED`, and it says nothing about a real
handoff. Without `--synthetic` the expectations cannot be overridden.

## Tests

```sh
tools/privacy-history/check.sh
```

The check runs `test_rewrite_history.py`, `test_exact_rewrite.py` and `test_verify_handoff.py`. Every fixture is a fabricated
throwaway Git repository in a private temporary directory. The tests cover:

- exact content scope
- already-clean (no-op) history
- affected descendants, two-parent and octopus merges
- preserved metadata, encoding, modes and attribution
- a sanitized-tip tree mismatch
- forged-candidate detection
- refusal to touch the source repository or to reuse a workspace
- workspace overlap with the source, a checkout or a protected path
- unexpected inputs and paths
- signed commits
- the shipped tool files in a sanitized tree, end to end, and refusal of a
  fabricated address in an ordinary file
- no candidate ref after a refusal following construction (guard hit,
  source drift)
- fail-closed source queries
- redacted diagnostics for a fabricated sensitive path, header name and Git
  error
- a symlink at the target path that reuses a blob already rewritten as a
  regular file
- the recipe (`test_exact_rewrite.py`): scratch and handoff runs against a
  synthetic source and a synthetic read-only "public" repository (no
  network), deterministic candidates, private modes, the brief, public drift
  before and during the run, an unreachable endpoint, source drift,
  mismatched or stale inputs, a recipe that differs from the sanitized tree,
  enforced counts, history-scan failures (content, commit message, project
  identity without logging it), a run directory inside a checkout,
  fail-closed protection observation, and marker-checked cleanup
- protection comparison: a visible rule parameter or classic summary change
  with the same boolean, count and types changes the comparison value and
  stops; order and unrelated fields do not; unavailable, malformed,
  possibly truncated or boolean-only reads are incomplete and stop; a
  recorded `unknown` never matches; `recheck` is clear for an unchanged
  synthetic tip and clean observation and stops on tip drift, an
  unreachable endpoint and (via the CLI, read-only) an unobserved
  protection state
- local retention: which changed old IDs each group retains, linked to the
  mapping, with two namespaces of equal counts but different IDs
  distinguished, and no ref names or paths recorded
- staging and failure handling: history-scan failure, postflight drift, a
  failed publication rename, a failure after the rename, an unscrubbable
  failure directory and a failed scratch cleanup; each leaves no published
  handoff, `READY`, `result.json`, brief, workspace or candidate ref, and a
  failed scratch cleanup is never reported as success
- isolation: the preflight ignores repository-local config of the caller's
  directory, `GIT_DIR`, `HOME` global config, `GIT_CONFIG_GLOBAL` and
  `GIT_CONFIG_PARAMETERS` (each shown first to redirect a plain
  `ls-remote`); non-canonical endpoints are refused; with `TMPDIR` in the
  governing checkout, a linked worktree, an enclosing (unprotected)
  checkout or a symlink into a checkout, `scratch` refuses, `handoff`
  (successful and drift-stopped) and `recheck` proceed or stop as usual,
  and in every case no directory under that `TMPDIR` changes (entries and
  nanosecond mtimes, so a created-then-removed probe is detected); the
  in-process preflight and `recheck` never call `mkdtemp` or
  `gettempdir`; the history scan
  ignores a caller `GIT_DIR` whose replacement ref would otherwise inject a
  leaking commit, refuses replacement refs and alternates in the scanned
  repository, keeps `SUMSHADE_PRIVACY_FORBID` without printing it, and the
  project identity read ignores repository overrides
- the retention inventory (verified, unreadable, malformed, foreign and
  mismatched answers; no lookups for a synthetic remote; raw fields not
  kept) and its binding to the audit document

- the handoff verifier (`test_verify_handoff.py`): a synthetic handoff that
  verifies read-only and repeatably (handoff digest and source refs
  unchanged, default root resolution, no scratch left, no path or ref name
  in the output); missing handoff, root or evidence; mismatched candidate,
  tree or commit; a status other than the expected one, including a
  synthetic handoff relabelled `READY`; group- or other-readable files, a
  non-0700 handoff or root, symlinks, unexpected entries, a foreign marker,
  a changed tool copy, a non-allowlisted repository setting, an active
  hook, and moved or extra refs; swapped mapping rows and a missing final
  row; recorded counts, changed list, local old-ID groups or totals, run
  handles, artifact expiry and stop conditions that disagree; synthetic
  claims of hosted metadata; a brief with a weakened lease, a removed stop,
  a wrong pair or extra text; a recorded scan that did not pass; a leak in
  the evidence files (not echoed); a scratch location inside a
  checkout, refused without writing; and scratch setup failures injected
  in a child interpreter before the marker is written, with a partial
  marker, and after the marker is written (each a redacted STOP, no
  result, no scratch left, handoff unchanged), plus a setup failure whose
  scratch removal cannot be confirmed, which fails closed

`TMPDIR` must not point inside a Git checkout, because the tool rightly
refuses workspaces there.
