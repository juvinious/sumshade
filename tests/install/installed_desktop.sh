#!/usr/bin/env bash
# Internal driver for scripts/check-installed-desktop.sh (real archive only).
# Usage: installed_desktop.sh SCRATCH ARCHIVE REQUIRE_WM(true|false)
#
# XTEST input goes only to the cookie-authenticated Xvfb started here. The
# caller's HOME, XDG directories, display and D-Bus session are never used.
set -Eeuo pipefail

scratch=${1:?scratch}/run archive=${2:?archive} require_wm=${3:?require_wm}
umask 077
mkdir -m 700 -- "$scratch"
cd -- "$scratch"

unset DISPLAY XAUTHORITY WAYLAND_DISPLAY WAYLAND_SOCKET SESSION_MANAGER
export HOME="$scratch/home" TMPDIR="$scratch/tmp" XDG_RUNTIME_DIR="$scratch/runtime"
export XDG_CONFIG_HOME="$scratch/home/.config" XDG_CONFIG_DIRS="$scratch/etc-xdg"
export XDG_DATA_HOME="$scratch/home/.local/share" XDG_DATA_DIRS=/usr/local/share:/usr/share
export XDG_CACHE_HOME="$scratch/home/.cache" XDG_STATE_HOME="$scratch/home/.local/state"
export DBUS_SESSION_BUS_ADDRESS=disabled: QT_SCALE_FACTOR=1 QT_QPA_PLATFORMTHEME=none
mkdir -m 700 home tmp runtime etc-xdg logs extract

children=()
installed_pids() {
    # Every process running the installed executable, wherever it was started.
    local exe pid
    for exe in /proc/[0-9]*/exe; do
        pid=${exe#/proc/}; pid=${pid%/exe}
        if [[ $(readlink -- "$exe" 2>/dev/null) == "$bin" ]]; then printf '%s\n' "$pid"; fi
    done
}
cleanup() {
    local status=$? i pid attempt log
    trap - EXIT
    trap '' HUP INT TERM
    if [[ -n ${bin-} ]]; then
        for pid in $(installed_pids); do kill -TERM "$pid" 2>/dev/null || true; done
    fi
    for ((i = ${#children[@]} - 1; i >= 0; --i)); do
        pid=${children[i]}
        kill -TERM "$pid" 2>/dev/null || true
        for ((attempt = 0; attempt < 10; ++attempt)); do
            kill -0 "$pid" 2>/dev/null || break
            sleep 0.1
        done
        kill -KILL "$pid" 2>/dev/null || true
        wait "$pid" 2>/dev/null || true
    done
    if [[ -n ${bin-} ]]; then
        sleep 0.3
        for pid in $(installed_pids); do kill -KILL "$pid" 2>/dev/null || true; done
    fi
    if (( status != 0 )); then
        for log in logs/*.log; do
            if [[ -s $log ]]; then printf '\n--- %s ---\n' "$log" >&2; tail -n 20 -- "$log" >&2; fi
        done
    fi
    exit "$status"
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM
trap 'printf "installed desktop: failed at line %s\n" "$LINENO" >&2' ERR

passed=0
fail() { printf 'FAIL: %s\n' "$*" >&2; exit 1; }
pass() { passed=$((passed + 1)); printf 'ok %d - %s\n' "$passed" "$*"; }
note() { printf 'observed: %s\n' "$*"; }
await() {
    local why=$1 i
    shift
    for ((i = 0; i < 80; ++i)); do
        if "$@"; then return; fi
        sleep 0.1
    done
    fail "$why"
}

# --- install the real archive from outside the checkout and package -------
tar -xzf "$archive" -C extract
pkg=$(find extract -mindepth 1 -maxdepth 1 -type d)
[[ -n $pkg && $pkg != *$'\n'* ]] || fail 'archive must have one top-level directory'
pkg="$scratch/$pkg"
[[ ! -e $pkg/FIXTURE-NOT-FOR-RELEASE ]] || fail 'archive is a fixture'
(cd -- "$pkg" && sha256sum --check --strict --status SHA256SUMS) || fail 'SHA256SUMS mismatch'
head -c 4 "$pkg/bin/sumshade" | cmp -s - <(printf '\177ELF') || fail 'bin/sumshade is not an ELF executable'
printf 'packaged bin/sumshade sha256: %s\n' "$(sha256sum -- "$pkg/bin/sumshade" | cut -d' ' -f1)"
qt=$(ldd "$pkg/bin/sumshade" 2>/dev/null | awk '/libQt6Core/ {print $3}')
[[ -n $qt ]] || fail 'installed program does not resolve libQt6Core (install the system Qt 6 runtime)'
if ldd "$pkg/bin/sumshade" | grep -q 'not found'; then
    ldd "$pkg/bin/sumshade" | grep 'not found' >&2
    fail 'packaged executable has unresolved libraries'
fi
note "packaged executable links system Qt at $(readlink -f -- "$qt")"

(cd / && env -i PATH=/usr/bin:/bin "HOME=$HOME" LC_ALL=C.UTF-8 "$pkg/install.sh") > logs/install.log 2>&1 ||
    fail "install.sh failed: $(cat logs/install.log)"
bin="$HOME/.local/bin/sumshade"
desk="$XDG_DATA_HOME/applications/sumshade.desktop"
[[ -x $bin && -f $desk ]] || fail 'install.sh did not create the executable and desktop entry'
cmp -s -- "$bin" "$pkg/bin/sumshade" || fail 'installed executable differs from the archive'
exec_line=$(grep '^Exec=' "$desk")
[[ $exec_line == *"$bin"* ]] || fail "installed Exec does not name the absolute executable: $exec_line"
for other in /usr/local/share/applications/sumshade.desktop /usr/share/applications/sumshade.desktop; do
    [[ ! -e $other ]] || note "system $other exists; XDG_DATA_HOME takes precedence and the exe is verified"
done
# Remove the extracted package so nothing can run from it.
rm -rf -- extract
pass "installed the real archive without privileges into temporary HOME ($exec_line)"

# --- private X server, real tray host --------------------------------------
export XAUTHORITY="$scratch/xauth"
touch "$XAUTHORITY"
cookie=$(mcookie)
xauth add :65535 MIT-MAGIC-COOKIE-1 "$cookie"
Xvfb -screen 0 1280x800x24 -dpi 96 -nolisten tcp -noreset -auth "$XAUTHORITY" -displayfd 3 \
    > logs/xvfb.log 2>&1 3> display &
children+=("$!")
await 'Xvfb did not allocate a private display' test -s display
number=$(<display)
[[ $number =~ ^[0-9]+$ ]] || fail "invalid display number $number"
export DISPLAY=":$number"
xauth add "$DISPLAY" MIT-MAGIC-COOKIE-1 "$cookie"
xwininfo -root >/dev/null
if XAUTHORITY=/dev/null xwininfo -root >/dev/null 2>&1; then
    fail 'private Xvfb accepted an unauthenticated connection'
fi

stalonetray -c /dev/null --geometry 1x1+20+20 --icon-size 32 > logs/stalonetray.log 2>&1 &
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
d = x.XOpenDisplay(None)
if not d:
    sys.exit(1)
atom = x.XInternAtom(d, b'_NET_SYSTEM_TRAY_S0', 1)
print(hex(x.XGetSelectionOwner(d, atom)) if atom else '0x0')
PY
    ) && [[ $owner != 0x0 ]] &&
        xprop -id "$owner" WM_CLASS 2>/dev/null | grep -q '"stalonetray", "stalonetray"' || return 1
    tray=$owner
}
await 'stalonetray did not claim _NET_SYSTEM_TRAY_S0' tray_owner
note "backend X11 on private Xvfb $DISPLAY; stalonetray owns _NET_SYSTEM_TRAY_S0 ($tray)"

# --- observation helpers ---------------------------------------------------
wm=none
viewable() { xwininfo -id "$1" 2>/dev/null | grep -q 'Map State: IsViewable'; }
calculator_windows() {
    # Visible top-level calculator windows of any process. Without a WM they
    # are root children; with a WM they are the managed clients. The embedded
    # tray icon is neither, even if it shares the title.
    local ids id
    if [[ $wm == none ]]; then
        xdotool search --maxdepth 1 --onlyvisible --name '^Sumshade$' 2>/dev/null || true
    else
        ids=$(xprop -root _NET_CLIENT_LIST 2>/dev/null | sed -n 's/.*# //p' | tr ',' ' ')
        for id in $ids; do
            if xprop -id "$id" WM_NAME 2>/dev/null | grep -qx 'WM_NAME(.*) = "Sumshade"' && viewable "$id"; then
                printf '%d\n' "$id"
            fi
        done
    fi
}
one_calculator() {
    local w
    w=$(calculator_windows)
    [[ $w =~ ^[0-9]+$ ]] || return 1
    calculator=$w
}
no_calculator() { [[ -z $(calculator_windows) ]]; }
docked_icons() {
    local tree id count=0
    tree=$(xwininfo -id "$tray" -tree) || return 1
    while read -r id; do
        if xprop -id "$id" _XEMBED_INFO 2>/dev/null | grep -q '^_XEMBED_INFO.*=' && viewable "$id"; then
            count=$((count + 1)); icon=$id
        fi
    done < <(awk '$1 ~ /^0x[0-9a-f]+$/ { print $1 }' <<< "$tree")
    printf '%s %s\n' "$count" "${icon-}"
}
one_icon() { local c; read -r c icon <<< "$(docked_icons)"; [[ $c == 1 ]]; }
no_icon() { local c; read -r c _ <<< "$(docked_icons)"; [[ $c == 0 ]]; }
one_process() {
    local p
    p=$(installed_pids)
    [[ $p =~ ^[0-9]+$ ]] || return 1
    app_pid=$p
}
no_process() { [[ -z $(installed_pids) ]]; }
size() { xwininfo -id "$1" | awk '/ Width:/ {w=$NF} / Height:/ {h=$NF} END {if (w && h) print w,h; else exit 1}'; }
focus_display() {
    local w h
    read -r w h <<< "$(size "$calculator")"
    xdotool windowfocus --sync "$calculator" mousemove --window "$calculator" "$((w / 2))" 74 click 1
}
clipboard_is() {
    timeout 1s xclip -selection clipboard -out > clipboard.actual 2>/dev/null &&
        cmp -s clipboard.actual <(printf '%s' "$1")
}
copy_is() { xdotool key ctrl+a ctrl+c && clipboard_is "$1"; }
window_pid() { xprop -id "$1" _NET_WM_PID | awk '{print $NF}'; }

# A desktop shortcut runs the bound command in the session environment
# (DISPLAY, XAUTHORITY, XDG_RUNTIME_DIR, HOME) from an arbitrary directory,
# without ~/.local/bin on PATH.
session_env=(env -i PATH=/usr/bin:/bin "HOME=$HOME" "DISPLAY=$DISPLAY" "XAUTHORITY=$XAUTHORITY"
    "XDG_RUNTIME_DIR=$XDG_RUNTIME_DIR" "XDG_DATA_HOME=$XDG_DATA_HOME" "XDG_DATA_DIRS=$XDG_DATA_DIRS"
    "XDG_CONFIG_HOME=$XDG_CONFIG_HOME" "XDG_CONFIG_DIRS=$XDG_CONFIG_DIRS" "XDG_CACHE_HOME=$XDG_CACHE_HOME"
    "XDG_STATE_HOME=$XDG_STATE_HOME" "TMPDIR=$TMPDIR" DBUS_SESSION_BUS_ADDRESS=disabled:
    QT_QPA_PLATFORMTHEME=none LC_ALL=C.UTF-8)

launch_desktop_entry() {
    local label=$1 status=0
    no_process || fail "$label: a sumshade process is already running"
    # gtk-launch looks the ID up in XDG_DATA_HOME/applications and spawns Exec.
    (cd / && "${session_env[@]}" timeout -k 2s 20s gtk-launch sumshade) > "logs/gtk-launch-$label.log" 2>&1 ||
        status=$?
    (( status == 0 )) || fail "$label: gtk-launch sumshade exited with $status: $(cat "logs/gtk-launch-$label.log")"
    await "$label: gtk-launch did not start the installed executable" one_process
    await "$label: no Sumshade window appeared after gtk-launch" one_calculator
    [[ $(window_pid "$calculator") == "$app_pid" ]] || fail "$label: window does not belong to process $app_pid"
    [[ $(readlink -- "/proc/$app_pid/cwd") == / ]] || note "$label: launched process cwd is $(readlink -- "/proc/$app_pid/cwd")"
    await "$label: no XEmbed icon docked in stalonetray" one_icon
    pass "$label: gtk-launch sumshade (XDG app ID) started $bin as pid $app_pid with window $calculator and one tray icon"
}

shortcut_cycle() {
    local label=$1 first=$app_pid status=0
    focus_display
    xdotool key Delete 2 plus 3
    await "$label: calculator did not show the pending expression 2+3" copy_is '2+3'
    xdotool key Escape
    await "$label: Escape did not hide the calculator" no_calculator
    kill -0 "$first" 2>/dev/null || fail "$label: hiding exited the app despite the tray host"
    one_icon || fail "$label: tray icon lost while hidden"
    pass "$label: calculator hidden to the tray; process $first and one icon remain"

    (cd "$scratch/tmp" && "${session_env[@]}" timeout -k 2s 15s "$bin") > "logs/shortcut-$label.log" 2>&1 ||
        status=$?
    (( status == 0 )) || fail "$label: shortcut invocation of $bin exited with $status"
    await "$label: shortcut invocation did not show the hidden calculator" one_calculator
    sleep 0.7 # a late duplicate window, icon or process would appear by now
    one_calculator || fail "$label: expected exactly one calculator window"
    one_process || fail "$label: expected exactly one sumshade process"
    [[ $app_pid == "$first" ]] || fail "$label: a different process ($app_pid) replaced $first"
    [[ $(window_pid "$calculator") == "$first" ]] || fail "$label: the window is not from process $first"
    one_icon || fail "$label: expected exactly one tray icon"
    focus_display
    await "$label: reappeared calculator lost its pending input" copy_is '2+3'
    xdotool key Escape
    await "$label: Escape did not hide the calculator" no_calculator
    pass "$label: absolute $bin shortcut showed the same process $first with one window, one icon and its input"
}

quit_from_tray() {
    local label=$1 pid=$app_pid
    read -r _ icon <<< "$(docked_icons)"
    local w h
    read -r w h <<< "$(size "$icon")"
    xdotool mousemove --window "$icon" "$((w / 2))" "$((h / 2))" click 3
    sleep 0.5
    xdotool key Up Return # Quit is the last action of the tray menu
    await "$label: tray Quit did not exit process $pid" no_process
    await "$label: tray icon remained after Quit" no_icon
    pass "$label: tray Quit exited process $pid and removed the icon"
}

# --- phase 1: bare X11 with a real tray host (no window manager) ----------
printf '== phase 1: X11 (Xvfb), stalonetray, no window manager ==\n'
launch_desktop_entry x11-bare
shortcut_cycle x11-bare
quit_from_tray x11-bare

# The installed executable itself, run directly from outside the checkout.
(cd "$scratch/tmp" && exec "${session_env[@]}" "$bin") > logs/direct.log 2>&1 &
children+=("$!")
await 'installed executable did not start' one_process
await 'installed executable did not show a calculator window' one_calculator
await 'installed executable did not dock a tray icon' one_icon
[[ $(window_pid "$calculator") == "$app_pid" ]] || fail 'direct launch window/process mismatch'
focus_display
await 'direct launch did not restore the pending session input' copy_is '2+3'
pass "installed executable $bin runs directly (pid $app_pid) and restores the session"
quit_from_tray direct
wait "${children[-1]}" || fail 'direct launch did not exit cleanly after Quit'
unset 'children[-1]'

# --- phase 2: a real window manager (XFWM 4) on the same display ----------
printf '== phase 2: X11 with a window manager ==\n'
find_xfconfd() {
    local service executable
    if command -v xfconfd; then return; fi
    for service in /usr/{local/,}share/dbus-1/services/org.xfce.Xfconf.service; do
        [[ -r $service ]] || continue
        executable=$(sed -n 's/^Exec=//p' "$service")
        if [[ $executable == /* && -x $executable ]]; then printf '%s\n' "$executable"; return; fi
    done
    return 1
}
wm_missing=''
command -v xfwm4 >/dev/null || wm_missing+=' xfwm4'
command -v dbus-daemon >/dev/null || wm_missing+=' dbus-daemon'
xfconfd=$(find_xfconfd) || wm_missing+=' xfconfd'
if [[ -n $wm_missing ]]; then
    [[ $require_wm == true ]] && fail "--require-wm: missing$wm_missing"
    printf 'LIMITATION: window-manager phase not run (missing%s).\n' "$wm_missing"
    wm_result="not run (missing$wm_missing)"
else
    bus="unix:path=$XDG_RUNTIME_DIR/wm-bus"
    cat > wm-bus.conf <<XML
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
    dbus-daemon --config-file=wm-bus.conf --nofork --nopidfile > logs/wm-bus.log 2>&1 &
    children+=("$!")
    await 'private WM D-Bus did not start' test -S "$XDG_RUNTIME_DIR/wm-bus"
    DBUS_SESSION_BUS_ADDRESS="$bus" "$xfconfd" > logs/xfconfd.log 2>&1 &
    children+=("$!")
    DBUS_SESSION_BUS_ADDRESS="$bus" xfwm4 --compositor=off > logs/xfwm4.log 2>&1 &
    children+=("$!")
    wm_ready() { xprop -root _NET_SUPPORTING_WM_CHECK 2>/dev/null | grep -Eq 'window id # 0x[1-9a-f]'; }
    await 'xfwm4 did not publish _NET_SUPPORTING_WM_CHECK' wm_ready
    wm=xfwm4
    await 'stalonetray lost the tray selection under xfwm4' tray_owner
    note "xfwm4 $(xfwm4 --version 2>/dev/null | sed -n 's/.*version \([0-9.]*\).*/\1/p' | head -1) manages the display (compositor off)"

    launch_desktop_entry x11-xfwm4
    parent=$(xwininfo -id "$calculator" -tree | awk '/Parent window id:/ {print $4}')
    root_id=$(xwininfo -root | awk '/Window id:/ {print $4}')
    [[ $parent != "$root_id" ]] || fail 'xfwm4 did not reparent (frame) the calculator'
    note "xfwm4 framed the calculator (parent $parent)"
    active=$(xprop -root _NET_ACTIVE_WINDOW | sed -n 's/.*# \([^,]*\).*/\1/p')
    note "after gtk-launch _NET_ACTIVE_WINDOW=$active calculator=$(printf '0x%x' "$calculator") (focus not asserted)"
    shortcut_cycle x11-xfwm4
    # One more shortcut press, observing activation only.
    (cd "$scratch/tmp" && "${session_env[@]}" timeout -k 2s 15s "$bin") > logs/shortcut-focus.log 2>&1 ||
        fail 'shortcut invocation failed'
    await 'shortcut did not show the calculator under xfwm4' one_calculator
    sleep 0.5
    active=$(xprop -root _NET_ACTIVE_WINDOW | sed -n 's/.*# \([^,]*\).*/\1/p')
    note "after shortcut _NET_ACTIVE_WINDOW=$active calculator=$(printf '0x%x' "$calculator") (focus not asserted)"
    one_process && one_icon || fail 'duplicate process or icon after the extra shortcut'
    quit_from_tray x11-xfwm4
    wm_result='passed'
fi

printf '== summary ==\n'
printf '%d checks passed; backend X11 (Xvfb %s) with stalonetray; bare X11: passed; xfwm4 phase: %s; Wayland: not exercised.\n' \
    "$passed" "$DISPLAY" "$wm_result"
