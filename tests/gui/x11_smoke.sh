#!/usr/bin/env bash
# Internal driver: run only on the private Xvfb server created by scripts/check.sh.
set -euo pipefail

fail() {
    printf 'X11 smoke: %s\n' "$*" >&2
    exit 1
}

app=${1:?expected a path to quickcalc}
app_pid=''
cleanup() {
    if [[ -n "$app_pid" ]]; then
        kill "$app_pid" 2>/dev/null || true
        wait "$app_pid" 2>/dev/null || true
    fi
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM

read -r screen_width screen_height <<< "$(xdotool getdisplaygeometry)"
[[ "$screen_width $screen_height" == '1024 768' ]] || fail 'expected the private 1024×768 server'
# Deliberately start the pointer away from the center.
xdotool mousemove --sync 45 61

unset QT_SCREEN_SCALE_FACTORS QT_FONT_DPI QT_DEVICE_PIXEL_RATIO QT_USE_PHYSICAL_DPI QT_QPA_PLATFORMTHEME
QT_QPA_PLATFORM=xcb QT_SCALE_FACTOR=1 "$app" &
app_pid=$!
window=''
for ((i = 0; i < 50; ++i)); do
    if window=$(xdotool search --all --onlyvisible --pid "$app_pid" --name '^QuickCalc$' 2>/dev/null); then
        break
    fi
    kill -0 "$app_pid" 2>/dev/null || fail 'app exited before showing a window (check the Qt xcb plugin)'
    sleep 0.1
done
[[ "$window" =~ ^[0-9]+$ ]] || fail 'expected one visible QuickCalc window'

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

# No panels/WM on the private server: available geometry is the entire root screen.
expected_x=$(((screen_width - width) / 2))
expected_y=$(((screen_height - height) / 2))
(( x >= expected_x - 1 && x <= expected_x + 1 && y >= expected_y - 1 && y <= expected_y + 1 )) \
    || fail "window at ($x, $y), expected ($expected_x, $expected_y) on ${screen_width}×${screen_height}"
printf 'X11 smoke: mapped %s×%s window at (%s, %s), centered in %s×%s.\n' \
    "$width" "$height" "$x" "$y" "$screen_width" "$screen_height"

xdotool windowfocus --sync "$window"
click() {
    xdotool mousemove --window "$window" "$1" "$2" click 1
}

click_key() {
    local row=$1 column=$2
    # Four columns, five 46 px rows with 8 px gaps and a 14 px bottom margin.
    click "$(((2 * column + 1) * width / 8))" "$((height - 14 - (4 - row) * 54 - 23))"
}

expect_display() {
    local expected=$1 actual='' i
    # Read the displayed text using the real read-only field's normal copy shortcut.
    click "$((width / 2))" 46
    for ((i = 0; i < 15; ++i)); do
        xdotool key --clearmodifiers ctrl+a ctrl+c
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

expect_display 0
click_key 1 0 # 7
click_key 2 3 # +
click_key 1 1 # 8
click_key 3 3 # =
expect_display 15
xdotool key --clearmodifiers Delete 7 period 5 asterisk 3 Return
expect_display 22.5
xdotool key --clearmodifiers Delete 9 slash 0 KP_Enter
expect_display '<error>'
xdotool key --clearmodifiers c
expect_display 0
xdotool key --clearmodifiers 8 3 BackSpace minus 2 KP_Enter
expect_display 6

click_key 0 0 # Focus AC before dismissal.
xdotool key --clearmodifiers Escape
for ((i = 0; i < 50; ++i)); do
    if ! kill -0 "$app_pid" 2>/dev/null; then
        wait "$app_pid" || fail 'app did not exit cleanly'
        app_pid=''
        printf 'X11 smoke: mouse and keyboard arithmetic, error recovery, and Escape passed.\n'
        exit 0
    fi
    sleep 0.1
done
fail 'app did not exit after Escape'
