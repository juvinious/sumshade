# Releasing Sumshade

1. In [`CHANGELOG.md`](../CHANGELOG.md#unreleased), move the bullets for this release out of `## Unreleased` into a new section directly below it. Use the exact heading `## vX.Y.Z`, substituting the version numbers. Keep `## Unreleased` for future changes. Notes come from the nonempty section matching the tag, ending at the next level-two heading or the end of the file. Do not add a date or other text to the version heading.
2. From the repository root, run both checks before cutting the tag:

   ```sh
   ./scripts/check.sh --x11
   ./scripts/check-release.sh
   ```

   See [testing](testing.md#x11-smoke-and-session-restart) for the X11 prerequisites and [Local release check](#local-release-check) for the release check prerequisites. Fix any failures before proceeding.
3. Cut the matching `vX.Y.Z` tag on the checked commit containing the changelog section. Use stable numeric tags only: a lowercase `v` followed by three dot-separated integers, with no prerelease or build suffix. A push of that tag triggers the release workflow; a missing or empty matching section fails rather than producing a draft with no notes.
4. After the workflow passes its build and checks and creates the draft, review it in GitHub Releases. Confirm the tag points to the intended commit and the notes contain only that version's selected bullets. GitHub supplies its standard source archives (ZIP and tar.gz) from the tag; the workflow attaches no binary assets. The workflow does not publish the draft. Review it before any separate, manual publication.

## Local release check

`./scripts/check-release.sh` requires Bash and Python 3. It tests the changelog extractor, then runs actionlint against both GitHub Actions workflows. For offline use, put a trusted actionlint binary for your platform (for example, from the [upstream releases](https://github.com/rhysd/actionlint/releases)) in a local directory and run `PATH="/path/to/local/bin:$PATH" ./scripts/check-release.sh`. With actionlint on `PATH`, the script does not download anything and no system install is needed.

Without actionlint on `PATH`, the script downloads a pinned upstream release on Linux x86-64 or ARM64. This requires HTTPS access to GitHub release assets, `curl`, `tar` with gzip support, standard Linux utilities (`uname`, `mktemp`, `sha256sum`, `chmod`, `rm`), and a writable temporary directory that allows running executables (`TMPDIR` or `/tmp`). It checks the archive against a fixed SHA-256 digest before extracting or running the binary and removes the temporary files afterward. On other platforms, supply actionlint on `PATH`. If lint cannot run, the check fails rather than skipping it.
