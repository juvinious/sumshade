#!/usr/bin/env bash
# Internal driver used by scripts/check.sh. Inputs go only to servers we start.
set -Eeuo pipefail

mode=${1:?expected a desktop check mode}
scratch=${2:?expected a private scratch directory}/desktop
app=${3:?expected the production executable}
mkdir -m 700 "$scratch"
cd "$scratch"

unset DISPLAY XAUTHORITY WAYLAND_DISPLAY WAYLAND_SOCKET SESSION_MANAGER
export HOME="$scratch/home" XDG_CONFIG_HOME="$scratch/config" XDG_CACHE_HOME="$scratch/cache"
export XDG_DATA_HOME="$scratch/data" XDG_STATE_HOME="$scratch/state" XDG_CONFIG_DIRS="$scratch/config"
# Keep UNIX socket names short even when the checkout path is long.
export XDG_RUNTIME_DIR="/proc/$$/cwd/runtime" TMPDIR="$scratch/tmp"
export DBUS_SESSION_BUS_ADDRESS="unix:path=$XDG_RUNTIME_DIR/no-session-bus"
export QT_SCALE_FACTOR=1 QT_QPA_PLATFORMTHEME=none GDK_BACKEND=x11 NO_AT_BRIDGE=1 GTK_A11Y=none GIO_USE_VFS=local
mkdir -m 700 home config cache data state runtime tmp

children=()
cleanup() {
    local status=$? i pid log
    trap - EXIT
    trap '' HUP INT TERM
    # Stop and reap clients before stopping their providers. In particular,
    # Xfconf can flush configuration during shutdown; wait for it before the
    # driver exits and check.sh removes the scratch tree.
    for ((i = ${#children[@]} - 1; i >= 0; --i)); do
        pid=${children[i]}
        [[ -n $pid ]] || continue
        kill -TERM "$pid" 2>/dev/null || true  # It may have already exited.
        wait "$pid" || true  # A nonzero exit is expected after termination.
    done
    if (( status != 0 )); then
        for log in ./*.log; do
            if [[ -f "$log" ]]; then printf '\n--- %s ---\n' "$log" >&2; tail -25 "$log" >&2; fi
        done
    fi
    exit "$status"
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM
trap 'printf "%s: failed at line %s\n" "$mode" "$LINENO" >&2' ERR

fail() { printf '%s: %s\n' "$mode" "$*" >&2; exit 1; }

await() {
    local why=$1 i
    shift
    for ((i = 0; i < 50; ++i)); do
        if "$@"; then return; fi
        sleep 0.1
    done
    fail "$why"
}

make_auth() {
    auth="$scratch/$1.auth"
    cookie=$(mcookie)
    touch "$auth"
    # The server reads the cookie before -displayfd reports the actual number.
    xauth -f "$auth" add :65535 MIT-MAGIC-COOKIE-1 "$cookie"
}

start_xserver() {
    local name=$1
    shift
    make_auth "$name"
    "$@" -auth "$auth" -displayfd 3 -nolisten tcp -noreset > "$name.log" 2>&1 3> "$name.display" &
    children+=("$!")
    await "$name did not allocate a private display" test -s "$name.display"
    local number
    number=$(< "$name.display")
    [[ $number =~ ^[0-9]+$ ]] || fail "$name reported an invalid display: $number"
    export DISPLAY=":$number" XAUTHORITY="$auth"
    xauth -f "$auth" add "$DISPLAY" MIT-MAGIC-COOKIE-1 "$cookie"
    xwininfo -root >/dev/null
}

geometry() {
    local stats
    stats=$(xwininfo -id "$1" -stats) || return
    awk '/Absolute upper-left X:/ {x=$NF} /Absolute upper-left Y:/ {y=$NF}
         / Width:/ {w=$NF} / Height:/ {h=$NF} / Depth:/ {d=$NF}
         END {print x,y,w,h,d}' <<< "$stats"
}

find_visible() {
    window=$(xdotool search "$@" 2>/dev/null) && [[ $window =~ ^[0-9]+$ ]]
}

app_pid=''
start_app() {
    local backend=$1 label=$2
    shift 2
    "$@" "$app" -platform "$backend" > "$label.log" 2>&1 &
    app_pid=$!
    app_slot=${#children[@]}
    children+=("$app_pid")
}

wait_closed() {
    await "Sumshade did not exit after $1" app_stopped
    wait "$app_pid" || fail "Sumshade did not exit cleanly after $1"
    children[app_slot]=''
}

app_stopped() { ! kill -0 "$app_pid" 2>/dev/null; }

mapped_app() {
    await 'expected one mapped Sumshade window for the launched PID (check the Qt xcb plugin)' \
        find_visible --onlyvisible --all --pid "$app_pid" --name '^Sumshade$'
    local wm_class
    wm_class=$(xprop -id "$window" WM_CLASS)
    [[ $wm_class == 'WM_CLASS(STRING) = "sumshade", "sumshade"' ]] || fail "unexpected X11 identity: $wm_class"
    printf '%s\n' "$wm_class"
    xprop -id "$window" _GTK_APPLICATION_ID _KDE_NET_WM_DESKTOP_FILE
}

# All rendering probes read the parent Xvfb output window, not the calculator's
# uncomposited backing pixmap. These frames are only from our synthetic desktop.
frame() {
    DISPLAY="$outer" XAUTHORITY="$outer_auth" import -window "$output_window" -depth 8 rgb:- > "$1.rgb"
}

pixels() {
    python3 - "$output_width" "$output_height" "$@" <<'PY'
import re
import sys
from pathlib import Path

width, height = map(int, sys.argv[1:3])
probe, image, *args = sys.argv[3:]


def read(name):
    data = Path(name + '.rgb').read_bytes()
    if len(data) != width * height * 3:
        sys.exit(f'{name}: unexpected RGB image size {len(data)}')
    return data


data = read(image)
if probe == 'card':
    # The Sumshade card's opaque background is #22232d. Its exposed margins
    # reach all four edges. Use its actual rendered bounds, not a guess based
    # on the X window geometry or on a compositor's placement policy.
    positions = [m.start() // 3 for m in re.finditer(b'\x22\x23\x2d', data) if m.start() % 3 == 0]
    if not positions:
        sys.exit(1)
    x0, x1 = min(p % width for p in positions), max(p % width for p in positions)
    y0, y1 = positions[0] // width, positions[-1] // width
    print(x0, y0, x1 - x0 + 1, y1 - y0 + 1)
elif probe == 'title-row':
    left, top, card_width = map(int, args)
    # The right side of the title row used to contain the close button.
    # That area now has only the opaque card background, in either mode.
    start_x, end_x = left + card_width // 2, left + card_width - 14
    empty_row = bytes((34, 35, 45)) * (end_x - start_x)
    for y in range(top + 14, top + 38):
        if data[(y * width + start_x) * 3:(y * width + end_x) * 3] != empty_row:
            sys.exit(f'{image}: expected an empty right side of the title row (no close control)')
elif probe in ('compact', 'full-overlay', 'weston-baseline', 'weston-restored'):
    left, top, card_width, card_height = map(int, args[1:]) if len(args) > 1 else (0, 0, 0, 0)
    baseline = bytes((80, 120, 149)) * (width * height) if probe == 'weston-baseline' else read(args[0])
    if probe == 'full-overlay':
        before, after = baseline[:3], data[:3]
        if not all(0 < a < b for b, a in zip(before, after)):
            sys.exit(f'{image}: expected translucency outside the card, got {tuple(before)} -> {tuple(after)}')
        # Weston uses a solid fixture background. The overlay should shade it
        # uniformly outside the opaque card, with no visible server chrome.
        baseline = after * (width * height)
        print(f'{image}: surrounding RGB {tuple(before)} -> {tuple(after)}')
    for y in range(height):
        start, end = y * width * 3, (y + 1) * width * 3
        spans = ((start, end),)
        if top <= y < top + card_height:
            spans = ((start, start + left * 3), (start + (left + card_width) * 3, end))
        if 696 <= y < 736:  # Ignore only the parked, composited cursor.
            cursor_left, cursor_right = start + 946 * 3, start + 986 * 3
            spans = [(a, min(b, cursor_left)) for a, b in spans] + [(max(a, cursor_right), b) for a, b in spans]
        if any(data[a:b] != baseline[a:b] for a, b in spans if a < b):
            sys.exit(f'{image}: unexpected pixels outside the card on output row {y}')
else:
    baseline = read(args[0])
    for spec in args[1:]:
        check, x, y = spec.split(':')
        offset = (int(y) * width + int(x)) * 3
        before, after = tuple(baseline[offset:offset + 3]), tuple(data[offset:offset + 3])
        if before != (255, 255, 255):
            sys.exit(f'{image}: ({x}, {y}) is not inside the sentinel in the baseline: {before}')
        ok = before == after if check == 'same' else all(0 < a < b for b, a in zip(before, after))
        if not ok:
            sys.exit(f'{image}: ({x}, {y}) {check}: expected {check}, got {before} -> {after}')
        print(f'{image}: ({x}, {y}) {check}: {before} -> {after}')
PY
}

card_mapped() {
    if app_stopped; then fail 'Sumshade exited before drawing its card (check the Qt platform plugin)'; fi
    frame current
    box=$(pixels card current) && read -r card_x card_y card_w card_h <<< "$box"
}

find_card() {
    await 'could not find the rendered card in the compositor output' card_mapped
    [[ $card_w == 308 && $card_h == 394 ]] || fail "expected a 308x394 card at 1x scale; got $box"
    pixels title-row current "$card_x" "$card_y" "$card_w"
    printf '%s: rendered card %sx%s at (%s, %s), with no close control.\n' "$mode" "$card_w" "$card_h" "$card_x" "$card_y"
}

frame_restored() {
    frame after
    if [[ $mode == --desktop-wayland || $mode == --desktop-xwayland ]]; then
        pixels weston-restored after baseline 2>/dev/null
    else
        cmp -s baseline.rgb after.rgb
    fi
}

expect_restored_frame() {
    if [[ $mode == --desktop-wayland || $mode == --desktop-xwayland ]]; then park_weston_cursor; fi
    await 'composited output did not return to baseline after dismissal' frame_restored
}

window_centered() {
    local left=$1 top=$2 width=$3 height=$4
    (( 2 * (card_x - left) + card_w - width >= -2 && 2 * (card_x - left) + card_w - width <= 2 &&
       2 * (card_y - top) + card_h - height >= -2 && 2 * (card_y - top) + card_h - height <= 2 )) ||
        fail "card $box is not centered in ${width}x${height}+${left}+${top}"
}

click() { xdotool mousemove "$1" "$2" click 1; }
parent_click() { DISPLAY="$outer" XAUTHORITY="$outer_auth" xdotool mousemove --window "$output_window" "$1" "$2" click 1; }
parent_key() { DISPLAY="$outer" XAUTHORITY="$outer_auth" xdotool key "$@"; }
park_weston_cursor() { DISPLAY="$outer" XAUTHORITY="$outer_auth" xdotool mousemove --window "$output_window" 950 700; }

expect_state() {
    local display=$1 history=$2 pending=${3:-none}
    await "expected saved display '$display', pending '$pending', and history $history" \
        saved_state "$display" "$history" "$pending"
}

saved_state() {
    python3 - "$@" <<'PY'
import json
import os
import sys
from pathlib import Path

try:
    saved = json.loads((Path(os.environ['XDG_STATE_HOME']) / 'quickcalc/session.json').read_text())
except FileNotFoundError:
    sys.exit(1)
calc = saved['calculator']
if (calc['display'], saved['recentResults'], calc['pending']) != (sys.argv[1], json.loads(sys.argv[2]), sys.argv[3]):
    print('Unexpected saved session:', saved, file=sys.stderr)
    sys.exit(1)
PY
}

compositor_owned() {
    # xprop reads properties, not selection ownership. Check the selection
    # without depending on any Sumshade code (also used in the no-XCB check).
    python3 - <<'PY'
import ctypes as c
import sys

x = c.CDLL('libX11.so.6')
x.XOpenDisplay.argtypes, x.XOpenDisplay.restype = [c.c_char_p], c.c_void_p
x.XInternAtom.argtypes, x.XInternAtom.restype = [c.c_void_p, c.c_char_p, c.c_int], c.c_ulong
x.XGetSelectionOwner.argtypes, x.XGetSelectionOwner.restype = [c.c_void_p, c.c_ulong], c.c_ulong
x.XCloseDisplay.argtypes = [c.c_void_p]
display = x.XOpenDisplay(None)
if not display:
    sys.exit(1)
selection = x.XInternAtom(display, b'_NET_WM_CM_S0', 1)
owner = x.XGetSelectionOwner(display, selection) if selection else 0
x.XCloseDisplay(display)
sys.exit(0 if owner else 1)
PY
}

xfwm_ready() { xprop -root _NET_SUPPORTING_WM_CHECK | grep -Eq 'window id # 0x[1-9a-f]'; }

find_xfconfd() {
    local service executable
    if command -v xfconfd; then return; fi
    # Some distributions install xfconfd in a private libexec directory.
    # Xfconf's service file names the executable; don't source or eval it.
    for service in /usr/{local/,}share/dbus-1/services/org.xfce.Xfconf.service; do
        [[ -r $service ]] || continue
        executable=$(sed -n 's/^Exec=//p' "$service")
        if [[ $executable == /* && -x $executable ]]; then
            printf '%s\n' "$executable"
            return
        fi
    done
    return 1
}

xfconfd_ready() {
    local reply
    reply=$(dbus-send --bus="$1" --dest=org.freedesktop.DBus --print-reply --reply-timeout=500 \
        /org/freedesktop/DBus org.freedesktop.DBus.GetConnectionUnixProcessID string:org.xfce.Xfconf 2>/dev/null) &&
        [[ $reply == *"uint32 $2" ]]
}

setup_xfwm() {
    local xfconfd
    xfconfd=$(find_xfconfd) || fail 'could not find xfconfd; install Xfconf or put xfconfd on PATH'
    start_xserver xephyr Xephyr -screen 1600x650 -dpi 96 -no-host-grab -title Sumshade-test-Xephyr
    output_width=1600 output_height=650
    output_window=$(DISPLAY="$outer" XAUTHORITY="$outer_auth" xdotool search --onlyvisible --name '^Sumshade-test-Xephyr$')
    [[ $output_window =~ ^[0-9]+$ ]] || fail 'expected one parent Xephyr output window'
    # Keep one X root (for Composite) with two named RandR 1.5 monitors.
    local connector layout
    connector=$(xrandr --query | awk '$2 == "connected" { print $1 }')
    [[ -n $connector && $connector != *$'\n'* ]] || fail 'expected one Xephyr RandR connector'
    xrandr --setmonitor LEFT 800/212x650/172+0+0 "$connector"
    xrandr --setmonitor RIGHT 800/212x650/172+800+0 none
    xrandr --output "$connector" --primary
    layout=$(xrandr --listactivemonitors)
    [[ $layout == 'Monitors: 2'* && $layout == *'LEFT 800/212x650/172+0+0'* &&
        $layout == *'RIGHT 800/212x650/172+800+0'* ]] || fail "expected both RandR monitors; got: $layout"
    printf '%s\n' "$layout"
    local bus="unix:path=$XDG_RUNTIME_DIR/xfwm-bus"
    # No service directories: D-Bus activation would make xfconfd an
    # untracked grandchild that can outlive the bus and still write to scratch.
    cat > xfwm-bus.conf <<XML
<busconfig>
  <type>session</type>
  <listen>$bus</listen>
  <auth>EXTERNAL</auth>
  <policy context="default">
    <allow send_destination="*"/>
    <allow receive_sender="*"/>
    <allow own="*"/>
  </policy>
</busconfig>
XML
    dbus-daemon --config-file=xfwm-bus.conf --nofork --nopidfile > xfwm-bus.log 2>&1 &
    children+=("$!")
    await 'the private XFWM D-Bus session did not start' test -S "$XDG_RUNTIME_DIR/xfwm-bus"
    DBUS_SESSION_BUS_ADDRESS="$bus" "$xfconfd" > xfconfd.log 2>&1 &
    children+=("$!")
    await 'the launched xfconfd did not own org.xfce.Xfconf on the private bus' xfconfd_ready "$bus" "$!"
    DBUS_SESSION_BUS_ADDRESS="$bus" xfwm4 --compositor=on --vblank=off > xfwm.log 2>&1 &
    children+=("$!")
    await 'XFWM did not claim the compositing manager selection' compositor_owned
    await 'XFWM did not publish its EWMH manager window' xfwm_ready

    local side left sx sy sw sh
    sentinels=() samples=()
    for side in left right; do
        left=0; if [[ $side == right ]]; then left=800; fi
        stdbuf -oL xev -name "Click sentinel $side" -geometry "150x100+$((left + 60))+70" -event button > "$side.log" 2>&1 &
        children+=("$!")
        await "could not map the $side click sentinel" find_visible --onlyvisible --name "^Click sentinel $side$"
        sentinels+=("$window")
        read -r sx sy sw sh _ <<< "$(geometry "$window")"
        # Sample inside xev's white body, beyond its little square at (10,10).
        (( sx + 100 > left && sx + 100 < left + 200 && sy + 65 < 180 && sw == 150 && sh == 100 )) ||
            fail "unexpected $side sentinel geometry: $sx $sy $sw $sh"
        samples+=("$((sx + 100)):$((sy + 65))")
    done
    xdotool mousemove 70 400
    # Let the WM paint both mapped test windows before taking a baseline.
    sleep 0.3
    frame baseline
}

assert_stack() {
    local child=${1:?} order below id saw_sentinel=false
    order=$(xprop -root _NET_CLIENT_LIST_STACKING)
    printf -v child '0x%x' "$child"
    printf -v below '0x%x' "$2"
    for id in ${order//,/ }; do
        if [[ $id == "$below" ]]; then saw_sentinel=true; fi
        if [[ $id == "$child" ]]; then
            if "$saw_sentinel"; then return 0; fi
            break
        fi
    done
    fail "sentinel is not below Sumshade in bottom-to-top EWMH stack: $order"
}

assert_no_xfwm_frame() {
    local extents
    extents=$(xprop -id "$window" _NET_FRAME_EXTENTS)
    [[ $extents == *'= 0, 0, 0, 0' ]] || fail "expected zero frame extents; got $extents"
}

start_overlay() {
    local target=$1 left=$((800 * $1)) x y w h d
    # Start well off-center; don't raise or focus the application by hand.
    xdotool mousemove "$((left + 50))" 430
    start_app xcb "overlay-$target"
    mapped_app
    read -r x y w h d <<< "$(geometry "$window")"
    [[ "$x $y $w $h $d" == "$left 0 800 650 32" ]] ||
        fail "monitor $target: expected overlay $left 0 800 650 depth 32, got $x $y $w $h $d"
    printf 'XFWM/xcb: overlay %sx%s+%s+%s, depth %s.\n' "$w" "$h" "$x" "$y" "$d"
    assert_no_xfwm_frame
    xprop -id "$window" _NET_WM_STATE | grep -q '_NET_WM_STATE_ABOVE'
    assert_stack "$window" "${sentinels[target]}"
    find_card
    window_centered "$left" 0 800 650
    pixels compare current baseline "dim:${samples[target]}" "same:${samples[1-target]}"
}

copy_display() {
    local expected=$1 actual=''
    xdotool key ctrl+a ctrl+c
    actual=$(timeout 1s xclip -selection clipboard -out 2>/dev/null) && [[ $actual == "$expected" ]]
}

run_overlay() {
    start_overlay 1
    click "$((card_x + 46))" "$((card_y + 195))"   # 7
    click "$((card_x + 262))" "$((card_y + 249))"  # +
    click "$((card_x + card_w / 2))" "$((card_y + 74))"
    await 'GUI did not show 7+ after the keypad operator' copy_display '7+'
    xdotool key 8 period
    await 'GUI did not show 7+8. after keyboard entry' copy_display '7+8.'
    expect_state '8.' '[]' add
    xdotool key Escape
    wait_closed Escape
    expect_restored_frame

    start_overlay 0
    click "$((card_x + card_w / 2))" "$((card_y + 74))"
    await 'GUI did not restore 7+8. from the dismissed overlay' copy_display '7+8.'
    xdotool key 5
    await 'GUI did not show the continued expression' copy_display '7+8.5'
    click "$((card_x + 262))" "$((card_y + 303))"  # =
    expect_state 15.5 '["15.5"]'
    click "$((card_x + card_w - 26))" "$((card_y + 26))"  # Former close position.
    click "$((card_x + card_w / 2))" "$((card_y + 74))"
    await 'GUI did not stay open and show 15.5' copy_display 15.5
    xdotool key Escape
    wait_closed Escape
    expect_restored_frame

    start_overlay 1
    local sx=${samples[1]%:*} sy=${samples[1]#*:}
    click "$sx" "$sy"
    wait_closed 'a backdrop click'
    expect_restored_frame
    if grep -Eq '^Button(Press|Release) event' right.log; then fail 'backdrop click reached the sentinel'; fi
    # Positive control: the identical click now must reach the exposed window.
    click "$sx" "$sy"
    await 'positive control did not deliver ButtonPress to the sentinel' grep -q '^ButtonPress event' right.log
    await 'positive control did not deliver ButtonRelease to the sentinel' grep -q '^ButtonRelease event' right.log
    printf 'XFWM/xcb: live input and a restored expression; Escape and backdrop cleared the frame; sentinel received only the exposed click.\n'
}

run_no_pkg_config() {
    local x y w h d
    xdotool mousemove 850 430
    start_app xcb no-pkg-config
    mapped_app
    read -r x y w h d <<< "$(geometry "$window")"
    assert_no_xfwm_frame
    find_card
    [[ "$x $y $w $h $d" == "$card_x $card_y $card_w $card_h 24" ]] || fail 'expected a compact opaque window'
    window_centered 800 0 800 650
    pixels compare current baseline "same:${samples[0]}" "same:${samples[1]}"
    click "${samples[1]%:*}" "${samples[1]#*:}"
    await 'fallback outside click did not reach the sentinel' grep -q '^ButtonRelease event' right.log
    kill -0 "$app_pid" || fail 'outside click dismissed the fallback'
    click "$((card_x + 46))" "$((card_y + 195))"
    xdotool key plus 8 Return
    expect_state 15 '["15"]'
    xdotool key Escape
    wait_closed Escape
    expect_restored_frame
    printf 'XFWM/xcb without FindPkgConfig: centered fallback over a running compositor; outside click, input, and Escape passed.\n'
}

setup_weston() {
    local extra=() server
    cat > weston.ini <<'INI'
[shell]
background-color=0xff507895
panel-position=none
animation=none
startup-animation=none
close-animation=none
INI
    if [[ -n ${SUMSHADE_WESTON_LIBEXEC:-} ]]; then
        printf 'client=%s/weston-desktop-shell\n[input-method]\npath=%s/weston-keyboard\n' \
            "$SUMSHADE_WESTON_LIBEXEC" "$SUMSHADE_WESTON_LIBEXEC" >> weston.ini
    fi
    if [[ $mode == --desktop-xwayland ]]; then
        make_auth xwayland
        export SUMSHADE_TEST_XAUTH="$auth" SUMSHADE_TEST_XWAYLAND
        SUMSHADE_TEST_XWAYLAND=$(command -v Xwayland)
        cat > launch-xwayland <<'BASH'
#!/usr/bin/env bash
exec "$SUMSHADE_TEST_XWAYLAND" "$@" -auth "$SUMSHADE_TEST_XAUTH" -nolisten tcp
BASH
        chmod 700 launch-xwayland
        printf '[xwayland]\npath=%s/launch-xwayland\n' "$scratch" >> weston.ini
        extra+=(--xwayland)
    fi
    weston --backend=x11 --renderer=pixman --width=1024 --height=768 --scale=1 --socket=sumshade-test \
        --idle-time=0 --config="$scratch/weston.ini" --log=weston.log "${extra[@]}" > weston-stderr.log 2>&1 &
    children+=("$!")
    await 'Weston did not create the private Wayland socket (requires the Weston X11 backend and desktop shell)' \
        test -S "$XDG_RUNTIME_DIR/sumshade-test"
    export WAYLAND_DISPLAY=sumshade-test
    output_width=1024 output_height=768
    await 'Weston did not map its parent output' weston_output_mapped
    # Generate real parent-X input for Weston's seat, not direct input to Qt.
    xdotool windowfocus "$output_window"
    # Weston draws its own cursor into the bitmap; park it in a known corner.
    park_weston_cursor
    await 'Weston desktop shell did not paint its background' weston_baseline
    if [[ $mode == --desktop-xwayland ]]; then
        await 'Weston did not allocate its XWayland display' grep -q 'xserver listening on display :' weston.log
        server=$(sed -n 's/.*xserver listening on display \(:[0-9][0-9]*\).*/\1/p' weston.log)
        [[ $server =~ ^:[0-9]+$ && $server != "$outer" ]] || fail "invalid XWayland display: $server"
        export DISPLAY="$server" XAUTHORITY="$auth"
        xauth -f "$auth" add "$DISPLAY" MIT-MAGIC-COOKIE-1 "$cookie"
        xwininfo -root >/dev/null  # Triggers Weston's on-demand Xwayland launch.
        await 'Weston XWM did not claim the compositing manager selection' compositor_owned
    fi
}

weston_output_mapped() {
    output_window=$(awk '/x11 output 1024x768, window id/ { id=$NF } END { print id }' weston.log)
    [[ $output_window =~ ^[0-9]+$ ]] && xwininfo -id "$output_window" | grep -q 'Map State: IsViewable'
}

weston_baseline() {
    frame baseline
    # Wait for the shell's background and for the cursor to reach its parking spot.
    pixels weston-baseline baseline 2>/dev/null
}

launch_native() {
    start_app wayland "$1" env -u DISPLAY -u XAUTHORITY WAYLAND_DEBUG=client
    find_card
    grep -Eq 'xdg_toplevel#[0-9]+\.set_app_id\("sumshade"\)' "$1.log"
    grep -Eq 'xdg_toplevel#[0-9]+\.set_title\("Sumshade"\)' "$1.log"
    grep -Eq 'xdg_surface#[0-9]+\.set_window_geometry\(0, 0, 308, 394\)' "$1.log"
    pixels compact current baseline "$card_x" "$card_y" "$card_w" "$card_h"
}

run_native() {
    launch_native native-escape
    local outside_x=32
    if (( card_x <= outside_x )); then outside_x=990; fi
    parent_click "$outside_x" 700
    kill -0 "$app_pid" || fail 'outside click dismissed the native Wayland fallback'
    parent_click "$((card_x + 46))" "$((card_y + 195))"
    parent_key plus 8 Return
    expect_state 15 '["15"]'
    parent_key Escape
    wait_closed Escape
    expect_restored_frame
    printf 'Weston/wayland: compact xdg-shell fallback, placement left to Weston; no dimming/outside dismissal; input and Escape passed.\n'
}

run_xwayland() {
    local action
    for action in Escape backdrop; do
        start_app xcb "xwayland-$action" env -u WAYLAND_DISPLAY
        mapped_app
        [[ $(geometry "$window") == '0 0 1024 768 32' ]] || fail 'expected the 1024x768 alpha client in this Weston/XWayland fixture'
        xprop -id "$window" _MOTIF_WM_HINTS _NET_FRAME_EXTENTS _NET_WM_STATE
        find_card
        window_centered 0 0 1024 768
        pixels full-overlay current baseline "$card_x" "$card_y" "$card_w" "$card_h"
        case "$action" in
            Escape)
                parent_click "$((card_x + 46))" "$((card_y + 195))"
                parent_key plus 8 Return
                expect_state 15 '["15"]'
                parent_key Escape
                ;;
            backdrop) parent_click 950 680 ;;
        esac
        wait_closed "$action"
        expect_restored_frame
    done
    printf 'Weston/XWayland (xcb): centered alpha client, composited dimming, input, Escape, and backdrop dismissal passed. Frame/stack properties above are compositor-specific.\n'
}

start_xserver xvfb Xvfb -screen 0 1664x850x24 -dpi 96
outer=$DISPLAY outer_auth=$XAUTHORITY
case "$mode" in
    --desktop-x11) setup_xfwm; run_overlay ;;
    --no-pkg-config) setup_xfwm; run_no_pkg_config ;;
    --desktop-wayland) setup_weston; run_native ;;
    --desktop-xwayland) setup_weston; run_xwayland ;;
    *) fail 'unknown desktop check mode' ;;
esac
