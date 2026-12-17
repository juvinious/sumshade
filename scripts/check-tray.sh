#!/usr/bin/env bash
# Opt-in black-box check with a real XEmbed notification area.
set -euo pipefail

usage() { printf 'Usage: %s\nBuild Sumshade and check it with stalonetray on private Xvfb.\n' "$0"; }
fail() { printf 'check-tray: %s\n' "$*" >&2; exit 1; }

case "$#:${1-}" in
    0:) ;;
    1:--help|1:-h) usage; exit 0 ;;
    *) usage >&2; exit 2 ;;
esac

for tool in cmake timeout Xvfb xauth mcookie stalonetray xdotool xwininfo xprop xclip xev python3; do
    command -v "$tool" >/dev/null || fail "missing $tool; see docs/testing.md#opt-in-real-x11-tray-check"
done
if command -v ninja >/dev/null; then
    generator=Ninja
elif command -v make >/dev/null; then
    generator='Unix Makefiles'
else
    fail 'missing Make or Ninja for the production build'
fi

root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
scratch=$(mktemp -d "$root/.check-build.tray.XXXXXX")
cleanup() {
    local status=$?
    rm -rf -- "$scratch" || fail "could not remove scratch directory: $scratch"
    exit "$status"
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM

timeout -k 5s 120s cmake -S "$root" -B "$scratch/build" -G "$generator" -DBUILD_TESTING=OFF
timeout -k 5s 120s cmake --build "$scratch/build"
[[ -x $scratch/build/sumshade ]] || fail 'no production sumshade executable'

# In particular, do not inherit the current seat, D-Bus, Wayland, Qt, or
# desktop integration settings. PATH can point to a checkout-local tray host.
env -i "PATH=$PATH" LC_ALL=C.UTF-8 timeout -k 5s 60s bash \
    "$root/tests/gui/tray_desktop.sh" "$scratch" "$scratch/build/sumshade" &
driver=$!
stop_driver() {
    trap '' HUP INT TERM
    kill -TERM "$driver" 2>/dev/null || true
    wait "$driver" || true
    exit 1
}
trap stop_driver HUP INT TERM
wait "$driver"
