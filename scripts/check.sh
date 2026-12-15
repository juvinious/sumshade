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
    for tool in Xvfb xvfb-run xauth xdotool xclip timeout; do
        if ! command -v "$tool" >/dev/null; then
            printf 'X11 smoke requires %s; install it before running --x11.\n' "$tool" >&2
            exit 1
        fi
    done
fi

root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
build=$(mktemp -d "$root/.check-build.XXXXXX")
trap 'rm -rf -- "$build"' EXIT

cmake -S "$root" -B "$build" -DBUILD_TESTING=ON -DCMAKE_BUILD_TYPE=Debug
cmake --build "$build" --config Debug
ctest --test-dir "$build" -C Debug --output-on-failure --no-tests=error -R '^core\.calculator$'
ctest --test-dir "$build" -C Debug --output-on-failure --no-tests=error -R '^gui\.calculator_window$'

if "$x11"; then
    app="$build/quickcalc"
    if [[ -x "$build/Debug/quickcalc" ]]; then
        app="$build/Debug/quickcalc"
    fi
    if [[ ! -x "$app" ]]; then
        printf 'X11 smoke could not find the built executable: %s\n' "$app" >&2
        exit 1
    fi
    mkdir "$build/runtime"
    chmod 700 "$build/runtime"
    # Run the internal driver on a private X server without a window manager or panels.
    XDG_RUNTIME_DIR="$build/runtime" TMPDIR="$build" xvfb-run -a \
        -e /dev/stderr -s '-screen 0 1024x768x24 -dpi 96 -nolisten tcp' \
        timeout 45s bash "$root/tests/gui/x11_smoke.sh" "$app"
fi
