#!/usr/bin/env bash
# Opt-in black-box check with a real XEmbed notification area.
set -euo pipefail

usage() {
    printf 'Usage: %s [--app EXECUTABLE]\n' "$0"
    printf 'Check production Sumshade with stalonetray, a real clipboard, and AT-SPI on private Xvfb.\n'
    printf 'By default a production build of this checkout is checked; --app checks a supplied\n'
    printf 'executable instead, such as an installed bin/sumshade.\n'
}
fail() { printf 'check-tray: %s\n' "$*" >&2; exit 1; }

supplied=''
case "$#:${1-}" in
    0:) ;;
    1:--help|1:-h) usage; exit 0 ;;
    2:--app) supplied=$2 ;;
    *) usage >&2; exit 2 ;;
esac
if [[ -n $supplied ]]; then
    [[ -f $supplied && -x $supplied ]] || fail "not an executable file: $supplied"
    supplied=$(cd -- "$(dirname -- "$supplied")" && pwd -P)/$(basename -- "$supplied")
fi

for tool in timeout Xvfb xauth mcookie stalonetray xdotool xwininfo xprop xclip xev python3 dbus-daemon dbus-send; do
    command -v "$tool" >/dev/null || fail "missing $tool; see docs/testing.md#opt-in-real-x11-tray-check"
done
registry=$(type -P at-spi2-registryd || true)
if [[ -z $registry ]]; then
    for dir in /usr/libexec /usr/lib/at-spi2-core; do
        if [[ -x $dir/at-spi2-registryd ]]; then
            registry=$dir/at-spi2-registryd
            break
        fi
    done
fi
[[ -n $registry ]] || fail 'missing at-spi2-registryd; install at-spi2-core or provide the registry on PATH.'
if ! env -i "PATH=$PATH" python3 - <<'PY'
import gi
gi.require_version('Atspi', '2.0')
from gi.repository import Atspi
PY
then
    fail 'Python needs PyGObject and the AT-SPI typelib (python3-gi and gir1.2-atspi-2.0 on Debian/Ubuntu).'
fi
if [[ -z $supplied ]]; then
    command -v cmake >/dev/null || fail 'missing cmake; see docs/testing.md#opt-in-real-x11-tray-check'
    if command -v ninja >/dev/null; then
        generator=Ninja
    elif command -v make >/dev/null; then
        generator='Unix Makefiles'
    else
        fail 'missing Make or Ninja for the production build'
    fi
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

if [[ -n $supplied ]]; then
    app=$supplied
    printf 'Checking supplied executable %s\n' "$app"
else
    timeout -k 5s 120s cmake -S "$root" -B "$scratch/build" -G "$generator" -DBUILD_TESTING=OFF
    timeout -k 5s 120s cmake --build "$scratch/build"
    app=$scratch/build/sumshade
    [[ -x $app ]] || fail 'no production sumshade executable'
fi

# In particular, do not inherit the current seat, D-Bus, Wayland, Qt, or
# desktop integration settings. PATH can point to a checkout-local tray host.
env -i "PATH=$PATH" LC_ALL=C.UTF-8 timeout -k 5s 120s bash \
    "$root/tests/gui/tray_desktop.sh" "$scratch" "$app" "$registry" &
driver=$!
stop_driver() {
    trap '' HUP INT TERM
    kill -TERM "$driver" 2>/dev/null || true
    wait "$driver" || true
    exit 1
}
trap stop_driver HUP INT TERM
wait "$driver"
