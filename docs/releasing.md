# Releasing Sumshade

1. In [`CHANGELOG.md`](../CHANGELOG.md#unreleased), move the bullets for this release out of `## Unreleased` into a new section directly below it. Use the exact heading `## vX.Y.Z`, substituting the version numbers. Keep `## Unreleased` for future changes. Notes come from the nonempty section matching the tag, ending at the next level-two heading or the end of the file. Do not add a date or other text to the version heading.
2. From the repository root, run both checks before cutting the tag:

   ```sh
   ./scripts/check.sh --x11
   ./scripts/check-release.sh
   ```

   See [testing](testing.md#x11-smoke-and-session-restart) for the X11 prerequisites. Fix any failures before proceeding.
3. Cut the matching `vX.Y.Z` tag on the checked commit containing the changelog section. Use stable numeric tags only: a lowercase `v` followed by three dot-separated integers, with no prerelease or build suffix. A push of that tag triggers the release workflow; a missing or empty matching section fails rather than producing a draft with no notes.
4. After the workflow passes its build and checks and creates the draft, review it in GitHub Releases. Confirm the tag points to the intended commit and the notes contain only that version's selected bullets. GitHub supplies its standard source archives (ZIP and tar.gz) from the tag; the workflow attaches no binary assets. The workflow does not publish the draft. Review it before any separate, manual publication.
