# Public exposure audit (redacted)

This report covers what the public Sumshade repository exposes, as found by read-only inspection. It holds no private values. Account names, personal names and email addresses are given only as categories and counts. Evidence handles (commit and blob IDs, run and artifact IDs, file paths and line counts) can be used for a later targeted check. They do not reveal the matched values.

No public writes, ref updates, hosted cleanup or history rewrites were done.

## 1. Verified public repository and observed main tip

| Item | Result |
| --- | --- |
| Repository | GitHub repository `<OWNER>/sumshade`, as named by the project-local `remote.upstream` setting. The owner account name is public on GitHub but is written as `<OWNER>` in this report. |
| Project-local provenance | (a) `remote.upstream` in the project's Git config is a GitHub SSH URL with two path segments, the last being `sumshade`, and no embedded credentials. `branch.main` tracks `upstream` `refs/heads/main`. (b) The `repositoryUrl` constant in `app/tray/tray.cpp`, and its comment, name the same owner and repository. Both sources agree. |
| Read-only host checks | Anonymous `git ls-remote` over HTTPS against that repository. Anonymous GitHub REST `GET /repos/<OWNER>/sumshade`, which reports `private: false`, `visibility: public`, `fork: false`, `default_branch: main`, created 2026-12-16T03:55:18Z, last push 2026-12-21T05:56:36Z. |
| Observed `refs/heads/main` | **`477ef8947b5c099fc77f2e70efc0a96031575fdd`** (`HEAD` gives the same commit) |
| Observation time | 2026-12-21T06:02:25Z (UTC), confirmed again with an anonymous mirror clone at about 06:03Z |
| Local refs | Local `main` and `upstream/main` are the same commit, but they were not used as evidence of the public tip. The local `waywr-work` branch (target `e775ebd…`) and the integration branches are local only and are **not** public main. |

Cutover lease: any later replacement of public main must lease on `477ef8947b5c099fc77f2e70efc0a96031575fdd`. If `refs/heads/main` has moved, stop. Branch protection and ruleset checks returned *not protected* and 0 rules, but check again before cutover.

## 2. Audit method

- The audit used a mirror clone of the public repository in a mode-0700 temporary directory outside the project. It is not in any checkout and was not pushed.
- **90 commits** are reachable from the observed tip: 186 unique blobs and 186 (blob, path) pairs. All of them were scanned. The scan covered:
  - blob contents and path names in every historical tree
  - commit messages
  - author and committer names and emails
  - signature status
- Private-identifier categories searched:
  - the local account login name
  - the locally configured Git identity name
  - the machine hostname
  - home-directory paths (`/home/*`, `/Users/*`, `C:\Users\*`) other than portable examples
  - email addresses other than example domains and GitHub noreply addresses
  - private IPv4 ranges
  - private-network URL suffixes (`.local`, `.lan`, `.internal`, `.corp`, `.home`, `.intranet`)
  - Waywr state or worktree paths
  - credential patterns: GitHub tokens, AWS key IDs, private-key headers, Slack and Google key formats, and `password` / `secret` / `token` / `api_key` assignments
- Raw case-insensitive substring counts for the private identifiers were also run across all blobs and messages, so that word-boundary matching would not hide anything.
- Public repository URL references and public commit attribution were inventoried as their own surfaces (sections 3.1 and 3.2). Text inside them is not counted as a private-identifier finding, and this report does not state how any private identifier relates to them.
- Separately, the public owner name was counted across blobs and messages to inventory where the public repository URL appears.

## 3. Findings

### 3.1 Commit history reachable from `477ef89`

| Category | Result | Evidence handles |
| --- | --- | --- |
| Credentials | **None found** | — |
| Hostname | None found (0 raw matches in blobs and messages) | — |
| Local login name or configured Git identity name | None found (public URL and attribution surfaces are handled as described in section 2) | — |
| Private IPv4, private-network URLs, Waywr state paths | None found | — |
| Matches in path names | None (0 historical paths flagged) | — |
| Matches in commit messages | None (0 of 90 messages flagged) | — |
| **Public repository URL references** (public attribution surface, not a private-identifier category) | **23 lines in 19 historical blobs**, across 4 paths. The public owner name appears only inside `github.com[/:]<OWNER>/sumshade` references. | `app/tray/tray.cpp` (4 blob versions, 2 lines each: the canonical HTTPS URL constant, plus a comment describing a local Git remote setting in SSH form). `docs/desktop.md` (4 versions, 1 line). `docs/testing.md` (7 versions, 1 line). `tests/gui/calculator_window_test.cpp` (4 versions, 1 line). |
| Home-directory paths | Matches only in portable synthetic paths: a container test user `/home/tester` and `$HOME`-relative paths. No real user's home path. | `.github/workflows/ci.yml`, `.github/workflows/release.yml`, `scripts/check-linux-noble.sh`, `docs/testing.md`, `tests/install/installed_desktop.sh` |
| Email addresses in content | 4 lines. All of them are the generic, non-personal SSH transport prefix of the public Git host (a fixed service account, not a person's contact address) in the `tray.cpp` remote comment. No personal address. | tray.cpp blobs `dcbbff42dbe0`, `5f1c2e15a878`, `7b1fc454802d`, `1272d57c934d` |

At the tip there are 5 public repository URL lines in 4 files.

**Classification:**
- The canonical HTTPS URL is the public project's own address. It is likely intended attribution, needed for the About link and its test.
- The `tray.cpp` comment that quotes an SSH remote form (`remote.upstream.url is git@…`) describes a local Git configuration rather than the product. It is a *review candidate* for the tracked-tree scrub. It is not a credential.
- No real user's home-directory path was found in public history.

### 3.2 Commit identity metadata and signatures

| Item | Result |
| --- | --- |
| Distinct author identities | 2 (author and committer are the same on every commit) |
| Personal identity | 46 commits, using a personal display name and a GitHub `users.noreply.github.com` address. This is intentional public attribution and should be kept. No personal or machine email domain appears. |
| Tool identity | 44 commits by the `Waywr` integration identity, which uses a loopback-domain address. No personal data. |
| Machine/hostname-derived emails | None |
| GPG/SSH signatures | 0 of 90 commits signed (`%G?` = `N` on all) |
| Tags | None, local or public |

### 3.3 Other hosted surfaces (checked 2026-12-21 06:02–06:05Z)

| Surface | Access | Result |
| --- | --- | --- |
| Branches | Anonymous `ls-remote` + REST | 1 (`main`). No other branches. |
| Tags | Anonymous | 0 |
| Pull requests (all states) and `refs/pull/*` | Anonymous REST + `ls-remote` | 0. No PR refs advertised. |
| Issues, commit comments, deployments | Anonymous REST | 0 each |
| Releases and release assets | Anonymous REST | 0 |
| GitHub Pages, wiki, discussions | Anonymous REST | Not enabled |
| Forks | Anonymous REST | 0 forks (network count 0, 0 stars, 0 watchers) |
| Push history (repository activity API) | Authenticated read-only | 1 branch creation + 6 pushes to `main`. All were fast-forwards, and every `before` commit is reachable from the tip. No force pushes, and no unreachable hosted commits are known. |
| Public events feed | Anonymous | 5 events (3 push, 1 create, 1 public). Push payloads can carry commit author metadata, which is the noreply identity above. |
| Actions workflows | Anonymous | 2 active (`Linux CI`, `Draft release`) |
| Actions runs | Anonymous metadata. Logs read with an authenticated read-only API session, because anonymous log download returns HTTP 403. | 6 `Linux CI` push runs: `49819181866`, `49910024648`, `50072095235`, `50083522333`, `50719293522`, `50739033954`. All succeeded, and all head commits are reachable from the tip. All 6 log bundles were scanned. The public owner name appears only in the repository slug, plus 2 lines of the checkout version string derived from it in run `50739033954`. No hostname, personal email, real home path, private IP or credential pattern was found. |
| Actions artifacts | Authenticated read-only download (anonymous gets HTTP 401) | 1 artifact: `17410754217` `linux-archive-test-1` (69,367 bytes, from run `50739033954`). Not expired; **expires 2026-12-24T05:57:23Z**. It contains `sumshade-v0.0.0-linux-x86_64.tar.gz` and its `.sha256`. The extracted archive has 7 files. Only portable `/home/you` examples matched (4), plus 1 repository URL inside `bin/sumshade` (the About link). No other identifiers. |
| Actions caches | Authenticated read-only | 0 |
| Environments, branch protection, rulesets | Authenticated read-only | 0 environments. `main` not protected, 0 branch rules. |

## 4. Not covered, and other limits

- **Third-party copies.** Clones, mirrors, search-engine or archive caches, package indexes and other copies outside GitHub's API could not be listed. A history rewrite does not remove them.
- **GitHub's own retention.** After a forced update, GitHub can keep old commits reachable by SHA: through run pages, the events feed and the activity log, and through cached commit or diff views until garbage collection. These cannot be inspected or controlled read-only. Treat them as residual.
- **CI log scope.** Only the 6 runs the API currently lists were scanned. Any deleted or expired runs could not be inspected.
- **Pattern limits.** The scan is pattern-based. A personal value that is not one of the searched local identifiers and does not match a listed pattern would not be found.
- **Out of scope for this report.** The local release archive and the current working tree are audited by the tracked-tree and archive tasks.

## 5. Credential status

No credential patterns were found in history, metadata, CI logs or the artifact. **Revocation or rotation is not urgent** based on this audit.

## 6. Notes for the history-candidate and cutover tasks

1. **Baseline:** the expected remote tip is `477ef8947b5c099fc77f2e70efc0a96031575fdd`, observed at 2026-12-21T06:02:25Z. Use it as the lease value, and stop if it has moved.
2. **Scope of the rewrite:** no private-identifier category had a confirmed match in public history. Public repository URL references occur in 19 blobs, 4 paths, 23 lines. If the scrub keeps the canonical HTTPS URL as intended attribution, the only remaining history target is likely the `tray.cpp` SSH-remote comment (4 blob versions). The candidate should be validated against whatever the tracked-tree task decides to keep.
3. **Metadata:** keep the 46 noreply-attributed personal commits and the 44 tool-identity commits as they are. No identity rewrite is needed for privacy.
4. **Signatures:** 0 of 90 commits are signed, so a rewrite invalidates no signatures. Rewritten commits and all their descendants get new IDs. The exact count of changed IDs and the old-to-new mapping must come from candidate validation and be listed in the cutover brief.
5. **Existing references to old SHAs:**
   - 6 Actions runs and 1 artifact (expires 2026-12-24)
   - the push activity log and events feed
   - local `waywr-work` and `waywr/*` branches, `refs/remotes/upstream/main`, and 57 local `refs/waywr/archive/*` refs, all of which keep the original history locally
   - none in `CHANGELOG.md`, which contains no commit IDs
   
   No tags, releases, PRs or forks point at old SHAs.
6. **CI effects:** a forced update of `main` will start the `Linux CI` push workflow on the new tip. The old runs stay listed against their old SHAs.
7. **Recovery copy:** the original-history mirror used for this audit is in a mode-0700 temporary directory outside the project. It must stay local and must never be pushed.
