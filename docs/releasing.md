# Releasing Sumshade

1. In [`CHANGELOG.md`](../CHANGELOG.md#unreleased), move the bullets for this release out of `## Unreleased` into a new section directly below it. Use the exact heading `## vX.Y.Z`, substituting the version numbers. Keep `## Unreleased` for future changes. Notes come from the nonempty section matching the tag, ending at the next level-two heading or the end of the file. Do not add a date or other text to the version heading.
2. From the repository root, run these checks before cutting the tag:

   ```sh
   ./scripts/check.sh --x11
   ./scripts/check-release.sh
   ./scripts/check-privacy.sh
   ./scripts/check-linux-archive.sh --build v0.0.0
   ./scripts/check-portable-archive.sh
   ```

   See [testing](testing.md#x11-smoke-and-session-restart) for the X11 prerequisites, [privacy regression check](testing.md#privacy-regression-check) for the redacted privacy scan and the portable-archive check, [Local release check](#local-release-check) for the release check prerequisites, and [Linux archive checks](testing.md#linux-archive-checks) for the archive. `check-linux-archive.sh` builds the archive with `package-linux.sh`, verifies its `.sha256`, and runs `check-install.sh --archive` and `check-installed-desktop.sh --archive` on the same file. It needs the build prerequisites plus the [desktop test tools](testing.md#desktop-test-tools). `v0.0.0` is a **test version** used only for the archive name and About text; it is not a tag and creates nothing remotely. Also confirm that the latest **Linux CI** run on the commit you will tag passed `linux-archive` and `linux-archive-runtime`. Together these build the same archive on Ubuntu 24.04 and check it on a clean runtime there, which a local check on another system does not prove. Fix any failures before proceeding.
3. Cut the matching `vX.Y.Z` tag on the checked commit containing the changelog section. Use stable numeric tags only: a lowercase `v` followed by three dot-separated integers, with no prerelease or build suffix. A push of that tag triggers the release workflow; a missing or empty matching section fails rather than producing a draft with no notes.
4. The workflow then runs these jobs in order. Any failure stops it before a draft exists:
   - `checks`: validates the tag, extracts the notes, and runs `./scripts/check.sh --x11`.
   - `package`: on Ubuntu 24.04 x86-64, builds `sumshade-vX.Y.Z-linux-x86_64.tar.gz` and its `.sha256` with `./scripts/package-linux.sh --version vX.Y.Z --build`, verifies the digest, privacy-scans the tracked tree and the archive with `./scripts/check-privacy.sh --archive`, and runs `./scripts/check-install.sh --archive` on it.
   - `runtime`: in a clean `ubuntu:24.04` container, verifies the digest of that same artifact. It installs only the documented runtime packages and fails on any development package or unresolved library of `sumshade` or the `xcb` and `offscreen` platform plugins. Then it installs the [desktop test tools](testing.md#desktop-test-tools) separately and, as a regular user, runs `./scripts/check-install.sh --archive` and `./scripts/check-installed-desktop.sh --archive --require-wm`. The bare X11 and XFWM 4 desktop phases must both pass.
   - `draft`: re-verifies the digest and that the archive name matches the tag. It then creates the unpublished draft and attaches exactly the tarball and its `.sha256`.
5. Review the draft in GitHub Releases. Confirm the tag points to the intended commit and the notes contain only that version's selected bullets. Confirm both assets are attached, named for this tag, and that the `.sha256` matches the downloaded tarball (`sha256sum --check`). Optionally, install it on an Ubuntu 24.04 desktop following the [README](../README.md#install-the-prebuilt-linux-release). GitHub also supplies its standard source archives (ZIP and tar.gz) from the tag. The workflow never publishes the draft. Publishing is a separate, manual human action after review. If `gh` created the draft but an asset upload failed, delete that draft before re-running the workflow.

## Local release check

`./scripts/check-release.sh` requires Bash and Python 3. It tests the changelog extractor, then runs actionlint against both GitHub Actions workflows. For offline use, put a trusted actionlint binary for your platform (for example, from the [upstream releases](https://github.com/rhysd/actionlint/releases)) in a local directory and run `PATH="/path/to/local/bin:$PATH" ./scripts/check-release.sh`. With actionlint on `PATH`, the script does not download anything and no system install is needed.

Without actionlint on `PATH`, the script downloads a pinned upstream release on Linux x86-64 or ARM64. This requires HTTPS access to GitHub release assets, `curl`, `tar` with gzip support, standard Linux utilities (`uname`, `mktemp`, `sha256sum`, `chmod`, `rm`), and a writable temporary directory that allows running executables (`TMPDIR` or `/tmp`). It checks the archive against a fixed SHA-256 digest before extracting or running the binary and removes the temporary files afterward. On other platforms, supply actionlint on `PATH`. If lint cannot run, the check fails rather than skipping it.
