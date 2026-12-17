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
    # Inspect the full stored history and reset snapshot; the display and
    # arithmetic are checked through the calculator window.
    python3 - "$state_file" "$1" "${2-}" <<'PY'
import json
import sys

path, expected_history, mode = sys.argv[1:]
with open(path, encoding="utf-8") as state_file:
    saved = json.load(state_file)
if saved["version"] != 2:
    sys.exit(f"{path}: expected version 2, got {saved['version']!r}")
history = saved["recentHistory"]
if history != json.loads(expected_history):
    sys.exit(f"{path}: expected recent history {expected_history}, got {history!r}")
if mode == "reset":
    default = {"state": "value", "pending": "none", "display": "0", "value": "0", "prefix": []}
    if saved["calculator"] != default:
        sys.exit(f"{path}: expected a default calculator snapshot, got {saved['calculator']!r}")
PY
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
expect_saved '[]' # No intermediate results, even after writing the pending expression.

start_app "$state_home"
expect_display '5+5+20*3'
press 0
expect_display '5+5+20*30'
click_key 3 3 # =
expect_display 610
close_with_escape
expect_saved '[{"expression":"5+5+20*30","result":"610"}]'

start_app "$state_home"
expect_display 610
press asterisk 2 Return
expect_display 1220
close_with_escape
# Appending a pair in the fresh process must retain the old one exactly once.
expect_saved '[{"expression":"5+5+20*30","result":"610"},{"expression":"610*2","result":"1220"}]'
printf 'Session restart: missing state, full pending expression, and retained pairs passed.\n'

start_app "$state_home"
expect_display 1220
press minus 2
expect_display '1220-2'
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
expect_saved '[{"expression":"6+3","result":"9"}]'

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
expect_saved '[{"expression":"2+3","result":"5"}]'
cmp -s -- "$old_state_original" "$old_state_file" || fail 'old-name state was changed or removed'
printf 'Session restart: started fresh, saved only Sumshade pairs, and left old-name state unchanged.\n'

state_home="$scratch/legacy"
state_file="$state_home/sumshade/session.json"
mkdir -p -- "${state_file%/*}"
cp -- "$old_state_original" "$state_file"
start_app "$state_home"
expect_display '12.5*'
press 2 equal
expect_display 25
close_with_escape
legacy_and_pair='[{"result":"-4"},{"result":"12.5"},{"expression":"12.5*2","result":"25"}]'
expect_saved "$legacy_and_pair"

start_app "$state_home"
expect_display 25
press slash 0 KP_Enter
expect_display '<error>'
close_with_escape
expect_saved "$legacy_and_pair"
printf 'Session restart: v1 results migrated without expressions and failed evaluation added no pair.\n'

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
expect_saved '[{"expression":"9-2","result":"7"}]'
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
