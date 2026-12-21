#!/usr/bin/env bash
# Exercises the Linux release archive and per-user installer in temporary homes.
#
#   scripts/check-install.sh --build vX.Y.Z
#       Build the real archive with scripts/package-linux.sh --build (needs the
#       CMake install rules, Qt 6 development files and a compiler), then run
#       the lifecycle checks and launch the installed program offscreen.
#   scripts/check-install.sh --archive PATH
#       Run the lifecycle and launch checks on an existing real archive.
#   scripts/check-install.sh --fixture
#       Interim installer-only evidence: package a stand-in shell script in a
#       staged fixture prefix (marked FIXTURE-NOT-FOR-RELEASE). This proves
#       installer behavior only, not the real archive or application.
#
# For the real desktop-entry launcher, tray and shortcut check of an existing
# archive on a private X server, see scripts/check-installed-desktop.sh.
#
# All work happens in a temporary directory outside the checkout; nothing in
# the caller's HOME or data directories is touched.
set -euo pipefail

usage() {
    printf 'Usage: %s (--build vX.Y.Z | --archive PATH | --fixture)\n' "$0"
}

fail() {
    printf 'check-install.sh: %s\n' "$*" >&2
    exit 1
}

root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
case "$#:${1-}" in
    2:--build) mode=build; version=$2 ;;
    2:--archive) mode=archive; archive=$2 ;;
    1:--fixture) mode=fixture ;;
    1:--help|1:-h) usage; exit 0 ;;
    *) usage >&2; exit 2 ;;
esac
for tool in tar gzip sha256sum python3 find sort cmp timeout; do
    command -v "$tool" >/dev/null || fail "$tool is required."
done

scratch=$(mktemp -d "${TMPDIR:-/tmp}/sumshade-check-install.XXXXXX")
cleanup() {
    local status=$?
    chmod -R u+rwX -- "$scratch" 2>/dev/null || true
    rm -rf -- "$scratch" || { printf 'check-install.sh: could not remove %s\n' "$scratch" >&2; status=1; }
    exit "$status"
}
trap cleanup EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM

case "$mode" in
    build)
        archive=$("$root/scripts/package-linux.sh" --version "$version" --build --output-dir "$scratch/dist" | tail -n 1)
        kind=real
        ;;
    archive)
        [[ -f "$archive" ]] || fail "archive not found: $archive"
        archive=$(cd -- "$(dirname -- "$archive")" && pwd)/$(basename -- "$archive")
        kind=real
        ;;
    fixture)
        version=v0.0.0
        stage="$scratch/fixture-stage"
        mkdir -p -- "$stage/bin" "$stage/share/applications"
        cat > "$stage/bin/sumshade" <<EOF
#!/bin/sh
# Sumshade installer TEST FIXTURE $version - not the application.
printf 'fixture-launch %s\n' "\$0" >> "\$HOME/fixture-launches.log"
EOF
        chmod 755 "$stage/bin/sumshade"
        cp -- "$root/packaging/sumshade.desktop" "$stage/share/applications/sumshade.desktop"
        archive=$("$root/scripts/package-linux.sh" --version "$version" --prefix "$stage" \
            --output-dir "$scratch/dist" --fixture | tail -n 1)
        kind=fixture
        printf 'check-install.sh: FIXTURE MODE - installer behavior only; not real archive or application evidence.\n'
        ;;
esac

printf 'check-install.sh: checking %s\n' "$archive"
timeout --kill-after=10s 300s bash "$root/tests/install/lifecycle.sh" "$archive" "$kind" "$scratch/run"
