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

expect_saved() {
    # There is no history widget. Inspect the file for history and the full
    # reset snapshot; the displayed state and arithmetic are checked via GUI.
    python3 - "$state_file" "$1" "${2-}" <<'PY'
import json
import sys

path, expected_history, mode = sys.argv[1:]
with open(path, encoding="utf-8") as state_file:
    saved = json.load(state_file)
if saved["version"] != 1:
    sys.exit(f"{path}: expected version 1, got {saved['version']!r}")
history = saved["recentResults"]
if history != json.loads(expected_history):
    sys.exit(f"{path}: expected recent results {expected_history}, got {history!r}")
if mode == "reset":
    default = {"state": "value", "pending": "none", "display": "0", "value": "0"}
    if saved["calculator"] != default:
        sys.exit(f"{path}: expected a default calculator snapshot, got {saved['calculator']!r}")
PY
}

state_home="$scratch/restarts"
state_file="$state_home/quickcalc/session.json"
[[ ! -e "$state_file" ]] || fail 'expected no state for the first launch'
start_app "$state_home"
expect_display 0
click_key 1 0 # 7
click_key 2 3 # +
expect_display '7+'
press 8 period
expect_display '7+8.'
close_with_escape

start_app "$state_home"
expect_display '7+8.'
press 5
expect_display '7+8.5'
click_key 3 3 # =
expect_display 15.5
close_with_escape
expect_saved '["15.5"]'

start_app "$state_home"
expect_display 15.5
press asterisk 2 Return
expect_display 31
close_with_escape
# Appending a new result in the fresh process must retain the old one once.
expect_saved '["15.5", "31"]'
printf 'Session restart: missing state, pending arithmetic, and retained results passed.\n'

start_app "$state_home"
expect_display 31
press minus 2
expect_display '31-2'
click_key 0 0 # AC, with both a pending operation and nonempty history.
expect_display 0
close_with_escape
expect_saved '[]' reset

start_app "$state_home"
expect_display 0
press 6 Return
expect_display 6
press plus 3 Return asterisk 4
expect_display '9*4'
close_with_escape
expect_saved '["9"]'

start_app "$state_home"
expect_display '9*4'
press Delete
expect_display 0
close_with_escape
expect_saved '[]' reset

start_app "$state_home"
expect_display 0
press 5 Return
expect_display 5
close_with_escape
expect_saved '[]'
printf 'Session restart: AC and keyboard Delete both reset across launches.\n'

# Seed each Clear test with a fresh copy of the synthetic QuickCalc v1 session.
# Only write to the copy in the retained storage namespace.
legacy_fixture="$gui_dir/fixtures/quickcalc-session-v1.json"
for clear in AC Delete; do
    state_home="$scratch/legacy-$clear"
    state_file="$state_home/quickcalc/session.json"
    mkdir -p -- "${state_file%/*}"
    cp -- "$legacy_fixture" "$state_file"
    start_app "$state_home"
    expect_display '12.5*'
    close_with_escape
    cmp -s -- "$legacy_fixture" "$state_file" || fail 'dismissal modified legacy state'

    start_app "$state_home"
    expect_display '12.5*'
    click_key 3 1 # 2
    expect_display '12.5*2'
    press Return
    expect_display 25
    expect_saved '["-4", "12.5", "25"]'
    press minus 2
    expect_display '25-2'
    case "$clear" in
        AC) click_key 0 0 ;;
        Delete) press Delete ;;
    esac
    expect_display 0
    expect_saved '[]' reset
    close_with_escape

    start_app "$state_home"
    expect_display 0
    expect_saved '[]' reset
    close_with_escape
    printf 'Session restart: Sumshade restored the QuickCalc v1 expression and history; %s cleared both across relaunch.\n' "$clear"
done

state_home="$scratch/malformed"
state_file="$state_home/quickcalc/session.json"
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
expect_saved '["7"]'
printf 'Session restart: malformed state recovered and was replaced with usable state.\n'

state_home="$scratch/write-failure"
state_file="$state_home/quickcalc/session.json"
mkdir -p -- "$state_file" # A directory in place of the file also blocks writes as root.
start_app "$state_home"
expect_display 0
press 8 slash 2 Return
expect_display 4
close_with_escape
[[ -d "$state_file" ]] || fail 'expected the directory blocking writes to remain intact'
printf 'Session restart: calculation and dismissal worked when writes failed.\n'
