#!/usr/bin/env bash
# Internal driver: run only on the private Xvfb server created by scripts/check.sh.
set -euo pipefail

gui_dir=$(dirname -- "${BASH_SOURCE[0]}")
source "$gui_dir/x11_smoke.sh"
init_x11 'Session restart' "${1:?expected a path to sumshade}"

close_with_escape() {
    press Escape
    wait_for_exit
}

state_home="$scratch/restarts"
state_file="$state_home/sumshade/session.json"
[[ ! -e "$state_file" ]] || fail 'expected no state for the first launch'
start_app "$state_home"
expect_display 0
press 5 plus 5 plus 2 0
click_key 0 3 # ×
expect_display '5+5+20*'
press 3
expect_display '5+5+20*3'
close_with_escape

start_app "$state_home"
expect_display '5+5+20*3'
press 0
expect_display '5+5+20*30'
click_key 3 3 # =
expect_display 610
close_with_escape

start_app "$state_home"
expect_display 610
press asterisk 2 Return
expect_display 1220
close_with_escape
printf 'Session restart: missing state, full pending expression, and continued result passed.\n'

# History is not visible without a tray. tray_desktop.sh checks its contents
# after reset and restart; this driver checks the displayed calculation.
start_app "$state_home"
expect_display 1220
press minus 2
expect_display '1220-2'
click_key 0 0 # AC, with both a pending operation and nonempty history.
expect_display 0
close_with_escape

start_app "$state_home"
expect_display 0
press 6 Return
expect_display 6
press plus 3 Return asterisk 4
expect_display '9*4'
close_with_escape

start_app "$state_home"
expect_display '9*4'
press Delete
expect_display 0
close_with_escape

start_app "$state_home"
expect_display 0
press 5 Return
expect_display 5
close_with_escape
printf 'Session restart: AC and keyboard Delete both reset across launches.\n'

# A valid session under the old name must not affect a fresh Sumshade launch.
state_home="$scratch/isolation"
state_file="$state_home/sumshade/session.json"
old_state_file="$state_home/quickcalc/session.json"
old_state_original="$scratch/old-session-original.json"
mkdir -p -- "${old_state_file%/*}"
cat > "$old_state_original" <<'JSON'
{
  "version": 1,
  "calculator": {"state": "awaiting-operand", "pending": "multiply", "display": "12.5", "value": "12.5"},
  "recentResults": ["-4", "12.5"]
}
JSON
cp -- "$old_state_original" "$old_state_file"
[[ ! -e "$state_file" ]] || fail 'expected no Sumshade state for the isolation check'
start_app "$state_home"
expect_display 0
press 2 plus 3 Return
expect_display 5
close_with_escape

start_app "$state_home"
expect_display 5
close_with_escape
cmp -s -- "$old_state_original" "$old_state_file" || fail 'old-name state was changed or removed'
printf 'Session restart: started fresh, restored the Sumshade result, and left old-name state unchanged.\n'

state_home="$scratch/legacy"
state_file="$state_home/sumshade/session.json"
mkdir -p -- "${state_file%/*}"
cp -- "$old_state_original" "$state_file"
start_app "$state_home"
expect_display '12.5*'
press 2 equal
expect_display 25
close_with_escape

start_app "$state_home"
expect_display 25
press slash 0 KP_Enter
expect_display '<error>'
close_with_escape

start_app "$state_home"
expect_display '<error>'
close_with_escape
printf 'Session restart: v1 pending calculation loaded and the later error was restored.\n'

state_home="$scratch/malformed"
state_file="$state_home/sumshade/session.json"
mkdir -p -- "${state_file%/*}"
printf '{"version":1,' > "$state_file"
start_app "$state_home"
expect_display 0
press 9 minus 2 Return
expect_display 7
close_with_escape

start_app "$state_home"
expect_display 7
close_with_escape
printf 'Session restart: malformed state recovered and was replaced with usable state.\n'

state_home="$scratch/write-failure"
state_file="$state_home/sumshade/session.json"
mkdir -p -- "$state_file" # A directory in place of the file also blocks writes as root.
start_app "$state_home"
expect_display 0
press 8 slash 2 Return
expect_display 4
close_with_escape
[[ -d "$state_file" ]] || fail 'expected the directory blocking writes to remain intact'

start_app "$state_home"
expect_display 0
close_with_escape
printf 'Session restart: failed writes did not stop calculation or persist it across relaunch.\n'

# Single-instance launch without a tray host: a repeat command (same user,
# runtime directory and display) shows the running calculator and exits.
state_home="$scratch/single-instance"
launch_env() {
    HOME="$scratch/home" XDG_STATE_HOME="$state_home" QT_QPA_PLATFORM=xcb QT_SCALE_FACTOR=1 "$@"
}
visible_windows() {
    xdotool search --all --onlyvisible --name '^Sumshade$' 2>/dev/null || true
}
expect_only_window() {
    local windows
    windows=$(visible_windows)
    [[ "$windows" == "$window" ]] || fail "expected only window $window, found: ${windows//$'\n'/ }"
    [[ "$(xdotool getwindowpid "$window")" == "$app_pid" ]] || fail 'the visible window belongs to another process'
    kill -0 "$app_pid" 2>/dev/null || fail 'the running calculator exited'
}
repeat_launch() {
    local status=0
    launch_env timeout 10s "$app" > "$scratch/repeat.log" 2>&1 || status=$?
    (( status == 0 )) || { cat "$scratch/repeat.log" >&2; fail "repeat launch exited with $status"; }
}

start_app "$state_home"
press 4 plus 4
expect_display '4+4'
repeat_launch
expect_only_window
expect_display '4+4'
press 1 Return
expect_display 45
printf 'Session restart: a repeat launch exited 0 and kept the one visible calculator and its input.\n'

# A killed instance leaves a stale socket and lock; neither may block a new
# primary, which must then answer repeat launches itself.
kill -KILL "$app_pid"
wait "$app_pid" 2>/dev/null || true
app_pid=''
start_app "$state_home"
expect_display 45
repeat_launch
expect_only_window
close_with_escape
[[ -z "$(visible_windows)" ]] || fail 'a window remained after Escape'
printf 'Session restart: stale endpoint after SIGKILL was replaced and normal Escape quit released it.\n'

# Two launches at once: exactly one calculator survives.
launch_env exec "$app" > "$scratch/race-a.log" 2>&1 &
race_a=$!
launch_env exec "$app" > "$scratch/race-b.log" 2>&1 &
race_b=$!
for ((i = 0; i < 100; ++i)); do
    a_alive=false b_alive=false
    kill -0 "$race_a" 2>/dev/null && a_alive=true
    kill -0 "$race_b" 2>/dev/null && b_alive=true
    if [[ $a_alive != "$b_alive" ]]; then break; fi
    "$a_alive" || fail 'both racing launches exited'
    sleep 0.1
done
if "$a_alive"; then app_pid=$race_a loser=$race_b; else app_pid=$race_b loser=$race_a; fi
[[ $a_alive != "$b_alive" ]] || fail 'two racing launches both kept running'
wait "$loser" || fail 'the racing repeat launch did not exit cleanly'
for ((i = 0; i < 50; ++i)); do
    window=$(xdotool search --all --onlyvisible --pid "$app_pid" --name '^Sumshade$' 2>/dev/null) && break
    sleep 0.1
done
[[ "$window" =~ ^[0-9]+$ ]] || fail 'the surviving launch shows no calculator'
geometry=$(xdotool getwindowgeometry --shell "$window")
width=$(sed -n 's/^WIDTH=//p' <<< "$geometry")
height=$(sed -n 's/^HEIGHT=//p' <<< "$geometry")
xdotool windowfocus --sync "$window"
expect_only_window
expect_display 45
close_with_escape
printf 'Session restart: simultaneous launches left one calculator with the restored session.\n'
