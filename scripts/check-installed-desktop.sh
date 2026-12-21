#!/usr/bin/env bash
# Real-artifact desktop check for the Linux release archive.
#
#   scripts/check-installed-desktop.sh --archive PATH [--fetch-tray-host] [--require-wm]
#
# Installs an existing archive made by scripts/package-linux.sh (never a
# fixture, never rebuilt) into a temporary HOME/XDG tree, then on a private,
# cookie-authenticated Xvfb display with a real XEmbed tray host (stalonetray):
#
#   * launches the installed desktop entry through gtk-launch using its XDG
#     application ID (sumshade), from outside the checkout and the package;
#   * observes the real Sumshade window and its single tray icon;
#   * hides the calculator, runs the absolute $HOME/.local/bin/sumshade as a
#     shortcut would, and asserts the same process reappears with one
#     calculator window, one icon and its pending input;
#   * quits from the tray and starts the installed executable directly;
#   * repeats the desktop-entry/shortcut cycle under a real window manager
#     (XFWM 4) when available (required with --require-wm).
#
# --fetch-tray-host downloads the Ubuntu stalonetray package with `apt-get
# download` into the temporary directory when stalonetray is not on PATH; it
# installs nothing system-wide and needs no privileges.
#
# Nothing in the caller's HOME, XDG directories, display or D-Bus session is
# used or touched. Missing prerequisites fail; they never count as a pass.
# Native Wayland is only probed and reported, not exercised (see
# tests/install/desktop-check-results.md).
set -euo pipefail

usage() {
    printf 'Usage: %s --archive PATH [--fetch-tray-host] [--require-wm]\n' "$0"
}
fail() {
    printf 'check-installed-desktop.sh: %s\n' "$*" >&2
    exit 1
}

archive='' fetch=false require_wm=false
while (($#)); do
    case "$1" in
        --archive) (($# >= 2)) || { usage >&2; exit 2; }; archive=$2; shift 2 ;;
        --fetch-tray-host) fetch=true; shift ;;
        --require-wm) require_wm=true; shift ;;
        -h|--help) usage; exit 0 ;;
        *) usage >&2; exit 2 ;;
    esac
done
[[ -n $archive ]] || { usage >&2; exit 2; }

# Resolve the archive (relative to the caller) before changing directories.
[[ -f $archive && -r $archive ]] || fail "archive not found or unreadable: $archive"
archive=$(cd -- "$(dirname -- "$archive")" && pwd -P)/$(basename -- "$archive")
name=$(basename -- "$archive")
if [[ $name == *FIXTURE* ]]; then
    fail "refusing fixture archive $name; fixtures are only for scripts/check-install.sh --fixture."
fi
[[ $name =~ ^sumshade-v[0-9]+\.[0-9]+\.[0-9]+-linux-x86_64\.tar\.gz$ ]] ||
    fail "not a package-linux.sh release archive name: $name"

root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
driver="$root/tests/install/installed_desktop.sh"
[[ -r $driver ]] || fail "missing driver $driver"

for tool in tar gzip sha256sum python3 timeout Xvfb xauth mcookie xdotool xwininfo xprop xclip gtk-launch; do
    command -v "$tool" >/dev/null || fail "missing prerequisite $tool (see tests/install/desktop-check-results.md)."
done
python3 -c 'import ctypes; ctypes.CDLL("libX11.so.6")' 2>/dev/null || fail 'missing prerequisite libX11.so.6 (libx11-6).'

scratch=$(mktemp -d "${TMPDIR:-/tmp}/sumshade-installed-desktop.XXXXXX")
scratch=$(cd -- "$scratch" && pwd -P)
case "$scratch/" in
    "$root"/*) rm -rf -- "$scratch"; fail "TMPDIR must be outside the checkout ($scratch)." ;;
esac

# Processes started from the temporary install (e.g. via gtk-launch, which
# does not keep them as our children) are found by executable path.
stray_processes() {
    local exe pid out=()
    for exe in /proc/[0-9]*/exe; do
        pid=${exe#/proc/}; pid=${pid%/exe}
        if [[ $(readlink -- "$exe" 2>/dev/null) == "$scratch"/* ]]; then out+=("$pid"); fi
    done
    printf '%s\n' "${out[@]}"
}
cleanup() {
    local status=$? pids
    trap '' HUP INT TERM
    pids=$(stray_processes)
    if [[ -n $pids ]]; then
        printf 'check-installed-desktop.sh: stopping leftover processes: %s\n' "$(tr '\n' ' ' <<< "$pids")" >&2
        # shellcheck disable=SC2086
        kill -KILL $pids 2>/dev/null || true
        status=1
    fi
    chmod -R u+rwX -- "$scratch" 2>/dev/null || true
    if ! rm -rf -- "$scratch"; then
        printf 'check-installed-desktop.sh: could not remove %s\n' "$scratch" >&2
        status=1
    elif (( status == 0 )); then
        printf 'cleanup: temporary tree %s removed; no leftover processes.\n' "$scratch"
    fi
    exit "$status"
}
trap cleanup EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM

tray_path=''
if command -v stalonetray >/dev/null; then
    tray_path=$(dirname -- "$(command -v stalonetray)")
    printf 'tray host: %s\n' "$(command -v stalonetray)"
else
    "$fetch" || fail 'missing prerequisite stalonetray (a real XEmbed tray host); install it or pass --fetch-tray-host.'
    for tool in apt-get dpkg-deb ldd; do
        command -v "$tool" >/dev/null || fail "--fetch-tray-host needs $tool"
    done
    mkdir -- "$scratch/tray-host"
    (cd -- "$scratch/tray-host" && apt-get -o Dir::Cache::pkgcache= -o Dir::Cache::srcpkgcache= \
        download stalonetray >&2) || fail 'apt-get download stalonetray failed.'
    debs=("$scratch"/tray-host/stalonetray_*.deb)
    [[ -f ${debs[0]} && ${#debs[@]} == 1 ]] || fail 'expected one downloaded stalonetray package.'
    dpkg-deb -x "${debs[0]}" "$scratch/tray-host/root" || fail 'could not extract stalonetray.'
    tray_path="$scratch/tray-host/root/usr/bin"
    if ldd "$tray_path/stalonetray" | grep -q 'not found'; then
        fail 'downloaded stalonetray has unresolved libraries.'
    fi
    printf 'tray host: stalonetray %s fetched with apt-get download (no installation).\n' \
        "$(dpkg-deb -f "${debs[0]}" Version)"
fi

# Provenance of the artifact under test.
printf '== archive provenance ==\n'
printf 'archive: %s\n' "$archive"
printf 'sha256:  %s\n' "$(sha256sum -- "$archive" | cut -d' ' -f1)"
if [[ -f $archive.sha256 ]]; then
    (cd -- "$(dirname -- "$archive")" && sha256sum --check --strict --status -- "$name.sha256") ||
        fail "archive does not match $name.sha256"
    printf 'sidecar: %s.sha256 matches\n' "$name"
else
    printf 'sidecar: none next to the archive\n'
fi
printf 'checked from checkout: %s at %s\n' "$root" "$(git -C "$root" rev-parse HEAD 2>/dev/null || echo unknown)"

printf '== Wayland probe ==\n'
wayland_found=''
for compositor in weston sway labwc cage kwin_wayland mutter gnome-shell Xwayland; do
    if command -v "$compositor" >/dev/null; then wayland_found+=" $compositor"; fi
done
if [[ -n $wayland_found ]]; then
    printf 'found:%s; not exercised by this check (no isolated Wayland session driver).\n' "$wayland_found"
else
    printf 'no nested/headless Wayland compositor or Xwayland on PATH; Wayland not exercised.\n'
fi
if [[ -n ${WAYLAND_DISPLAY-} ]]; then
    printf "caller session has WAYLAND_DISPLAY; it is deliberately not used (not isolated).\n"
fi
printf 'caller XDG_SESSION_TYPE=%s (not used)\n' "${XDG_SESSION_TYPE-unset}"

env -i "PATH=${tray_path:+$tray_path:}/usr/local/bin:/usr/bin:/bin" LC_ALL=C.UTF-8 \
    timeout -k 10s 300s bash "$driver" "$scratch" "$archive" "$require_wm" &
pid=$!
trap 'kill -TERM "$pid" 2>/dev/null; wait "$pid"; exit 1' HUP INT TERM
wait "$pid"
