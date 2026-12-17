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
