#!/usr/bin/env bash
# Internal driver: XTEST input goes only to the cookie-authenticated Xvfb we start.
set -Eeuo pipefail

scratch=${1:?expected private scratch directory}/desktop
app=${2:?expected production executable}
registry=${3:?expected AT-SPI registry executable}
umask 077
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
if XAUTHORITY=/dev/null xwininfo -root >/dev/null 2>&1; then
    fail 'private Xvfb accepted an unauthenticated connection'
fi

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

# Read submenu labels, row bounds, and check state via Qt's accessibility
# bridge; all interaction still uses XTEST. This bus has no service activation.
# Leave the regular session bus disabled so Qt uses the XEmbed tray.
cat > a11y.conf <<'XML'
<busconfig>
  <listen>unix:path=a11y.sock</listen>
  <auth>EXTERNAL</auth>
  <policy context="default">
    <allow send_destination="*"/>
    <allow receive_sender="*"/>
    <allow own="*"/>
  </policy>
</busconfig>
XML
# A relative socket name also works when the worktree path exceeds sun_path.
dbus-daemon --config-file=a11y.conf --nofork --print-address > a11y.address 2> a11y.log &
children+=("$!")
await 'private accessibility bus did not start' test -s a11y.address
export AT_SPI_BUS_ADDRESS="$(<a11y.address)" QT_LINUX_ACCESSIBILITY_ALWAYS_ON=1
DBUS_SESSION_BUS_ADDRESS="$AT_SPI_BUS_ADDRESS" "$registry" > registry.log 2>&1 &
children+=("$!")
registry_ready() {
    dbus-send --bus="$AT_SPI_BUS_ADDRESS" --print-reply=literal --reply-timeout=300 \
        --dest=org.freedesktop.DBus /org/freedesktop/DBus org.freedesktop.DBus.NameHasOwner \
        string:org.a11y.atspi.Registry | grep -q 'boolean true'
}
await 'AT-SPI registry did not connect to the private bus' registry_ready
python3 - > menu-observer.log 2>&1 <<'PY' &
from pathlib import Path

import gi

gi.require_version('Atspi', '2.0')
from gi.repository import Atspi


def record_submenu(event):
    popup = event.source
    if not event.detail1 or popup.get_role() != Atspi.Role.POPUP_MENU:
        return
    parent = popup.get_parent()
    name = parent.get_name() if parent else None
    if name not in ('History', 'Configuration'):
        return

    # The top-level popup isn't part of the calculator's accessible widget
    # tree. Read each submenu as it is shown, with fresh rows and check state.
    popup.get_application().set_cache_mask(Atspi.Cache.NONE)
    rows = []
    for index in range(popup.get_child_count()):
        row = popup.get_child_at_index(index)
        rect = row.get_extents(Atspi.CoordType.SCREEN)
        fields = [str(rect.x + rect.width // 2), str(rect.y + rect.height // 2), row.get_name()]
        if name == 'Configuration':
            if rect.width <= 0 or rect.height <= 0:
                raise RuntimeError(f'{row.get_name()!r} has no clickable bounds')
            states = row.get_state_set()
            fields.append('checked' if states.contains(Atspi.StateType.CHECKED) else 'unchecked')
        rows.append('\t'.join(fields) + '\n')
    target = Path(f'{name.lower()}.rows')
    temporary = target.with_suffix('.rows.tmp')
    temporary.write_text(''.join(rows), encoding='utf-8')
    temporary.replace(target)


listener = Atspi.EventListener.new(record_submenu)
if not listener.register('object:state-changed:showing'):
    raise SystemExit('could not subscribe to popup events')
Path('observer.ready').touch()
Atspi.event_main()
PY
children+=("$!")
await 'submenu observer did not start' test -f observer.ready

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

calculator_visible() { visible --all --pid "$app_pid" --name '^Sumshade$'; }
calculator_hidden() {
    ! xdotool search --maxdepth 1 --onlyvisible --all --pid "$app_pid" --name '^Sumshade$' >/dev/null 2>&1
}
app_stopped() { ! kill -0 "$app_pid" 2>/dev/null; }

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
start_app() {
    "$app" -platform xcb > "$1" 2>&1 &
    app_pid=$!
    children+=("$app_pid")
    await 'ordinary startup did not display one calculator (check Qt xcb plugin)' calculator_visible
    calculator=$found
    await 'no visible XEmbed icon docked inside stalonetray' icon_docked
}
# This is a version-1 result-only session, not a replacement History provider.
# Later pairs must come from ordinary input in this same process.
legacy=-42.125
mkdir -m 700 state/sumshade
cat > state/sumshade/session.json <<JSON
{"version":1,"calculator":{"state":"value","pending":"none","display":"0","value":"0"},"recentResults":["$legacy"]}
JSON
start_app sumshade.log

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
clipboard_is() {
    # Compare bytes, including any unexpected trailing newlines.
    timeout 1s xclip -selection clipboard -out > clipboard.actual 2>/dev/null &&
        cmp -s clipboard.actual <(printf '%s' "$1")
}
copy_is() {
    xdotool key ctrl+a ctrl+c && clipboard_is "$1"
}
hide_calculator() {
    xdotool key Escape
    await 'Escape did not hide the calculator' calculator_hidden
    if app_stopped; then fail 'Escape exited despite the real tray host'; fi
}
reopen_calculator() {
    center_click "$icon" 1
    await 'single-click did not reopen one calculator from the tray' calculator_visible
    calculator=$found
    focus_display
}
focus_display
# A session predating the preference should still have its legacy result after
# a default reset. The History checks below must find it alongside live pairs.
xdotool key 1 plus 2
await 'legacy session did not accept a pending expression' copy_is '1+2'
xdotool key Delete
await 'Delete did not reset the calculation in the legacy session' copy_is 0
xdotool key 7 plus 8 period
await 'calculator did not display the pending expression 7+8.' copy_is '7+8.'
hide_calculator
reopen_calculator
await 'reopened calculator lost the pending expression' copy_is '7+8.'
xdotool key 5
await 'reopened calculator did not continue the same expression' copy_is '7+8.5'
xdotool key Return
await 'reopened calculator did not evaluate to 15.5' copy_is '15.5'
printf 'X11 tray: visible startup, single-click raise, Escape hide, and single-click reopen with live arithmetic passed.\n'

popup_visible() {
    local exclude=${1-} ids id
    ids=$(xdotool search --maxdepth 1 --onlyvisible --pid "$app_pid" 2>/dev/null) || return 1
    for id in $ids; do
        if [[ $id != "$exclude" ]] &&
            xprop -id "$id" _NET_WM_WINDOW_TYPE 2>/dev/null | grep -q '_NET_WM_WINDOW_TYPE_POPUP_MENU'; then
            popup=$id
            return 0
        fi
    done
    return 1
}
menus_closed() { ! popup_visible; }
open_menu() {
    if ! menus_closed; then fail 'a popup was still open before right-click'; fi
    center_click "$icon" 3
    await 'right-click on the docked icon did not open a context menu' popup_visible
    menu=$popup
    # Move off the icon so successive right clicks are not treated as a double click.
    xdotool mousemove 100 700
}
open_history() {
    rm -f history.rows
    open_menu
    # The third action is History. Qt skips the separator when navigating.
    # Right opens the submenu and selects its first enabled item, if any.
    xdotool key Down Down Down Right
    await 'History did not open a submenu' popup_visible "$menu"
    submenu=$popup
    await 'History popup rows were not observed' test -s history.rows
}

clipboard_seed='clipboard before tray action'
seed_clipboard() {
    printf '%s' "$clipboard_seed" > clipboard.seed
    xclip -selection clipboard -in -quiet clipboard.seed > clipboard-owner.log 2>&1 &
    clipboard_owner=$!
    children+=("$clipboard_owner")
    await 'could not seed the private clipboard' clipboard_is "$clipboard_seed"
}
release_clipboard_seed() {
    # The seed owner exits on ownership loss; stop it explicitly if still alive.
    kill -TERM "$clipboard_owner" 2>/dev/null || true
    wait "$clipboard_owner" 2>/dev/null || true
    unset 'children[-1]'
}
check_history_labels() {
    open_history
    diff -u --label expected --label 'History labels' <(printf '%s\n' "$@") <(cut -f3 history.rows) ||
        fail 'History did not show the expected labels in newest-first order'
    xdotool mousemove 100 700 click 1
    await 'History did not dismiss after inspecting labels' menus_closed
}
copy_history() {
    local row=$1 expected=$2 control=${3-keyboard} i x y
    local hidden=false covered=false
    local -a keys=()
    if calculator_hidden; then
        hidden=true
    elif above "$sentinel" "$calculator"; then
        covered=true
    fi
    seed_clipboard  # A stale display copy must not satisfy this assertion.
    open_history
    if [[ $control == keyboard ]]; then
        for ((i = 0; i < row; ++i)); do keys+=(Down); done
        xdotool key "${keys[@]}" Return
    else
        IFS=$'\t' read -r x y _ < <(sed -n "$((row + 1))p" history.rows) ||
            fail "History did not have row $row"
        xdotool mousemove "$x" "$y" click "$control"
    fi
    await 'selecting a History item did not close the menus' menus_closed
    await "History row $row ($control) did not copy exactly '$expected'" clipboard_is "$expected"
    if "$hidden"; then
        calculator_hidden || fail 'copying tray history opened the calculator'
    else
        calculator_visible && [[ $found == "$calculator" ]] || fail 'copying tray history hid or replaced the calculator'
        if "$covered"; then
            above "$sentinel" "$calculator" || fail 'copying tray history raised the calculator'
        fi
    fi
    release_clipboard_seed
}
check_history() {
    local i
    local -a results=("$@")
    for i in "${!results[@]}"; do copy_history "$i" "${results[i]}"; done
    # Moving past the last item must wrap, not expose an older selectable result.
    copy_history "${#results[@]}" "${results[0]}"
}
check_empty_history() {
    local after=$1
    seed_clipboard
    open_history
    diff -u --label expected --label 'History labels' <(printf '%s\n' 'No recent results') <(cut -f3 history.rows) ||
        fail "History was not empty after $after"
    center_click "$submenu" 1
    viewable "$submenu" || fail "History was selectable after $after"
    clipboard_is "$clipboard_seed" || fail "empty History changed the clipboard after $after"
    xdotool mousemove 100 700 click 1  # Dismiss the popups without touching the calculator.
    await 'empty History did not dismiss' menus_closed
    release_clipboard_seed
}
close_dialog() {
    local title=$1
    # A bare X server has no WM to assign focus to this dialog. Use Escape as
    # ordinary keyboard input once it is focused, not a close-window message.
    xdotool windowfocus "$dialog" key Escape
    await "$title dialog did not close" dialog_hidden "$title"
    if app_stopped; then fail "$title dialog dismissal exited the app"; fi
}
dialog_hidden() {
    ! xdotool search --maxdepth 1 --onlyvisible --all --pid "$app_pid" --name "$1" >/dev/null 2>&1
}
open_configuration() {
    local expected=$1 label actual
    rm -f configuration.rows
    open_menu
    # Configuration is a submenu with a checkable QAction, not a dialog.
    xdotool key Down Down Right
    await 'Configuration did not open a submenu' popup_visible "$menu"
    await 'Configuration checkbox was not observed' test -s configuration.rows
    IFS=$'\t' read -r checkbox_x checkbox_y label actual < configuration.rows
    [[ $label == 'Also clear saved history with AC / Delete' ]] || fail "unexpected Configuration item: $label"
    [[ $actual == "$expected" ]] || fail "Configuration checkbox is $actual, expected $expected"
}
check_reset_checkbox() {
    open_configuration "$1"
    xdotool mousemove 100 700 click 1
    await 'Configuration did not dismiss after inspecting the checkbox' menus_closed
}
toggle_reset_checkbox() {
    open_configuration "$1"
    xdotool mousemove "$checkbox_x" "$checkbox_y" click 1
    await 'selecting the Configuration checkbox did not close the menus' menus_closed
    check_reset_checkbox "$2"  # Observe the new state in a fresh popup.
}

open_menu
xdotool key Down Return
await 'About dialog did not appear' visible --all --pid "$app_pid" --name '[Aa]bout'
dialog=$found
close_dialog '[Aa]bout'
check_reset_checkbox unchecked
await 'calculator was not visible after checking the tray menus' calculator_visible
calculator=$found
focus_display
await 'opening Configuration changed the result' copy_is 15.5

printf 'X11 tray: About dialog, Configuration submenu, legacy default off, and unchanged calculation passed.\n'

quit_from_tray() {
    focus_display
    hide_calculator
    open_menu
    xdotool key Up Return  # Quit is the last action, below the separator.
    await 'Quit did not exit the app' app_stopped
    wait "$app_pid" || fail 'Quit did not exit cleanly'
    unset 'children[-1]'
    if viewable "$icon"; then fail 'the tray icon remained visible after Quit'; fi
}

# Copying when visible must not raise the calculator over another window.
xdotool windowraise "$sentinel"
await 'sentinel could not cover the calculator before tray copy' above "$sentinel" "$calculator"
check_history 15.5 "$legacy"
for button in 1 3; do
    copy_history 1 "$legacy" "$button"
    focus_display
    await 'copying a legacy row changed the displayed result' copy_is 15.5
done
printf 'X11 tray: both mouse buttons copied the persisted legacy result without raising the calculator.\n'
center_click "$icon" 1
await 'single-click did not raise the calculator after tray copy' above "$calculator" "$sentinel"
focus_display
# Seven distinct live completions including 15.5 above. Keep decimal and
# negative results in the latest five so clipboard text is not just digits.
xdotool key minus 2 0 Return asterisk 2 Return plus 1 0 Return slash 4 Return plus 2 Return
await 'calculator did not reach the sixth result' copy_is 2.25
copy_history 0 2.25
focus_display
long_expression='1234567890.125-1234567883.375'
xdotool type -- "$long_expression"
await 'calculator did not retain the whole long expression' copy_is "$long_expression"
xdotool key Return
await 'calculator did not evaluate the long expression to 6.75' copy_is 6.75
# It must already be first, before any further input or hiding/reopening.
copy_history 0 6.75 1
focus_display

# The same running process must now expose the new result first and drop the
# old -4.5 entry. Check the on-screen preview independently of either copy.
xdotool key minus 8 period
pending='6.75-8.'
await 'calculator did not display the next pending expression' copy_is "$pending"
hide_calculator
check_history 6.75 2.25 0.25 1 -9
copy_history 0 6.75 1
reopen_calculator
await 'left-click copy changed the hidden pending expression' copy_is "$pending"
printf 'X11 tray: immediate newest-first results, five-row limit, and hidden left-click copy passed.\n'
hide_calculator
check_history_labels '1234567890… = 6.75' '0.25+2 = 2.25' '1/4 = 0.25' '-9+10 = 1' '-4.5*2 = -9'
copy_history 0 "$long_expression = 6.75" 3
reopen_calculator
await 'right-click copy changed the hidden pending expression' copy_is "$pending"

xdotool windowraise "$sentinel"
await 'sentinel could not cover the calculator before pair copies' above "$sentinel" "$calculator"
copy_history 0 6.75 1
focus_display
await 'left-click copy changed the visible pending expression' copy_is "$pending"
copy_history 0 "$long_expression = 6.75" 3
focus_display
await 'right-click copy changed the visible pending expression' copy_is "$pending"
xdotool key 2 5 Return
await 'calculator did not finish the unchanged expression' copy_is -1.5
printf 'X11 tray: live newest-five labels, short preview, full equation and exact result copies, and unchanged calculator passed.\n'

# The result just completed must be present even though the app has not been
# restarted and a division-by-zero error is now on the display.
xdotool key slash 0 Return
await 'division by zero did not display an error' copy_is Error
latest=(-1.5 6.75 2.25 0.25 1)
check_history "${latest[@]}"
focus_display
await 'tray copy changed the error display' copy_is Error
quit_from_tray

start_app restarted.log
check_history "${latest[@]}"
await 'calculator was not visible after checking restored history' calculator_visible
focus_display
await 'restart did not restore the error display' copy_is Error
printf 'X11 tray: live history, error exclusion, and restart restore passed.\n'
quit_from_tray

click_top_key() {
    local column=$1 width height
    read -r width height <<< "$(size "$calculator")"
    # AC and ⌫ are the first two cells (46px rows, 8px gaps, 14px bottom margin).
    xdotool mousemove --window "$calculator" "$(((2 * column + 1) * width / 8))" \
        "$((height - 14 - 4*54 - 23))" click 1
}
check_character_deletion() {
    focus_display
    xdotool key 1 plus 2 3 4
    await 'expected a pending expression before character deletion' copy_is '1+234'
    xdotool key BackSpace
    await 'Backspace did not remove only the last character' copy_is '1+23'
    check_history_labels "$@"
    click_top_key 1 # ⌫
    focus_display
    await '⌫ did not remove only the last character' copy_is '1+2'
    check_history_labels "$@"
    focus_display
}

# Start the reset scenario with no session or setting, independent of legacy
# migration above. Reuse these same private directories for every relaunch.
export XDG_STATE_HOME="$scratch/reset-state" XDG_CONFIG_HOME="$scratch/reset-config"
mkdir -m 700 "$XDG_STATE_HOME" "$XDG_CONFIG_HOME"
start_app reset-default.log
check_reset_checkbox unchecked
focus_display
xdotool key 7 plus 5 Return
await 'calculator did not complete 7+5 in the fresh session' copy_is 12
xdotool key asterisk 2 Return
await 'calculator did not complete 12*2 in the fresh session' copy_is 24
reset_history=('12*2 = 24' '7+5 = 12')
xdotool key 9 minus 4
await 'expected a pending expression before default AC' copy_is '9-4'
click_top_key 0 # AC
focus_display
await 'default AC did not reset the calculation' copy_is 0
check_history_labels "${reset_history[@]}"
quit_from_tray

start_app reset-after-default-ac.log
check_history_labels "${reset_history[@]}"
focus_display
await 'default AC did not persist the cleared calculation' copy_is 0
check_character_deletion "${reset_history[@]}"
xdotool key Delete
await 'default Delete did not reset the calculation' copy_is 0
check_history_labels "${reset_history[@]}"
quit_from_tray

start_app reset-opt-in.log
check_history_labels "${reset_history[@]}"
focus_display
await 'default Delete did not persist the cleared calculation' copy_is 0
printf 'X11 tray: default AC and Delete retained completed entries immediately and after restart.\n'

toggle_reset_checkbox unchecked checked
check_history_labels "${reset_history[@]}" # Enabling is not itself a reset.
check_character_deletion "${reset_history[@]}"
click_top_key 0 # AC
focus_display
await 'opt-in AC did not reset the calculation' copy_is 0
check_empty_history 'opt-in AC'
quit_from_tray

start_app reset-enabled-restarted.log
check_empty_history 'restart after opt-in AC'
focus_display
await 'opt-in AC did not persist the cleared calculation' copy_is 0
check_reset_checkbox checked
focus_display
xdotool key 3 asterisk 4 Return
await 'calculator did not complete a new equation after restart' copy_is 12
check_history_labels '3*4 = 12'
focus_display
xdotool key Delete
await 'opt-in Delete did not reset the calculation after restart' copy_is 0
check_empty_history 'opt-in Delete after restart'
quit_from_tray

start_app reset-disable.log
check_empty_history 'restart after opt-in Delete'
focus_display
await 'opt-in Delete did not persist the cleared calculation' copy_is 0
xdotool key 5 plus 4 Return
await 'calculator did not complete a new equation before disabling the option' copy_is 9
toggle_reset_checkbox checked unchecked
check_history_labels '5+4 = 9' # Disabling must not discard the new pair either.
quit_from_tray

start_app reset-disabled-restarted.log
check_reset_checkbox unchecked
focus_display
await 'relaunch after disabling the option did not restore the result' copy_is 9
xdotool key Delete
await 'Delete did not reset the calculation after disabling the option' copy_is 0
check_history_labels '5+4 = 9'
quit_from_tray
printf 'X11 tray: opt-in clears History immediately and across restarts, can be turned off, and never affects character deletion.\n'

# Single-instance launch with a real tray host. A repeat command (the same
# installed or built executable, same user, runtime directory and display)
# must show the existing calculator and exit, never adding a second process,
# window or tray icon. This bare server has no WM, so focus is not checked.
export XDG_STATE_HOME="$scratch/launch-state" XDG_CONFIG_HOME="$scratch/launch-config"
mkdir -m 700 "$XDG_STATE_HOME" "$XDG_CONFIG_HOME"
docked_icons() {
    local tree id count=0
    tree=$(xwininfo -id "$tray" -tree) || return 1
    while read -r id; do
        if xprop -id "$id" _XEMBED_INFO 2>/dev/null | grep -q '^_XEMBED_INFO.*=' && viewable "$id"; then
            count=$((count + 1))
        fi
    done < <(awk '$1 ~ /^0x[0-9a-f]+$/ { print $1 }' <<< "$tree")
    printf '%s\n' "$count"
}
one_icon() { [[ $(docked_icons) == 1 ]]; }
only_calculator() {
    local windows
    windows=$(xdotool search --maxdepth 1 --onlyvisible --all --name '^Sumshade$' 2>/dev/null) || return 1
    [[ $windows == "$calculator" && $(xdotool getwindowpid "$calculator") == "$app_pid" ]]
}
repeat_launch() {
    local status=0
    # Like a desktop shortcut: no arguments, the platform comes from DISPLAY.
    timeout -k 2s 10s "$app" > repeat.log 2>&1 || status=$?
    (( status == 0 )) || fail "repeat launch exited with status $status"
    if app_stopped; then fail 'repeat launch stopped the running calculator'; fi
}
check_single() {
    await "$1: the repeat launch left more than one docked icon" one_icon
    sleep 0.5  # A late second registration would appear by now.
    one_icon || fail "$1: a second tray icon appeared"
    icon_docked || fail "$1: lost the docked icon"  # Not a restarted process's old icon.
    only_calculator || fail "$1: expected only calculator $calculator from process $app_pid"
}

start_app launch.log
first_pid=$app_pid
check_single 'startup'
focus_display
xdotool key 2 plus 3
await 'calculator did not display the pending expression 2+3' copy_is '2+3'
hide_calculator
repeat_launch
await 'repeat launch did not show the tray-hidden calculator' calculator_visible
# Reopening recreates the native X window (as with the tray icon), so check
# that the only calculator belongs to the first process and kept its input.
calculator=$found
check_single 'hidden in tray'
focus_display
await 'repeat launch lost the pending expression' copy_is '2+3'

xdotool windowraise "$sentinel"
await 'sentinel could not cover the calculator before a repeat launch' above "$sentinel" "$calculator"
repeat_launch
await 'repeat launch did not raise the covered calculator' above "$calculator" "$sentinel"
check_single 'visible but covered'
focus_display
xdotool key 4 Return
await 'calculator did not continue the same expression after repeat launches' copy_is 36
printf 'X11 tray: Escape then repeat launch reopened the same process and window with its input, raised it when covered, and kept one tray icon.\n'

# Tray Quit releases the endpoint: the next command is a new primary.
quit_from_tray
start_app launch-after-quit.log
[[ $app_pid != "$first_pid" ]] || fail 'expected a new process after Quit'
check_single 'after Quit'
focus_display
await 'relaunch after Quit did not restore the result' copy_is 36

# A killed instance leaves a stale endpoint, which must not block a new primary.
kill -KILL "$app_pid"
wait "$app_pid" 2>/dev/null || true
unset 'children[-1]'
no_icon() { [[ $(docked_icons) == 0 ]]; }
await 'the killed instance kept its tray icon' no_icon
start_app launch-after-kill.log
check_single 'after a stale endpoint'
focus_display
await 'stale recovery did not restore the result' copy_is 36
hide_calculator
repeat_launch
await 'repeat launch did not show the calculator after stale recovery' calculator_visible
calculator=$found
check_single 'after stale recovery'
quit_from_tray

# Two launches at once leave one calculator, one process and one icon.
"$app" -platform xcb > race-a.log 2>&1 &
race_a=$!
children+=("$race_a")
"$app" -platform xcb > race-b.log 2>&1 &
race_b=$!
children+=("$race_b")
race_settled() {
    local alive=0
    if kill -0 "$race_a" 2>/dev/null; then alive=$((alive + 1)); fi
    if kill -0 "$race_b" 2>/dev/null; then alive=$((alive + 1)); fi
    (( alive == 1 ))
}
await 'simultaneous launches did not settle on one process' race_settled
if kill -0 "$race_a" 2>/dev/null; then app_pid=$race_a loser=$race_b; else app_pid=$race_b loser=$race_a; fi
wait "$loser" || fail 'the losing simultaneous launch did not exit cleanly'
await 'the surviving launch did not show one calculator' calculator_visible
calculator=$found
check_single 'simultaneous launches'
quit_from_tray
printf 'X11 tray: normal Quit, stale endpoint recovery and simultaneous launches kept one instance and one tray icon.\n'
