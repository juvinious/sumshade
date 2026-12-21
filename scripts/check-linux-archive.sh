#!/usr/bin/env bash
# One repeatable check of the real Linux release archive.
#
#   bash ./scripts/check-linux-archive.sh --build vX.Y.Z [--fetch-tray-host] [--require-wm]
#
# Steps, all on the same freshly built file:
#   1. scripts/package-linux.sh --version vX.Y.Z --build --output-dir SCRATCH/dist
#      builds the real archive (needs cmake, a C++ compiler and Qt 6
#      development files). The archive path printed as the last line of its
#      standard output is captured and validated: it must be the expected
#      SCRATCH/dist/sumshade-vX.Y.Z-linux-x86_64.tar.gz, a readable regular
#      file, never a fixture.
#   2. The generated SHA-256 sidecar (ARCHIVE.sha256) is required and verified
#      with `sha256sum --check`; the digest is reported.
#   3. scripts/check-install.sh --archive ARCHIVE (temporary-home install,
#      reinstall, uninstall and offscreen launch checks).
#   4. scripts/check-installed-desktop.sh --archive ARCHIVE [options]
#      (desktop entry via gtk-launch, tray, shortcut relaunch on a private Xvfb
#      display; it reports the display stack it used).
#
# Options forwarded to scripts/check-installed-desktop.sh:
#   --fetch-tray-host  download the Ubuntu stalonetray package into that
#                      check's temporary directory when stalonetray is not on
#                      PATH (apt-get download; no system install, no privileges).
#   --require-wm       fail unless the window-manager (XFWM 4) cycle also runs.
#
# Everything is built and installed in a fresh temporary directory outside the
# checkout (under ${TMPDIR:-/tmp}) that is removed on exit; no archive is left
# in the repository. Any missing prerequisite or failing child check fails this
# script; no fixture is ever substituted and no desktop coverage is claimed
# unless the desktop check itself passed.
set -euo pipefail

prog=check-linux-archive.sh
usage() {
    printf 'Usage: %s --build vX.Y.Z [--fetch-tray-host] [--require-wm]\n' "$0"
    printf '  --fetch-tray-host  forwarded to check-installed-desktop.sh: fetch stalonetray with apt-get download if absent\n'
    printf '  --require-wm       forwarded to check-installed-desktop.sh: require the XFWM 4 window-manager cycle\n'
}
fail() {
    printf '%s: FAIL: %s\n' "$prog" "$*" >&2
    exit 1
}

version='' desktop_opts=()
while (($#)); do
    case "$1" in
        --build) (($# >= 2)) || { usage >&2; exit 2; }; version=$2; shift 2 ;;
        --fetch-tray-host|--require-wm) desktop_opts+=("$1"); shift ;;
        -h|--help) usage; exit 0 ;;
        *) usage >&2; exit 2 ;;
    esac
done
[[ -n $version ]] || { usage >&2; exit 2; }
[[ $version =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]] || fail "--build needs a version of the form vX.Y.Z (got '$version')."

root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
for script in package-linux.sh check-install.sh check-installed-desktop.sh; do
    [[ -r $root/scripts/$script ]] || fail "missing prerequisite scripts/$script."
done
for tool in bash uname mktemp sha256sum tail cmake; do
    command -v "$tool" >/dev/null || fail "missing prerequisite $tool."
done

printf '%s: OS: %s %s' "$prog" "$(uname -s)" "$(uname -r)"
if [[ -r /etc/os-release ]]; then
    # shellcheck disable=SC1091
    printf ' (%s)' "$(. /etc/os-release && printf '%s' "${PRETTY_NAME:-${NAME:-unknown}}")"
fi
printf '\n%s: architecture: %s\n' "$prog" "$(uname -m)"
[[ $(uname -s) == Linux ]] || fail "this check requires Linux (got $(uname -s))."
[[ $(uname -m) == x86_64 ]] || fail "the release archive is x86_64-only (got $(uname -m))."

scratch=$(mktemp -d "${TMPDIR:-/tmp}/sumshade-check-linux-archive.XXXXXX")
scratch=$(cd -- "$scratch" && pwd -P)
cleanup() {
    local status=$?
    trap '' HUP INT TERM
    chmod -R u+rwX -- "$scratch" 2>/dev/null || true
    if ! rm -rf -- "$scratch"; then
        printf '%s: could not remove %s\n' "$prog" "$scratch" >&2
        status=1
    fi
    exit "$status"
}
trap cleanup EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM
case "$scratch/" in
    "$root"/*) fail "TMPDIR must be outside the checkout ($scratch)." ;;
esac
printf '%s: scratch: %s\n' "$prog" "$scratch"

# 1. Build the real archive and capture the exact emitted path.
dist="$scratch/dist"
printf '%s: building: scripts/package-linux.sh --version %s --build --output-dir %s\n' "$prog" "$version" "$dist"
if ! package_out=$(bash "$root/scripts/package-linux.sh" --version "$version" --build --output-dir "$dist"); then
    fail 'scripts/package-linux.sh --build failed.'
fi
archive=$(tail -n 1 <<< "$package_out")
name="sumshade-$version-linux-x86_64.tar.gz"
[[ $archive == "$dist/$name" ]] ||
    fail "package-linux.sh emitted '$archive', expected '$dist/$name'."
[[ $archive != *FIXTURE* ]] || fail "refusing fixture archive $archive."
[[ -f $archive && ! -L $archive && -r $archive && -s $archive ]] ||
    fail "emitted archive is not a non-empty readable regular file: $archive"

# 2. Require and verify the SHA-256 sidecar.
sidecar="$archive.sha256"
[[ -f $sidecar && -r $sidecar ]] || fail "missing SHA-256 sidecar $sidecar."
read -r digest sidecar_name extra < "$sidecar" || true
[[ $digest =~ ^[0-9a-f]{64}$ && $sidecar_name == "$name" && -z ${extra-} && $(wc -l < "$sidecar") -eq 1 ]] ||
    fail "malformed SHA-256 sidecar $sidecar: $(head -c 200 -- "$sidecar")"
(cd -- "$dist" && sha256sum --check --strict -- "$name.sha256" >&2) ||
    fail "SHA-256 sidecar does not match $archive."
printf '%s: artifact: %s\n' "$prog" "$archive"
printf '%s: sha256: %s (verified against %s)\n' "$prog" "$digest" "$(basename -- "$sidecar")"

# 3. Lifecycle and offscreen launch checks on that file.
printf '%s: running: scripts/check-install.sh --archive %s\n' "$prog" "$archive"
bash "$root/scripts/check-install.sh" --archive "$archive" ||
    fail "scripts/check-install.sh --archive failed (exit $?)."

# 4. Desktop entry, tray and shortcut checks on the same file.
printf '%s: running: scripts/check-installed-desktop.sh --archive %s%s\n' "$prog" "$archive" \
    "${desktop_opts[*]:+ ${desktop_opts[*]}}"
bash "$root/scripts/check-installed-desktop.sh" --archive "$archive" "${desktop_opts[@]}" ||
    fail "scripts/check-installed-desktop.sh --archive failed (exit $?)."

# The file must be unchanged after both checks.
(cd -- "$dist" && sha256sum --check --strict --quiet -- "$name.sha256") ||
    fail "archive changed during the checks: $archive"
printf '%s: PASS: %s (sha256 %s) passed check-install.sh and check-installed-desktop.sh on %s %s.\n' \
    "$prog" "$name" "$digest" "$(uname -s)" "$(uname -m)"
