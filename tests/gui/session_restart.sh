#!/usr/bin/env bash
# Internal driver: run only on the private Xvfb server created by scripts/check.sh.
set -euo pipefail

source "$(dirname -- "${BASH_SOURCE[0]}")/x11_smoke.sh"
init_x11 'Session restart' "${1:?expected a path to quickcalc}"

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
press 8 period
expect_display 8.
close_with_escape

start_app "$state_home"
expect_display 8.
press 5
click_key 3 3 # =
expect_display 15.5
# Dismiss through the in-app close control (24 px wide, 14 px card margins).
click "$((width - 26))" 26
wait_for_exit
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
expect_display 2
click_key 0 0 # AC, with both a pending operation and nonempty history.
expect_display 0
close_with_escape
expect_saved '[]' reset

start_app "$state_home"
expect_display 0
press 6 Return
expect_display 6
press plus 3 Return asterisk 4
expect_display 4
close_with_escape
expect_saved '["9"]'

start_app "$state_home"
expect_display 4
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
