#!/usr/bin/env bash
# Exercises the install/uninstall lifecycle of a Sumshade Linux archive in
# temporary homes. Usage: lifecycle.sh ARCHIVE real|fixture SCRATCH
#
# "real" expects the actual prebuilt Qt executable and launches it (offscreen)
# from outside any checkout; "fixture" expects the stand-in script written by
# scripts/check-install.sh --fixture and proves only installer behavior.
set -euo pipefail

archive=$1 kind=$2 scratch=$3
here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
exec_parser="$here/desktop_exec.py"
case "$kind" in real|fixture) ;; *) printf 'lifecycle.sh: kind must be real or fixture\n' >&2; exit 2 ;; esac

passed=0
fail() {
    printf 'FAIL: %s\n' "$*" >&2
    if [[ -n "${last_out-}" && -f "$last_out" ]]; then
        printf -- '--- last installer stdout ---\n' >&2; cat -- "$last_out" >&2
        printf -- '--- last installer stderr ---\n' >&2; cat -- "${last_err}" >&2
    fi
    exit 1
}
pass() {
    passed=$((passed + 1))
    printf 'ok %d - %s\n' "$passed" "$*"
}

# Extract into a directory with a space and shell metacharacters in its name.
dl="$scratch/down load \$dir"
mkdir -p -- "$dl"
tar -xzf "$archive" -C "$dl"
tops=("$dl"/*)
(( ${#tops[@]} == 1 )) || fail "archive must have exactly one top-level directory"
pkg=${tops[0]}
name=$(basename -- "$pkg")
[[ "$(basename -- "$archive")" == "$name.tar.gz" ]] || fail "top-level directory $name does not match archive name"
expected_files=$'INSTALL.txt\nSHA256SUMS\nbin/sumshade\ninstall.sh\nshare/applications/sumshade.desktop\nuninstall.sh'
if [[ "$kind" == fixture ]]; then
    expected_files=$'FIXTURE-NOT-FOR-RELEASE\n'"$expected_files"
    [[ "$name" == sumshade-v*-linux-x86_64-FIXTURE-NOT-FOR-RELEASE ]] || fail "fixture archive name: $name"
else
    [[ "$name" =~ ^sumshade-v[0-9]+\.[0-9]+\.[0-9]+-linux-x86_64$ ]] || fail "release archive name: $name"
    [[ ! -e "$pkg/FIXTURE-NOT-FOR-RELEASE" ]] || fail "real archive contains a fixture marker"
fi
actual_files=$(cd -- "$pkg" && find . -mindepth 1 ! -type d -printf '%P\n' | LC_ALL=C sort)
[[ "$actual_files" == "$expected_files" ]] || fail "archive layout:"$'\n'"$actual_files"
[[ -x "$pkg/install.sh" && -x "$pkg/uninstall.sh" && -x "$pkg/bin/sumshade" ]] || fail "archive modes"
(cd -- "$pkg" && sha256sum --check --status --strict SHA256SUMS) || fail "SHA256SUMS"
if command -v desktop-file-validate >/dev/null; then
    desktop-file-validate "$pkg/share/applications/sumshade.desktop" || fail "packaged desktop entry invalid"
fi
pass "archive layout $name"

home_n=0
new_home() {
    home_n=$((home_n + 1))
    h="$scratch/homes/$home_n/home with space \$HOME \"q\" 'a' \\back"
    mkdir -p -- "$scratch/homes/$home_n"
    mkdir -- "$h"
}

# run_tool OUT_STATUS_VAR HOME XDG_DATA_HOME|-unset- SCRIPT
last_out='' last_err='' status=0
run() {
    local home=$1 xdg=$2 script=$3
    local envv=("PATH=/usr/bin:/bin" "HOME=$home" "TMPDIR=$scratch/tmp" LC_ALL=C.UTF-8)
    [[ "$xdg" == -unset- ]] || envv+=("XDG_DATA_HOME=$xdg")
    mkdir -p -- "$scratch/tmp"
    last_out="$scratch/last.out" last_err="$scratch/last.err"
    set +e
    (cd / && env -i "${envv[@]}" "$script") > "$last_out" 2> "$last_err"
    status=$?
    set -e
}
expect_ok() { run "$@"; (( status == 0 )) || fail "expected success: $3 (status $status)"; }
expect_fail() {
    run "$@"
    (( status != 0 )) || fail "expected failure: $3"
    ! grep -q 'Sumshade installed\|Sumshade uninstalled\|reinstalled' "$last_out" || fail "failure printed a success message"
}

snapshot() {
    (cd -- "$1" && find . -mindepth 1 -printf '%P\t%y\t%m\t%l\n' | LC_ALL=C sort &&
        find . -type f -exec sha256sum -- {} + | LC_ALL=C sort)
}

desktop_argv() { python3 "$exec_parser" "$1"; }

check_installed() {
    local home=$1 data=$2 bin="$1/.local/bin/sumshade" desk="$2/applications/sumshade.desktop" argv
    [[ -f "$bin" && ! -L "$bin" && -x "$bin" ]] || fail "missing executable $bin"
    cmp -s -- "$bin" "${3:-$pkg}/bin/sumshade" || fail "installed executable differs from archive"
    [[ -f "$desk" && ! -L "$desk" ]] || fail "missing desktop entry $desk"
    [[ -f "$data/sumshade-installer/manifest" && -x "$data/sumshade-installer/uninstall.sh" ]] || fail "missing manifest/uninstaller"
    if command -v desktop-file-validate >/dev/null; then
        desktop-file-validate "$desk" || fail "installed desktop entry invalid: $(grep '^Exec=' "$desk")"
    fi
    argv=$(desktop_argv "$desk") || fail "Exec unparsable: $(grep '^Exec=' "$desk")"
    [[ "$argv" == "$bin" ]] || fail "Exec resolves to '$argv', expected '$bin'"
    grep -vx 'Exec=.*' "$desk" | cmp -s - <(grep -vx 'Exec=.*' "$pkg/share/applications/sumshade.desktop") ||
        fail "desktop entry differs from the packaged one beyond Exec"
}

check_absent() {
    local home=$1 data=$2
    [[ ! -e "$home/.local/bin/sumshade" && ! -L "$home/.local/bin/sumshade" ]] || fail "executable left behind"
    [[ ! -e "$data/applications/sumshade.desktop" && ! -L "$data/applications/sumshade.desktop" ]] || fail "desktop entry left behind"
    [[ ! -e "$data/sumshade-installer/manifest" ]] || fail "manifest left behind"
    [[ ! -e "$data/sumshade-installer/uninstall.sh" ]] || fail "uninstaller left behind"
}

# --- default XDG, path with spaces, install / reinstall / uninstall --------
new_home
expect_ok "$h" -unset- "$pkg/install.sh"
grep -q 'Sumshade installed' "$last_out" || fail "install message"
check_installed "$h" "$h/.local/share"
pass "install with default data home (XDG_DATA_HOME unset)"
before=$(snapshot "$h")
expect_ok "$h" -unset- "$pkg/install.sh"
grep -q 'reinstalled' "$last_out" || fail "reinstall message"
[[ "$(snapshot "$h")" == "$before" ]] || fail "reinstall changed the tree"
check_installed "$h" "$h/.local/share"
pass "reinstall is idempotent"
expect_ok "$h" -unset- "$h/.local/share/sumshade-installer/uninstall.sh"
grep -q 'Sumshade uninstalled' "$last_out" || fail "uninstall message"
check_absent "$h" "$h/.local/share"
[[ -d "$h/.local/bin" && -d "$h/.local/share/applications" ]] || fail "uninstall removed shared directories"
[[ ! -e "$h/.local/share/sumshade-installer" ]] || fail "empty installer directory kept"
pass "installed uninstaller removes owned files only"
expect_ok "$h" -unset- "$pkg/uninstall.sh"
grep -q 'not installed' "$last_out" || fail "repeat uninstall message"
pass "repeat uninstall reports nothing to remove"
expect_ok "$h" -unset- "$pkg/install.sh"
expect_ok "$h" -unset- "$pkg/uninstall.sh"
check_absent "$h" "$h/.local/share"
pass "install again and uninstall from the archive copy"

# --- empty / relative XDG_DATA_HOME fall back to the default ---------------
for xdg in '' 'relative/data'; do
    new_home
    expect_ok "$h" "$xdg" "$pkg/install.sh"
    check_installed "$h" "$h/.local/share"
    [[ ! -e "$h/relative" && ! -e "/relative" ]] || fail "relative XDG_DATA_HOME was used"
    expect_ok "$h" "$xdg" "$pkg/uninstall.sh"
    check_absent "$h" "$h/.local/share"
    pass "XDG_DATA_HOME='$xdg' uses the default data home"
done

# --- custom absolute XDG_DATA_HOME with spaces -----------------------------
new_home
xdg="$scratch/xdg data/with \"odd\" \$chars 100%"
expect_ok "$h" "$xdg" "$pkg/install.sh"
check_installed "$h" "$xdg"
[[ ! -e "$h/.local/share/applications/sumshade.desktop" ]] || fail "desktop entry also put in default location"
pass "custom absolute XDG_DATA_HOME"
before=$(snapshot "$h")
expect_fail "$h" -unset- "$pkg/uninstall.sh"
grep -q 'not recorded as installed' "$last_err" || fail "mismatched-XDG uninstall message"
[[ "$(snapshot "$h")" == "$before" ]] || fail "mismatched-XDG uninstall changed files"
check_installed "$h" "$xdg"
pass "uninstall with a different XDG_DATA_HOME refuses and removes nothing"
expect_ok "$h" "$xdg" "$xdg/sumshade-installer/uninstall.sh"
check_absent "$h" "$xdg"
pass "uninstall with the matching XDG_DATA_HOME"

# --- preservation of unrelated files and session/history ------------------
new_home
mkdir -p -- "$h/.local/bin" "$h/.local/share/applications" "$h/.local/state/sumshade" \
    "$h/.local/share/sumshade" "$h/.local/share/sumshade-installer" "$h/.config"
printf 'session\n' > "$h/.local/state/sumshade/session.json"
printf 'history 1+1=2\n' > "$h/.local/state/sumshade/history"
printf 'app data\n' > "$h/.local/share/sumshade/keep"
printf 'user note\n' > "$h/.local/share/sumshade-installer/my-note"
printf '#!/bin/sh\n' > "$h/.local/bin/other-tool"; chmod 755 "$h/.local/bin/other-tool"
cp -- "$pkg/share/applications/sumshade.desktop" "$h/.local/share/applications/other.desktop"
ln -s other-tool "$h/.local/bin/sumshade-link"
before=$(snapshot "$h")
expect_ok "$h" -unset- "$pkg/install.sh"
check_installed "$h" "$h/.local/share"
expect_ok "$h" -unset- "$pkg/install.sh"
expect_ok "$h" -unset- "$h/.local/share/sumshade-installer/uninstall.sh"
grep -q 'kept .*sumshade-installer' "$last_out" || fail "kept-directory message"
[[ "$(snapshot "$h")" == "$before" ]] || fail "unrelated files, session or history changed:"$'\n'"$(diff <(printf '%s\n' "$before") <(snapshot "$h"))"
pass "install/reinstall/uninstall preserve unrelated files, session and history"

# --- initially empty pre-existing installer directory is never removed ----
for which in default custom; do
    new_home
    if [[ "$which" == default ]]; then xdg=-unset-; data="$h/.local/share"; else xdg="$h/my xdg data"; data="$xdg"; fi
    mkdir -p -- "$data/sumshade-installer" "$data/applications" "$h/.local/bin"
    before=$(snapshot "$h")
    expect_ok "$h" "$xdg" "$pkg/install.sh"
    check_installed "$h" "$data"
    grep -q '^dir	meta	preexisting$' "$data/sumshade-installer/manifest" || fail "preexisting provenance not recorded"
    expect_ok "$h" "$xdg" "$pkg/install.sh"
    grep -q 'reinstalled' "$last_out" || fail "reinstall message (empty pre-existing dir)"
    grep -q '^dir	meta	preexisting$' "$data/sumshade-installer/manifest" || fail "provenance lost on reinstall"
    expect_ok "$h" "$xdg" "$data/sumshade-installer/uninstall.sh"
    check_absent "$h" "$data"
    [[ -d "$data/sumshade-installer" && ! -L "$data/sumshade-installer" ]] || fail "pre-existing empty installer directory removed"
    [[ -z "$(ls -A -- "$data/sumshade-installer")" ]] || fail "pre-existing installer directory not left empty"
    grep -q 'kept .*sumshade-installer because it existed before' "$last_out" || fail "kept pre-existing directory message"
    [[ "$(snapshot "$h")" == "$before" ]] || fail "empty pre-existing dir: tree changed"
    # A later fresh install into the same (now our-history-free) directory still treats it as pre-existing.
    expect_ok "$h" "$xdg" "$pkg/install.sh"
    expect_ok "$h" "$xdg" "$pkg/uninstall.sh"
    [[ -d "$data/sumshade-installer" ]] || fail "pre-existing empty installer directory removed on second cycle"
    pass "initially empty pre-existing installer directory kept through install/reinstall/uninstall ($which data home)"
done

# Directory created by the installer: provenance survives reinstall and it is removed.
new_home
expect_ok "$h" -unset- "$pkg/install.sh"
grep -q '^dir	meta	created$' "$h/.local/share/sumshade-installer/manifest" || fail "created provenance not recorded"
expect_ok "$h" -unset- "$pkg/install.sh"
grep -q '^dir	meta	created$' "$h/.local/share/sumshade-installer/manifest" || fail "created provenance lost on reinstall"
expect_ok "$h" -unset- "$pkg/uninstall.sh"
[[ ! -e "$h/.local/share/sumshade-installer" ]] || fail "installer-created directory kept"
pass "installer-created directory keeps provenance through reinstall and is removed"

# Manifest without provenance (unknown): keep the directory conservatively.
new_home
expect_ok "$h" -unset- "$pkg/install.sh"
m="$h/.local/share/sumshade-installer/manifest"
grep -v '^dir	' "$m" > "$m.tmp" && mv -f -- "$m.tmp" "$m"
expect_ok "$h" -unset- "$pkg/install.sh"
grep -q '^dir	' "$m" && fail "unknown provenance was upgraded on reinstall"
expect_ok "$h" -unset- "$pkg/uninstall.sh"
check_absent "$h" "$h/.local/share"
[[ -d "$h/.local/share/sumshade-installer" ]] || fail "directory of unknown provenance removed"
grep -q 'did not record creating it' "$last_out" || fail "unknown provenance message"
pass "unknown directory provenance is kept"

# --- collisions before install ---------------------------------------------
collide() {
    local label=$1 setup=$2 before
    new_home
    mkdir -p -- "$h/.local/bin" "$h/.local/share/applications" "$h/elsewhere"
    printf 'precious\n' > "$h/elsewhere/target"
    (cd -- "$h" && eval "$setup")
    before=$(snapshot "$h")
    expect_fail "$h" -unset- "$pkg/install.sh"
    grep -q 'no files were changed' "$last_err" || fail "$label: missing no-change notice"
    [[ "$(snapshot "$h")" == "$before" ]] || fail "$label: install changed files"
    expect_fail "$h" -unset- "$pkg/uninstall.sh"
    [[ "$(snapshot "$h")" == "$before" ]] || fail "$label: uninstall changed files"
    pass "collision refused without changes: $label"
}
collide 'unrelated executable' 'printf "mine\n" > .local/bin/sumshade; chmod 755 .local/bin/sumshade'
collide 'identical copy not installed by us' 'cp -- "$pkg/bin/sumshade" .local/bin/sumshade'
collide 'unrelated desktop entry' 'printf "[Desktop Entry]\n" > .local/share/applications/sumshade.desktop'
collide 'symlinked executable' 'ln -s "$PWD/elsewhere/target" .local/bin/sumshade'
collide 'dangling symlinked executable' 'ln -s "$PWD/elsewhere/missing" .local/bin/sumshade'
collide 'symlinked desktop entry' 'ln -s "$PWD/elsewhere/target" .local/share/applications/sumshade.desktop'
collide 'directory at executable path' 'mkdir .local/bin/sumshade'
collide 'symlinked installer directory' 'ln -s "$PWD/elsewhere" .local/share/sumshade-installer'
collide 'foreign uninstaller name' 'mkdir -p .local/share/sumshade-installer && printf x > .local/share/sumshade-installer/uninstall.sh'
collide 'bogus manifest' 'mkdir -p .local/share/sumshade-installer && printf "hello\n" > .local/share/sumshade-installer/manifest'
collide 'symlinked manifest' 'mkdir -p .local/share/sumshade-installer && ln -s "$PWD/elsewhere/target" .local/share/sumshade-installer/manifest'

# --- replacements after install --------------------------------------------
replaced() {
    local label=$1 change=$2 before
    new_home
    mkdir -p -- "$h/elsewhere"
    printf 'precious\n' > "$h/elsewhere/target"
    expect_ok "$h" -unset- "$pkg/install.sh"
    (cd -- "$h" && eval "$change")
    before=$(snapshot "$h")
    expect_fail "$h" -unset- "$pkg/install.sh"
    [[ "$(snapshot "$h")" == "$before" ]] || fail "$label: reinstall changed files"
    expect_fail "$h" -unset- "$pkg/uninstall.sh"
    [[ "$(snapshot "$h")" == "$before" ]] || fail "$label: uninstall changed files"
    expect_fail "$h" -unset- "$h/.local/share/sumshade-installer/uninstall.sh"
    [[ "$(snapshot "$h")" == "$before" ]] || fail "$label: installed uninstaller changed files"
    pass "replaced entry refused by reinstall and uninstall: $label"
}
replaced 'executable edited' 'printf "edited\n" >> .local/bin/sumshade'
replaced 'executable replaced by symlink' 'rm .local/bin/sumshade && ln -s "$PWD/elsewhere/target" .local/bin/sumshade'
replaced 'desktop entry edited' 'printf "X-User=1\n" >> .local/share/applications/sumshade.desktop'
replaced 'desktop entry replaced by symlink' 'rm .local/share/applications/sumshade.desktop && ln -s "$PWD/elsewhere/target" .local/share/applications/sumshade.desktop'

# --- files the user removed are simply skipped -----------------------------
new_home
expect_ok "$h" -unset- "$pkg/install.sh"
rm -- "$h/.local/bin/sumshade"
expect_ok "$h" -unset- "$pkg/install.sh"
check_installed "$h" "$h/.local/share"
rm -- "$h/.local/share/applications/sumshade.desktop"
expect_ok "$h" -unset- "$pkg/uninstall.sh"
check_absent "$h" "$h/.local/share"
pass "reinstall restores and uninstall skips user-removed files"

# --- upgrade to a different build -----------------------------------------
new_home
expect_ok "$h" -unset- "$pkg/install.sh"
upg="$scratch/upgrade dir/$name"
mkdir -p -- "$(dirname -- "$upg")"
cp -a -- "$pkg" "$upg"
printf '\n# upgraded build\n' >> "$upg/bin/sumshade"
(cd -- "$upg" && sha256sum -- bin/sumshade share/applications/sumshade.desktop install.sh uninstall.sh > SHA256SUMS)
expect_ok "$h" -unset- "$upg/install.sh"
grep -q 'Sumshade installed' "$last_out" || fail "upgrade message"
check_installed "$h" "$h/.local/share" "$upg"
expect_ok "$h" -unset- "$pkg/uninstall.sh"
check_absent "$h" "$h/.local/share"
pass "upgrade replaces owned files and stays uninstallable"

# --- refusals that change nothing -----------------------------------------
new_home
cp -a -- "$pkg" "$scratch/corrupt"
printf 'x' >> "$scratch/corrupt/bin/sumshade"
before=$(snapshot "$h")
expect_fail "$h" -unset- "$scratch/corrupt/install.sh"
grep -q SHA256SUMS "$last_err" || fail "corrupt archive message"
[[ "$(snapshot "$h")" == "$before" ]] || fail "corrupt archive changed files"
pass "corrupted archive refused"
expect_fail "$scratch/homes/missing" -unset- "$pkg/install.sh"
expect_fail "relative/home" -unset- "$pkg/install.sh"
nl_home="$scratch/homes/new"$'\n'"line"
mkdir -p -- "$nl_home"
expect_fail "$nl_home" -unset- "$pkg/install.sh"
grep -q 'control characters' "$last_err" || fail "newline HOME message"
[[ -z "$(ls -A -- "$nl_home")" ]] || fail "newline HOME was modified"
pct_home="$scratch/homes/100% home"
mkdir -p -- "$pct_home"
expect_fail "$pct_home" -unset- "$pkg/install.sh"
grep -q "contains '%'" "$last_err" || fail "percent HOME message"
[[ -z "$(ls -A -- "$pct_home")" ]] || fail "percent HOME was modified"
pass "missing, relative, newline and percent HOME refused"
if (( EUID != 0 )); then
    new_home
    mkdir -p -- "$h/.local/share/applications"
    chmod 555 "$h/.local/share/applications"
    before=$(snapshot "$h")
    expect_fail "$h" -unset- "$pkg/install.sh"
    grep -q 'not writable' "$last_err" || fail "read-only message"
    [[ "$(snapshot "$h")" == "$before" ]] || fail "read-only applications dir: files changed"
    chmod 755 "$h/.local/share/applications"
    expect_ok "$h" -unset- "$pkg/install.sh"
    check_installed "$h" "$h/.local/share"
    pass "unwritable applications directory refused up front, then installs"
else
    printf 'skip - unwritable directory case (running as root)\n'
fi

# --- launching the installed program from outside any checkout ------------
new_home
expect_ok "$h" -unset- "$pkg/install.sh"
bin="$h/.local/bin/sumshade"
desk="$h/.local/share/applications/sumshade.desktop"
mapfile -d '' -t argv < <(desktop_argv "$desk")
if [[ "$kind" == fixture ]]; then
    log="$h/fixture-launches.log"
    (cd / && env -i PATH=/usr/bin:/bin "HOME=$h" "$bin")
    (cd / && env -i PATH=/usr/bin:/bin "HOME=$h" "${argv[@]}")
    [[ "$(grep -cxF "fixture-launch $bin" "$log")" == 2 ]] || fail "fixture launches not recorded"
    if command -v gio >/dev/null && gio help launch >/dev/null 2>&1; then
        (cd / && env -i PATH=/usr/bin:/bin "HOME=$h" DBUS_SESSION_BUS_ADDRESS=disabled: gio launch "$desk") ||
            fail "gio launch failed"
        for _ in $(seq 50); do
            [[ "$(grep -cxF "fixture-launch $bin" "$log")" == 3 ]] && break
            sleep 0.1
        done
        [[ "$(grep -cxF "fixture-launch $bin" "$log")" == 3 ]] || fail "gio launch did not run $bin"
        pass "fixture stand-in launched directly, via parsed Exec and via gio launch (FIXTURE, not the app)"
    else
        pass "fixture stand-in launched directly and via parsed Exec (gio launch unavailable; FIXTURE, not the app)"
    fi
else
    launch_real() {
        local label=$1; shift
        local rt="$scratch/runtime-$RANDOM" pid err="$scratch/launch.err"
        mkdir -m 700 -- "$rt"
        (cd / && exec env -i PATH=/usr/bin:/bin "HOME=$h" "XDG_RUNTIME_DIR=$rt" \
            QT_QPA_PLATFORM=offscreen DBUS_SESSION_BUS_ADDRESS=disabled: "$@") > /dev/null 2> "$err" &
        pid=$!
        sleep 3
        if ! kill -0 "$pid" 2>/dev/null; then
            wait "$pid" || true
            cat -- "$err" >&2
            fail "$label: installed sumshade exited early"
        fi
        kill -TERM "$pid"; wait "$pid" || true
        pass "real sumshade starts from / via $label (offscreen)"
    }
    launch_real 'installed executable' "$bin"
    launch_real 'desktop Exec argv' "${argv[@]}"
fi

printf '%d lifecycle checks passed (%s archive)\n' "$passed" "$kind"
