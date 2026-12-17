#!/usr/bin/env bash
# Internal driver: XTEST input goes only to the cookie-authenticated Xvfb we start.
set -Eeuo pipefail

scratch=${1:?expected private scratch directory}/desktop
app=${2:?expected production executable}
mkdir -m 700 "$scratch"
cd "$scratch"

unset DISPLAY XAUTHORITY WAYLAND_DISPLAY WAYLAND_SOCKET SESSION_MANAGER
export HOME="$scratch/home" TMPDIR="$scratch/tmp" XDG_RUNTIME_DIR="$scratch/runtime"
export XDG_CONFIG_HOME="$scratch/config" XDG_CONFIG_DIRS="$scratch/config"
export XDG_DATA_HOME="$scratch/data" XDG_CACHE_HOME="$scratch/cache" XDG_STATE_HOME="$scratch/state"
export DBUS_SESSION_BUS_ADDRESS=disabled: QT_SCALE_FACTOR=1 QT_QPA_PLATFORMTHEME=none
mkdir -m 700 home tmp runtime config data cache state

children=()
cleanup() {
    local status=$? i pid attempt log
    trap - EXIT
    trap '' HUP INT TERM
    for ((i = ${#children[@]} - 1; i >= 0; --i)); do
        pid=${children[i]}
        kill -TERM "$pid" 2>/dev/null || true
        for ((attempt = 0; attempt < 5; ++attempt)); do
            if ! kill -0 "$pid" 2>/dev/null; then break; fi
            sleep 0.1
        done
        kill -KILL "$pid" 2>/dev/null || true
        wait "$pid" 2>/dev/null || true
    done
    if (( status != 0 )); then
        for log in ./*.log; do
            if [[ -f $log ]]; then printf '\n--- %s ---\n' "$log" >&2; tail -20 "$log" >&2; fi
        done
    fi
    exit "$status"
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM
trap 'printf "tray desktop: failed at line %s\n" "$LINENO" >&2' ERR

fail() { printf 'tray desktop: %s\n' "$*" >&2; exit 1; }
await() {
    local why=$1 i
    shift
    for ((i = 0; i < 50; ++i)); do
        if "$@"; then return; fi
        sleep 0.1
    done
    fail "$why"
}

# -displayfd allocates a new display, rather than choosing a guessed number or
# falling back to an existing one. Seed its cookie before it starts listening.
export XAUTHORITY="$scratch/xauth"
touch "$XAUTHORITY"
cookie=$(mcookie)
xauth add :65535 MIT-MAGIC-COOKIE-1 "$cookie"
Xvfb -screen 0 1024x768x24 -dpi 96 -nolisten tcp -noreset -auth "$XAUTHORITY" -displayfd 3 \
    > xvfb.log 2>&1 3> display &
children+=("$!")
await 'Xvfb did not allocate a private display' test -s display
number=$(<display)
[[ $number =~ ^[0-9]+$ ]] || fail "invalid Xvfb display number: $number"
export DISPLAY=":$number"
xauth add "$DISPLAY" MIT-MAGIC-COOKIE-1 "$cookie"
xwininfo -root >/dev/null

# Use the real host, not a test selection owner or a synthetic Qt activation.
# No WM/compositor is started, so this desktop only exercises the compact mode.
stalonetray -c /dev/null --geometry 1x1+20+20 --icon-size 32 > stalonetray.log 2>&1 &
children+=("$!")
tray_owner() {
    local owner
    owner=$(python3 - <<'PY'
import ctypes as c
import sys

x = c.CDLL('libX11.so.6')
x.XOpenDisplay.argtypes, x.XOpenDisplay.restype = [c.c_char_p], c.c_void_p
x.XInternAtom.argtypes, x.XInternAtom.restype = [c.c_void_p, c.c_char_p, c.c_int], c.c_ulong
x.XGetSelectionOwner.argtypes, x.XGetSelectionOwner.restype = [c.c_void_p, c.c_ulong], c.c_ulong
display = x.XOpenDisplay(None)
if not display:
    sys.exit(1)
atom = x.XInternAtom(display, b'_NET_SYSTEM_TRAY_S0', 1)
print(hex(x.XGetSelectionOwner(display, atom)) if atom else '0x0')
PY
    ) && [[ $owner != 0x0 ]] &&
        xprop -id "$owner" WM_CLASS 2>/dev/null | grep -q '"stalonetray", "stalonetray"' || return 1
    tray=$owner
}
await 'stalonetray did not claim the X11 tray selection' tray_owner
printf 'stalonetray owns the tray selection on private Xvfb (%s).\n' "$DISPLAY"

# With no WM, calculator and dialog windows are direct children of the root;
# the reparented icon is not, even if Qt gives it the same title or PID.
visible() {
    found=$(xdotool search --maxdepth 1 --onlyvisible "$@" 2>/dev/null) && [[ $found =~ ^[0-9]+$ ]]
}
viewable() { xwininfo -id "$1" 2>/dev/null | grep -q 'Map State: IsViewable'; }

# This ordinary X window overlaps the calculator and can obscure it without a WM.
xev -name 'Tray raise sentinel' -geometry 180x120+420+300 -event button > sentinel.log 2>&1 &
children+=("$!")
await 'overlapping sentinel did not map' visible --name '^Tray raise sentinel$'
sentinel=$found

"$app" -platform xcb > sumshade.log 2>&1 &
app_pid=$!
children+=("$app_pid")
calculator_visible() { visible --all --pid "$app_pid" --name '^Sumshade$'; }
calculator_hidden() {
    ! xdotool search --maxdepth 1 --onlyvisible --all --pid "$app_pid" --name '^Sumshade$' >/dev/null 2>&1
}
await 'ordinary startup did not display one calculator (check Qt xcb plugin)' calculator_visible
calculator=$found

icon_docked() {
    local tree id
    tree=$(xwininfo -id "$tray" -tree) || return 1
    while read -r id; do
        if xprop -id "$id" _XEMBED_INFO 2>/dev/null | grep -q '^_XEMBED_INFO.*=' && viewable "$id"; then
            icon=$id
            return 0
        fi
    done < <(awk '$1 ~ /^0x[0-9a-f]+$/ { print $1 }' <<< "$tree")
    return 1
}
await 'no visible XEmbed icon docked inside stalonetray' icon_docked

size() { xwininfo -id "$1" | awk '/ Width:/ {w=$NF} / Height:/ {h=$NF} END {if (w && h) print w,h; else exit 1}'; }
center_click() {
    local w h
    read -r w h <<< "$(size "$1")"
    xdotool mousemove --window "$1" "$((w/2))" "$((h/2))" click "$2"
}
above() {
    local top bottom
    printf -v top '0x%x' "$1"
    printf -v bottom '0x%x' "$2"
    xwininfo -root -children | awk -v top="$top" -v bottom="$bottom" \
        '$1 == top { seen = 1 } $1 == bottom { found = seen; exit } END { exit !found }'
}

xdotool windowraise "$sentinel"
await 'sentinel could not cover the calculator' above "$sentinel" "$calculator"
center_click "$icon" 1
await 'single-click on a visible calculator did not raise it over the sentinel' above "$calculator" "$sentinel"
calculator_visible && [[ $found == "$calculator" ]] || fail 'single-click did not raise the existing calculator'

# Use the visible display's ordinary copy shortcut, not the session JSON to
# infer what is on screen. No windowactivate/windowraise is used after clicking
# the tray icon. Set X input focus for typing only after observing map/stacking;
# this bare server does not exercise desktop focus policy.
focus_display() {
    local w h
    read -r w h <<< "$(size "$calculator")"
    (( w < 1024 && h < 768 )) || fail 'expected the compact calculator on uncomposited Xvfb'
    xdotool windowfocus "$calculator" mousemove --window "$calculator" "$((w/2))" 74 click 1
}
copy_is() {
    local text
    xdotool key ctrl+a ctrl+c || return 1
    text=$(timeout 1s xclip -selection clipboard -out 2>/dev/null) && [[ $text == "$1" ]]
}
focus_display
xdotool key 7 plus 8 period
await 'calculator did not display the pending expression 7+8.' copy_is '7+8.'
xdotool key Escape
await 'Escape did not hide the calculator' calculator_hidden
app_stopped() { ! kill -0 "$app_pid" 2>/dev/null; }
if app_stopped; then fail 'Escape exited despite the real tray host'; fi
center_click "$icon" 1
await 'single-click did not reopen one calculator from the tray' calculator_visible
calculator=$found
focus_display
await 'reopened calculator lost the pending expression' copy_is '7+8.'
xdotool key 5
await 'reopened calculator did not continue the same expression' copy_is '7+8.5'
xdotool key Return
await 'reopened calculator did not evaluate to 15.5' copy_is '15.5'
printf 'X11 tray: visible startup, single-click raise, Escape hide, and single-click reopen with live arithmetic passed.\n'

menu_visible() {
    local id
    for id in $(xdotool search --maxdepth 1 --onlyvisible --pid "$app_pid" 2>/dev/null); do
        if xprop -id "$id" _NET_WM_WINDOW_TYPE 2>/dev/null | grep -q '_NET_WM_WINDOW_TYPE_POPUP_MENU'; then
            menu=$id
            return 0
        fi
    done
    return 1
}
menu_action() {
    local row=$1 w h
    center_click "$icon" 3
    await 'right-click on the docked icon did not open a context menu' menu_visible
    # Click the center of one of the three action rows. Derive the coordinates
    # from the visible Qt popup, independent of its position on the screen.
    read -r w h <<< "$(size "$menu")"
    xdotool mousemove --window "$menu" "$((w/2))" "$(((2*row+1)*h/6))" click 1
}
check_dialog() {
    local title=$1 name=$2
    await "$name dialog did not appear" visible --all --pid "$app_pid" --name "$title"
    # A bare X server has no WM to assign focus to this dialog. Use Escape as
    # ordinary keyboard input once it is focused, not a close-window message.
    xdotool windowfocus "$found" key Escape
    await "$name dialog did not close" dialog_hidden "$title"
    kill -0 "$app_pid" 2>/dev/null || fail "$name dialog dismissal exited the app"
}
dialog_hidden() {
    ! xdotool search --maxdepth 1 --onlyvisible --all --pid "$app_pid" --name "$1" >/dev/null 2>&1
}
menu_action 0
check_dialog '[Aa]bout' About
# Check durable state as well as the GUI; only the app uses these private trees.
cp -R state state.before
cp -R config config.before
menu_action 1
check_dialog '[Cc]onfiguration' Configuration
diff -r state.before state
diff -r config.before config
await 'calculator was not visible after the menu dialogs' calculator_visible
calculator=$found
focus_display
await 'configuration changed the result' copy_is 15.5

xdotool key Escape
await 'Escape did not hide the calculator before Quit' calculator_hidden
if app_stopped; then fail 'Escape exited before the Quit action'; fi
menu_action 2
await 'Quit did not exit the app' app_stopped
wait "$app_pid" || fail 'Quit did not exit cleanly'
unset 'children[-1]'
if viewable "$icon"; then fail 'the tray icon remained visible after Quit'; fi
printf 'X11 tray: right-click menu, About and Configuration dialogs, unchanged state, and Quit from the tray after Escape passed.\n'
