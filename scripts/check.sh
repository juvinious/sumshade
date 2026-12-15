#!/usr/bin/env bash
set -euo pipefail

usage() {
    printf 'Usage: %s [--x11]\n' "$0"
}

case "$#:${1-}" in
    0:) x11=false ;;
    1:--x11) x11=true ;;
    1:--help|1:-h) usage; exit 0 ;;
    *) usage >&2; exit 2 ;;
esac

if "$x11"; then
    for tool in Xvfb xvfb-run xauth xdotool xclip timeout python3; do
        if ! command -v "$tool" >/dev/null; then
            printf 'X11 smoke and restart checks require %s; install it before running --x11.\n' "$tool" >&2
            exit 1
        fi
    done
    # Use a single-config generator for the documented build/quickcalc layout.
    if command -v make >/dev/null; then
        production_generator='Unix Makefiles'
    elif command -v ninja >/dev/null; then
        production_generator=Ninja
    else
        printf 'X11 checks require Make or Ninja for the production build.\n' >&2
        exit 1
    fi
fi

root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
scratch=$(mktemp -d "$root/.check-build.XXXXXX")
trap 'rm -rf -- "$scratch"' EXIT

test_build="$scratch/tests"
cmake -S "$root" -B "$test_build" -DBUILD_TESTING=ON -DCMAKE_BUILD_TYPE=Debug
cmake --build "$test_build" --config Debug
ctest --test-dir "$test_build" -C Debug --output-on-failure --no-tests=error -R '^core\.calculator$'
ctest --test-dir "$test_build" -C Debug --output-on-failure --no-tests=error -R '^session\.storage$'
ctest --test-dir "$test_build" -C Debug --output-on-failure --no-tests=error -R '^gui\.calculator_window$'

if "$x11"; then
    production_build="$scratch/build"
    cmake -S "$root" -B "$production_build" -G "$production_generator" -DBUILD_TESTING=OFF
    cmake --build "$production_build"
    app="$production_build/quickcalc"
    if [[ ! -x "$app" ]]; then
        printf 'X11 checks could not find the built executable: %s\n' "$app" >&2
        exit 1
    fi
    mkdir -m 700 "$scratch/runtime"
    # Give each driver a private X server without a WM, panels, or clipboard manager.
    # Do not let its Qt processes connect to the caller's desktop session bus.
    for driver in x11_smoke session_restart; do
        XDG_RUNTIME_DIR="$scratch/runtime" DBUS_SESSION_BUS_ADDRESS=disabled: \
            TMPDIR="$scratch" xvfb-run -a -e /dev/stderr -s '-screen 0 1024x768x24 -dpi 96 -nolisten tcp' \
            timeout 45s bash "$root/tests/gui/$driver.sh" "$app"
    done
fi
