#!/usr/bin/env bash
# Opt-in bootstrap for the real X11 tray check; nothing is installed.
set -euo pipefail

fail() { printf 'check-tray-local: %s\n' "$*" >&2; exit 1; }

root=$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P) || fail 'cannot locate the checkout.'
cd -- "$root" || fail "cannot enter the checkout: $root"
[[ -x ./scripts/check-tray.sh ]] || fail 'cannot execute scripts/check-tray.sh in this checkout.'

# Leave help and argument validation to the check, without touching APT.
case "$#:${1-}" in
    0:|2:--app) ;;
    *) exec ./scripts/check-tray.sh "$@" ;;
esac
if type -P stalonetray >/dev/null; then
    exec ./scripts/check-tray.sh "$@"
fi

for tool in apt-get dpkg-deb ldd; do
    command -v "$tool" >/dev/null || fail "missing $tool; use an Ubuntu host with APT, dpkg-deb and ldd, or provide a runnable stalonetray on PATH."
done

scratch=$(mktemp -d "$root/.check-build.tray-tools.XXXXXX") || fail "cannot create a scratch directory in $root; check write access."
cleanup() {
    local status=$?
    trap '' HUP INT TERM
    if ! rm -rf -- "$scratch"; then
        printf 'check-tray-local: could not remove scratch directory: %s\n' "$scratch" >&2
        if (( status == 0 )); then status=1; fi
    fi
    exit "$status"
}
trap cleanup EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM

# Use existing indexes without populating APT's system caches.
(cd -- "$scratch" && apt-get -o Dir::Cache::pkgcache= -o Dir::Cache::srcpkgcache= download stalonetray) ||
    fail 'APT download failed; check that existing Ubuntu universe indexes contain stalonetray and that the configured mirror is reachable.'
shopt -s nullglob
archives=("$scratch"/stalonetray_*.deb)
(( ${#archives[@]} == 1 )) || fail "expected one stalonetray package, found ${#archives[@]}."
archive=${archives[0]}
version=$(dpkg-deb -f "$archive" Version) || fail 'could not read the stalonetray package version.'
dpkg-deb -x "$archive" "$scratch/root" || fail 'could not extract stalonetray; see the dpkg-deb error above.'

bin="$scratch/root/usr/bin"
[[ -x $bin/stalonetray ]] || fail 'the extracted package has no executable usr/bin/stalonetray.'
# The tray driver clears the environment, so check the system libraries only.
if ! libraries=$(env -i "PATH=$PATH" LC_ALL=C ldd "$bin/stalonetray" 2>&1) || [[ $libraries == *'not found'* ]]; then
    printf '%s\n' "$libraries" >&2
    fail 'cannot resolve stalonetray runtime libraries; use a host with the package runtime dependencies (and matching architecture) already available.'
fi

printf 'Running ./scripts/check-tray.sh with checkout-local stalonetray %s\n' "$version"
# Keep the package tree in place until the foreground check has exited.
PATH="$bin:$PATH" ./scripts/check-tray.sh "$@"
