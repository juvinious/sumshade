#!/usr/bin/env bash
set -euo pipefail

usage() {
    printf 'Usage: %s [--desktop-x11 | --desktop-wayland | --desktop-xwayland | --no-pkg-config]\n' "$0"
    printf 'Without a mode, download the tools once and run all four desktop checks.\n'
}

fail() { printf 'check-desktop-local: %s\n' "$*" >&2; exit 1; }

case "$#:${1-}" in
    0:) modes=(--desktop-x11 --desktop-wayland --desktop-xwayland --no-pkg-config) ;;
    1:--desktop-x11|1:--desktop-wayland|1:--desktop-xwayland|1:--no-pkg-config) modes=("$1") ;;
    1:--help|1:-h) usage; exit 0 ;;
    *) usage >&2; exit 2 ;;
esac

for tool in apt-get dpkg dpkg-deb uname dirname mktemp rm; do
    command -v "$tool" >/dev/null || fail "missing $tool; run on Ubuntu 26.04 x86-64 with APT and dpkg available."
done
[[ -r /etc/os-release ]] || fail 'cannot identify the distribution from /etc/os-release.'
# The package names and Weston 14 layout below are specific to this release.
. /etc/os-release
arch=$(dpkg --print-architecture) || fail 'dpkg could not report the native package architecture.'
machine=$(uname -m) || fail 'uname could not report the machine architecture.'
if [[ ${ID:-} != ubuntu || ${VERSION_ID:-} != 26.04 || $arch != amd64 || $machine != x86_64 ]]; then
    fail "requires Ubuntu 26.04 x86-64 (amd64); found ${PRETTY_NAME:-unknown distribution}, $machine ($arch)."
fi

root=$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P) || fail 'cannot locate the checkout.'
cd -- "$root" || fail "cannot enter the checkout: $root"
[[ -x ./scripts/check.sh ]] || fail 'cannot execute scripts/check.sh in this checkout.'
scratch=$(mktemp -d "$root/.check-build.tools.XXXXXX") || fail "cannot create a scratch directory in $root; check write access."
trap 'rm -rf -- "$scratch" || fail "could not remove scratch directory: $scratch"' EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM

packages=(xserver-xephyr weston xwayland libweston-14-0 libaml0t64 libei1
    libfreerdp-server3-3 libneatvnc0 liboeffis1 libseat1)
(
    cd -- "$scratch" || fail "cannot enter scratch directory: $scratch"
    # Read existing package indexes without populating APT's system caches.
    apt-get -o Dir::Cache::pkgcache= -o Dir::Cache::srcpkgcache= download "${packages[@]}" ||
        fail 'APT download failed; see the APT error above and check the configured Ubuntu package indexes and network access.'
    shopt -s nullglob
    archives=(./*.deb)
    ((${#archives[@]} == ${#packages[@]})) || fail "expected ${#packages[@]} downloaded .deb files, found ${#archives[@]}."
    for archive in "${archives[@]}"; do
        dpkg-deb -x "$archive" root || fail "could not extract $archive; see the dpkg-deb error above."
    done
)

usr="$scratch/root/usr"
lib="$usr/lib/x86_64-linux-gnu"
libexec="$usr/libexec"
backend="$lib/libweston-14/x11-backend.so"
shell="$lib/weston/desktop-shell.so"
xwayland_module="$lib/libweston-14/xwayland.so"
data="$usr/share/weston"
for executable in "$usr/bin/"{Xephyr,weston,Xwayland} "$libexec/"{weston-desktop-shell,weston-keyboard}; do
    [[ -x $executable ]] || fail "expected executable missing from the extracted packages: ${executable#"$scratch/root/"}"
done
for module in "$backend" "$shell" "$xwayland_module"; do
    [[ -r $module ]] || fail "expected Weston module missing from the extracted packages: ${module#"$scratch/root/"}"
done
[[ -d $data ]] || fail "expected Weston data directory missing from the extracted packages: ${data#"$scratch/root/"}"

run_check() {
    PATH="$usr/bin:$PATH" \
        LD_LIBRARY_PATH="$lib:$lib/weston:$lib/libweston-14" \
        WESTON_MODULE_MAP="x11-backend.so=$backend;desktop-shell.so=$shell;xwayland.so=$xwayland_module" \
        WESTON_DATA_DIR="$data" QUICKCALC_WESTON_LIBEXEC="$libexec" \
        ./scripts/check.sh "$1"
}

status=0
for mode in "${modes[@]}"; do
    printf 'Running ./scripts/check.sh %s\n' "$mode"
    if run_check "$mode"; then
        printf './scripts/check.sh %s exited 0\n' "$mode"
    else
        code=$?
        printf './scripts/check.sh %s exited %d; see the check diagnostics above.\n' "$mode" "$code" >&2
        if (( status == 0 )); then status=$code; fi
    fi
done
exit "$status"
