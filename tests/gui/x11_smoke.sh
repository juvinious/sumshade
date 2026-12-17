#!/usr/bin/env bash
# Internal driver and shared helpers for the private Xvfb server in scripts/check.sh.
set -euo pipefail

fail() {
    printf '%s: %s\n' "$test_name" "$*" >&2
    exit 1
}

cleanup() {
    if [[ -n "$app_pid" ]]; then
        kill -KILL "$app_pid" 2>/dev/null || true
        wait "$app_pid" 2>/dev/null || true
    fi
    rm -rf -- "$scratch"
}

init_x11() {
    test_name=$1
    app=$2
    app_pid=''
    scratch=$(mktemp -d "${TMPDIR:-/tmp}/sumshade-x11.XXXXXX")
    trap cleanup EXIT
    trap 'exit 1' HUP INT TERM

    export XDG_CONFIG_HOME="$scratch/config" XDG_CONFIG_DIRS="$scratch/config"
    export XDG_DATA_HOME="$scratch/data" XDG_CACHE_HOME="$scratch/cache"
    mkdir "$scratch/home" "$XDG_CONFIG_HOME" "$XDG_DATA_HOME" "$XDG_CACHE_HOME"
    read -r screen_width screen_height <<< "$(xdotool getdisplaygeometry)"
    [[ "$screen_width $screen_height" == '1024 768' ]] || fail 'expected the private 1024×768 server'
    # Deliberately start the pointer away from the center.
    xdotool mousemove --sync 45 61

    unset QT_SCREEN_SCALE_FACTORS QT_FONT_DPI QT_DEVICE_PIXEL_RATIO QT_USE_PHYSICAL_DPI
    unset QT_QPA_PLATFORMTHEME QT_STYLE_OVERRIDE
    unset XDG_CURRENT_DESKTOP XDG_SESSION_DESKTOP DESKTOP_SESSION
}

start_app() {
    local state_home=$1 geometry name value i
    HOME="$scratch/home" XDG_STATE_HOME="$state_home" QT_QPA_PLATFORM=xcb QT_SCALE_FACTOR=1 "$app" &
    app_pid=$!
    window=''
    for ((i = 0; i < 50; ++i)); do
        if window=$(xdotool search --all --onlyvisible --pid "$app_pid" --name '^Sumshade$' 2>/dev/null) &&
            [[ "$window" =~ ^[0-9]+$ ]]; then
            break
        fi
        kill -0 "$app_pid" 2>/dev/null || fail 'app exited before showing a window (check the Qt xcb plugin)'
        sleep 0.1
    done
    [[ "$window" =~ ^[0-9]+$ ]] || fail 'expected one visible Sumshade window for the launched process'

    geometry=$(xdotool getwindowgeometry --shell "$window")
    x='' y='' width='' height=''
    while IFS='=' read -r name value; do
        case "$name" in
            X) x=$value ;;
            Y) y=$value ;;
            WIDTH) width=$value ;;
            HEIGHT) height=$value ;;
        esac
    done <<< "$geometry"
    [[ "$x" =~ ^-?[0-9]+$ && "$y" =~ ^-?[0-9]+$ && "$width" =~ ^[0-9]+$ && "$height" =~ ^[0-9]+$ ]] \
        || fail "could not read window geometry: $geometry"
    (( width < screen_width && height < screen_height )) || fail 'expected a compact fallback window'
    xdotool windowfocus --sync "$window"
}

click() {
    xdotool mousemove --window "$window" "$1" "$2" click 1
}

click_key() {
    local row=$1 column=$2
    # Four columns, five 46 px rows with 8 px gaps and a 14 px bottom margin.
    click "$(((2 * column + 1) * width / 8))" "$((height - 14 - (4 - row) * 54 - 23))"
}

press() {
    xdotool key --clearmodifiers "$@"
}

expect_display() {
    local expected=$1 actual='' i
    # Read the app's displayed text through the read-only field's normal copy shortcut.
    click "$((width / 2))" 74
    for ((i = 0; i < 15; ++i)); do
        press ctrl+a ctrl+c
        if actual=$(timeout 1s xclip -selection clipboard -out 2>/dev/null); then
            if [[ "$actual" == "$expected" ]]; then
                return
            fi
            if [[ "$expected" == '<error>' && "${actual,,}" =~ error|zero ]]; then
                return
            fi
        fi
        sleep 0.1
    done
    fail "expected display '$expected', got '$actual'"
}

wait_for_exit() {
    local i
    for ((i = 0; i < 50; ++i)); do
        if ! kill -0 "$app_pid" 2>/dev/null; then
            wait "$app_pid" || fail 'app did not exit cleanly'
            app_pid=''
            return
        fi
        sleep 0.1
    done
    fail 'app did not exit after dismissal'
}

run_smoke() {
    init_x11 'X11 smoke' "${1:?expected a path to sumshade}"
    start_app "$scratch/state"

    # No panels/WM on the private server: available geometry is the entire root screen.
    local expected_x=$(((screen_width - width) / 2)) expected_y=$(((screen_height - height) / 2))
    (( x >= expected_x - 1 && x <= expected_x + 1 && y >= expected_y - 1 && y <= expected_y + 1 )) \
        || fail "window at ($x, $y), expected ($expected_x, $expected_y) on ${screen_width}×${screen_height}"
    printf 'X11 smoke: mapped %s×%s window at (%s, %s), centered in %s×%s.\n' \
        "$width" "$height" "$x" "$y" "$screen_width" "$screen_height"

    # The former close-button position is part of the inert title row.
    click "$((width - 26))" 26
    expect_display 0
    click_key 3 1 # 2
    click_key 2 3 # +
    expect_display '2+'
    click_key 3 2 # 3
    expect_display '2+3'
    click_key 3 3 # =
    expect_display 5

    press Delete 2 plus
    expect_display '2+'
    press 3
    expect_display '2+3'
    press Return
    expect_display 5
    press Delete 7 period 5 asterisk
    expect_display '7.5*'
    press 3
    expect_display '7.5*3'
    press equal
    expect_display 22.5
    press Delete 9 slash 0
    expect_display '9/0'
    press KP_Enter
    expect_display '<error>'
    press c
    expect_display 0
    press 8 3 BackSpace minus 2
    expect_display '8-2'
    press KP_Enter
    expect_display 6
    press plus 1 2
    click_key 0 1 # ⌫ removes only the final character.
    expect_display '6+1'
    press Clear # X11 keysym for hardware Clear, not Backspace or Delete.
    expect_display 0

    click_key 0 0 # Focus AC before dismissal.
    press Escape
    wait_for_exit
    printf 'X11 smoke: live keypad and keyboard input, error recovery, and Escape without a close control passed.\n'
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    run_smoke "$@"
fi
