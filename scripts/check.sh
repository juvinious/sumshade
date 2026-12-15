#!/usr/bin/env bash
set -euo pipefail

usage() {
    printf 'Usage: %s [--x11 | --desktop-x11 | --desktop-wayland | --desktop-xwayland | --no-pkg-config]\n' "$0"
}

desktop=''
case "$#:${1-}" in
    0:) x11=false ;;
    1:--desktop-x11|1:--desktop-wayland|1:--desktop-xwayland|1:--no-pkg-config) x11=false; desktop=$1 ;;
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
cleanup_scratch() {
    local status=$?
    if ! rm -rf -- "$scratch"; then
        printf 'check.sh: could not remove scratch directory: %s\n' "$scratch" >&2
        if (( status == 0 )); then status=1; fi
    fi
    exit "$status"
}
trap cleanup_scratch EXIT

if [[ -n "$desktop" ]]; then
    case "$desktop" in
        --desktop-x11) tools=(Xephyr xfwm4 dbus-daemon dbus-send xrandr xprop xev stdbuf xclip) ;;
        --no-pkg-config) tools=(Xephyr xfwm4 dbus-daemon dbus-send xrandr xprop xev stdbuf) ;;
        --desktop-wayland) tools=(weston) ;;
        --desktop-xwayland) tools=(weston Xwayland xprop) ;;
    esac
    for tool in Xvfb xauth mcookie xdotool xwininfo import python3 timeout nm "${tools[@]}"; do
        if ! command -v "$tool" >/dev/null; then
            printf '%s requires %s; install it before running this check.\n' "$desktop" "$tool" >&2
            exit 1
        fi
    done
    if command -v make >/dev/null; then
        production_generator='Unix Makefiles'
    elif command -v ninja >/dev/null; then
        production_generator=Ninja
    else
        printf '%s requires Make or Ninja.\n' "$desktop" >&2
        exit 1
    fi
    configure=(-DBUILD_TESTING=OFF -DCMAKE_EXPORT_COMPILE_COMMANDS=ON)
    if [[ "$desktop" == --no-pkg-config ]]; then
        configure+=(-DCMAKE_DISABLE_FIND_PACKAGE_PkgConfig=TRUE)
    fi
    production_build="$scratch/build"
    timeout --kill-after=5s 120s cmake -S "$root" -B "$production_build" -G "$production_generator" "${configure[@]}"
    timeout --kill-after=5s 120s cmake --build "$production_build"
    app="$production_build/quickcalc"
    nm -D --undefined-only "$app" > "$scratch/symbols"
    overlay_import=' U xcb_get_selection_owner(@.*)?$'
    case "$desktop" in
        --no-pkg-config)
            grep -Eq '^CMAKE_DISABLE_FIND_PACKAGE_PkgConfig:(BOOL|UNINITIALIZED)=TRUE$' "$production_build/CMakeCache.txt"
            [[ -s "$production_build/compile_commands.json" ]]
            if grep -q -- '-DQUICKCALC_HAVE_XCB' "$production_build/compile_commands.json" ||
                grep -Eq "$overlay_import" "$scratch/symbols"; then
                printf 'Unexpected XCB overlay implementation in the no-pkg-config executable.\n' >&2
                exit 1
            fi
            printf 'Production-only build with FindPkgConfig disabled: no QUICKCALC_HAVE_XCB or direct XCB selection-owner import.\n'
            ;;
        --desktop-x11|--desktop-xwayland)
            if ! grep -Eq "$overlay_import" "$scratch/symbols"; then
                printf '%s needs a build with pkg-config and XCB development files.\n' "$desktop" >&2
                exit 1
            fi
            ;;
    esac
    # Do not inherit the calling desktop's display sockets, authorization, bus,
    # Qt overrides, or session manager. Weston overrides permit local test installs.
    run_env=("PATH=$PATH" LC_ALL=C.UTF-8)
    for var in LD_LIBRARY_PATH WESTON_MODULE_MAP WESTON_DATA_DIR QUICKCALC_WESTON_LIBEXEC; do
        if [[ -v "$var" ]]; then run_env+=("$var=${!var}"); fi
    done
    env -i "${run_env[@]}" timeout --kill-after=5s 75s bash "$root/tests/gui/desktop_presentation.sh" "$desktop" "$scratch" "$app" &
    driver=$!
    stop_desktop_driver() {
        trap '' HUP INT TERM
        kill -TERM "$driver" 2>/dev/null || true
        wait "$driver" || true
        exit 1
    }
    trap stop_desktop_driver HUP INT TERM
    wait "$driver"
    trap - HUP INT TERM
    exit 0
fi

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
