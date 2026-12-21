#!/usr/bin/env bash
# Portable-build check: build, inspect and install the release archive from a
# distinct checkout at a synthetic path, with a separate temporary HOME.
#
#   bash ./scripts/check-portable-archive.sh [--version vX.Y.Z] [--fetch-tray-host] [--require-wm]
#
# 1. Clones the committed HEAD of this checkout into
#    SCRATCH/home/SYNTHETIC-USER/src/sumshade-portable, where SYNTHETIC-USER is
#    a fabricated user-name-like segment generated at run time (uncommitted
#    edits are ignored), and removes the clone's remote so it carries no path
#    back here. SCRATCH/home/SYNTHETIC-USER is also the temporary HOME, and
#    TMPDIR for step 3 lives below it, so the build, archive and install paths
#    all look like a personal home directory.
# 2. Privacy-scans that clone's tracked tree, with this checkout's path as a
#    forbidden value.
# 3. From `/`, with HOME, XDG directories and TMPDIR inside SCRATCH, runs the
#    clone's scripts/check-linux-archive.sh --build VERSION (default v0.0.0):
#    package build, SHA-256 sidecar, redacted archive privacy scan (this
#    checkout, the clone and the scratch paths are forbidden values),
#    temporary-home install lifecycle, and the installed desktop entry launched
#    with gtk-launch on a private Xvfb display outside both checkouts.
#    The diagnostics printed by check-linux-archive.sh itself and by the
#    archive privacy scan must not contain SYNTHETIC-USER or SCRATCH; only
#    line counts are reported. (Third-party tool output such as compiler logs
#    is counted for information but not asserted.)
# 4. Confirms this checkout's tracked files and status are unchanged.
#
# Nothing is published; SCRATCH (under ${TMPDIR:-/tmp}) is removed on exit.
set -euo pipefail

prog=check-portable-archive.sh
usage() {
    printf 'Usage: %s [--version vX.Y.Z] [--fetch-tray-host] [--require-wm]\n' "$0"
}
fail() {
    printf '%s: FAIL: %s\n' "$prog" "$*" >&2
    exit 1
}

version=v0.0.0 opts=()
while (($#)); do
    case "$1" in
        --version) (($# >= 2)) || { usage >&2; exit 2; }; version=$2; shift 2 ;;
        --fetch-tray-host|--require-wm) opts+=("$1"); shift ;;
        -h|--help) usage; exit 0 ;;
        *) usage >&2; exit 2 ;;
    esac
done
[[ $version =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]] || fail "--version must look like vX.Y.Z (got '$version')."
for tool in git python3 mktemp grep tee; do
    command -v "$tool" >/dev/null || fail "missing prerequisite $tool."
done

root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
commit=$(git -C "$root" rev-parse --verify HEAD^{commit}) || fail 'cannot resolve HEAD.'
status_before=$(git -C "$root" status --porcelain=v1 --untracked-files=all)

scratch=$(mktemp -d "${TMPDIR:-/tmp}/sumshade-pt.XXXXXX")
scratch=$(cd -- "$scratch" && pwd -P)
cleanup() {
    local status=$?
    trap '' HUP INT TERM
    chmod -R u+rwX -- "$scratch" 2>/dev/null || true
    rm -rf -- "$scratch" || { printf '%s: could not remove scratch\n' "$prog" >&2; status=1; }
    exit "$status"
}
trap cleanup EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM
case "$scratch/" in "$root"/*) fail 'TMPDIR must be outside the checkout.' ;; esac

# A fabricated, user-name-like path segment, built at run time so that no
# tracked file carries it. Kept short: the desktop check creates a D-Bus
# socket 53 bytes below TMPDIR, and dbus-daemon refuses socket paths longer
# than 99 bytes (default /tmp: 44 + 53 = 97).
synthetic_user="fixture-$(od -An -N2 -tx1 /dev/urandom | tr -d ' \n')"
home="$scratch/home/$synthetic_user"
src="$home/src/sumshade-portable"
inner_tmp="$home/t"
log="$scratch/check-linux-archive.log"
((${#inner_tmp} + 53 <= 99)) ||
    fail "TMPDIR is too long for the desktop check's Unix sockets (${#inner_tmp} bytes after nesting; use a shorter TMPDIR)."
mkdir -p -- "$home" "$inner_tmp" "$(dirname -- "$src")"
printf '%s: tested revision: %s\n' "$prog" "$commit"
git clone --quiet --no-hardlinks --no-checkout -- "$root" "$src" ||
    fail 'could not clone the checkout.'
git -C "$src" fetch --quiet -- "$root" "$commit" 2>/dev/null || true
git -C "$src" -c advice.detachedHead=false checkout --quiet --detach "$commit" ||
    fail 'could not check out the tested revision in the synthetic checkout.'
git -C "$src" remote remove origin
[[ $(git -C "$src" rev-parse HEAD) == "$commit" ]] || fail 'synthetic checkout is not at the tested revision.'
printf '%s: synthetic checkout created outside this checkout (path withheld)\n' "$prog"

forbid="$root"$'\n'"$src"$'\n'"$scratch"
case "${HOME:-/}" in /|/root) ;; *) forbid+=$'\n'"$HOME" ;; esac
printf '%s: privacy scan of the synthetic checkout tracked tree\n' "$prog"
SUMSHADE_PRIVACY_FORBID="$forbid" python3 -B "$src/scripts/privacy_scan.py" --tracked "$src" ||
    fail 'tracked-tree privacy scan reported findings (redacted above).'

printf '%s: running the synthetic checkout'"'"'s scripts/check-linux-archive.sh --build %s%s from /\n' \
    "$prog" "$version" "${opts[*]:+ ${opts[*]}}"
(
    cd /
    env HOME="$home" XDG_CONFIG_HOME="$home/.config" XDG_DATA_HOME="$home/.local/share" \
        XDG_STATE_HOME="$home/.local/state" XDG_CACHE_HOME="$home/.cache" TMPDIR="$inner_tmp" \
        SUMSHADE_PRIVACY_FORBID="$forbid" \
        bash "$src/scripts/check-linux-archive.sh" --build "$version" "${opts[@]}"
) 2>&1 | tee -- "$log" || fail 'check-linux-archive.sh from the synthetic checkout failed.'

# The archive check's own diagnostics and the privacy-scan output must use
# neutral labels: none may contain the synthetic user segment or SCRATCH.
own=$(grep -E '^(check-linux-archive\.sh|privacy_scan):' -- "$log" || true)
[[ -n $own ]] || fail 'no check-linux-archive.sh/privacy_scan diagnostics captured.'
own_lines=$(grep -c '' <<< "$own")
own_leaks=$( { grep -F -e "$synthetic_user" -e "$scratch" <<< "$own" || true; } | grep -c '' || true)
other_leaks=$( { grep -Ev '^(check-linux-archive\.sh|privacy_scan):' -- "$log" || true; } |
    { grep -F -e "$synthetic_user" -e "$scratch" || true; } | grep -c '' || true)
printf '%s: archive-check diagnostics: %s line(s), %s containing the synthetic path (must be 0)\n' \
    "$prog" "$own_lines" "$own_leaks"
printf '%s: other tool output lines containing the synthetic path: %s (informational, not asserted)\n' \
    "$prog" "$other_leaks"
[[ $own_leaks == 0 ]] || fail 'archive-check diagnostics disclosed the synthetic path (redacted).'

[[ $(git -C "$root" status --porcelain=v1 --untracked-files=all) == "$status_before" ]] ||
    fail 'the source checkout changed during the check.'
[[ $(git -C "$root" rev-parse HEAD) == "$commit" ]] || fail 'the source checkout HEAD moved.'
printf '%s: PASS: revision %s built, scanned and installed from a distinct synthetic checkout and home.\n' \
    "$prog" "$commit"
