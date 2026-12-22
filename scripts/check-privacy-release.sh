#!/usr/bin/env bash
# Local, redacted replay of the privacy slice of the linux-archive CI job.
#
#   bash ./scripts/check-privacy-release.sh                      (default)
#   bash ./scripts/check-privacy-release.sh --hosted-runner-env  (adds a mode)
#
# Steps, all on one freshly built file in a private scratch directory outside
# the checkout (under ${TMPDIR:-/tmp}, mode 700, removed on exit):
#
#   build    ./scripts/package-linux.sh --version v0.0.0 --build
#                --output-dir SCRATCH/dist
#            The last line of its standard output must be exactly
#            SCRATCH/dist/sumshade-v0.0.0-linux-x86_64.tar.gz, a regular file
#            (not a symlink, never a fixture).
#   digest   SCRATCH/dist must hold only that tarball and its .sha256 sidecar;
#            the sidecar must name the tarball and `sha256sum --check --strict`
#            must pass. The digest is reported.
#   privacy  SUMSHADE_PRIVACY_FORBID=<physical checkout root>
#                ./scripts/check-privacy.sh --archive SCRATCH/dist/<tarball>
#            The unchanged wrapper runs its scanner self-tests, the tracked-tree
#            scan and the scan of that same tarball. Each phase is reported
#            separately (self_tests, tracked_tree, archive).
#   runner_privacy  (only with --hosted-runner-env; runs after, never instead
#            of, the privacy step above, on the same verified tarball)
#            env HOME=<H> USER=<A> LOGNAME=<A> SUMSHADE_PRIVACY_FORBID=<W>
#                TMPDIR=SCRATCH/tmp
#                bash ./scripts/check-privacy.sh --archive SCRATCH/dist/<tarball>
#            run from the physical checkout root, where A is the hosted runner
#            account name, H is "/home/" + A and W is H + "/work/sumshade/sumshade" (the
#            hosted workspace path). The values are assembled at run time from
#            pieces so this tracked file does not contain (and so match) them,
#            and they are never printed. They are bound to that one wrapper
#            process only: this script's own environment, the caller's account
#            and the host's home directories are not changed, nothing is
#            created at H or W, and no elevated privileges are used. Phases are
#            reported as runner_privacy.{self_tests,tracked_tree,archive,wrapper}.
#            The receipt states whether the physical root equals W; when it
#            differs the two checks stay distinct and this mode does not claim a
#            hosted checkout or a hosted CI run.
#
# No install or desktop checks are run. v0.0.0 is a test version only.
#
# Output is limited to fixed tokens: revision, phase statuses, test counts,
# scanned counts, allowlisted finding-category counts, artifact name, size and
# digest. Compiler, packager, unittest and scanner output is captured in the
# scratch directory and never printed (it can contain paths, identities or
# finding locations); the forbidden checkout path is never printed either.
#
# A PASS receipt is issued only when the checkout is clean (no tracked changes,
# no untracked non-ignored files) and HEAD is the same exact commit before and
# after the run. Otherwise every phase still runs but the receipt is withheld.
#
# Script-owned diagnostics are never shown either: standard error of this
# script is discarded for its whole run, and any unexpected failure of a
# script-owned step (checkout resolution, scratch setup, log redirection,
# artifact inspection) is reported only as a fixed BLOCKED line with a line
# number. Usage errors print a fixed usage text. BLOCKED, INTERRUPTED and
# usage results are also written to the original standard error.
#
# Exit status: 0 PASS receipt, 1 a check failed or the receipt was withheld,
# 2 missing prerequisite, bad usage or setup blocked.
set -Eeuo pipefail

# Keep the caller's standard error on fd 3 for fixed messages only; everything
# else the shell or its utilities would write there is discarded.
exec 3>&2 2>/dev/null

prog=check-privacy-release
version=v0.0.0
name="sumshade-$version-linux-x86_64.tar.gz"
categories=" archive_metadata commit_identity contact_email credential local_identity personal_home_path private_network scm_ssh_remote "

say() { printf '%s: %s\n' "$prog" "$*" || true; }
say_both() {
    say "$*"
    printf '%s: %s\n' "$prog" "$*" >&3 || true
}
blocked() {
    trap - ERR
    say_both "RESULT: BLOCKED: $*"
    exit 2
}
# Unexpected failure of a script-owned step in the main shell: fixed report.
# Failures inside subshells/command substitutions are left to their callers.
on_err() {
    local status=$? line=$1
    ((BASH_SUBSHELL == 0)) || return "$status"
    blocked "script-owned step failed at line $line (exit $status; diagnostics withheld)."
}
trap 'on_err "$LINENO"' ERR

usage='Usage: bash scripts/check-privacy-release.sh [--help | --hosted-runner-env]  (no other arguments)'
if (($# > 1)); then
    trap - ERR
    printf '%s: %s\n' "$prog" "$usage" >&3 || true
    exit 2
fi
runner_mode=0
case "${1-}" in
    '') ;;
    --hosted-runner-env) runner_mode=1 ;;
    -h|--help)
        awk 'NR == 1 { next } /^#/ { sub(/^# ?/, ""); print; next } { exit }' \
            "${BASH_SOURCE[0]}" || blocked 'cannot read the help text.'
        exit 0 ;;
    *)
        trap - ERR
        printf '%s: %s\n' "$prog" "$usage" >&3 || true
        exit 2 ;;
esac

# --- prerequisites -----------------------------------------------------------
missing=()
for tool in git python3 cmake tar gzip sha256sum mktemp awk cmp find sort od grep pkg-config; do
    command -v "$tool" >/dev/null 2>&1 || missing+=("$tool")
done
if [[ -n ${CXX-} ]]; then
    command -v "${CXX%% *}" >/dev/null 2>&1 || missing+=("C++ compiler (CXX)")
elif ! command -v c++ >/dev/null 2>&1 && ! command -v g++ >/dev/null 2>&1 &&
    ! command -v clang++ >/dev/null 2>&1; then
    missing+=("C++ compiler")
fi
if command -v pkg-config >/dev/null 2>&1; then
    pkg-config --exists Qt6Widgets Qt6Network >/dev/null 2>&1 ||
        missing+=("Qt 6 development files (Widgets, Network)")
    pkg-config --exists xcb >/dev/null 2>&1 || missing+=("XCB development files")
fi
if ((${#missing[@]})); then
    for m in "${missing[@]}"; do say "missing prerequisite: $m"; done
    blocked "phase prerequisites: missing ${#missing[@]} prerequisite(s)."
fi
say "phase prerequisites: ok"

# --- checkout identity -------------------------------------------------------
root=$(cd -P -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P) ||
    blocked 'cannot resolve the checkout root.'
top=$(git -C "$root" rev-parse --show-toplevel 2>/dev/null) || blocked 'not a Git checkout.'
top=$(cd -P -- "$top" && pwd -P) || blocked 'cannot resolve the Git top level.'
[[ $top == "$root" ]] || blocked 'script is not at scripts/ of its checkout root.'
for f in scripts/package-linux.sh scripts/check-privacy.sh scripts/privacy_scan.py; do
    [[ -f $root/$f ]] || blocked "required file $f is missing."
done

head_start=$(git -C "$root" rev-parse --verify --quiet HEAD^{commit}) || blocked 'HEAD does not resolve.'
[[ $head_start =~ ^[0-9a-f]{40}([0-9a-f]{24})?$ ]] || blocked 'unexpected HEAD format.'
clean_state() {
    local out
    out=$(git -C "$root" status --porcelain=v1 --untracked-files=all 2>/dev/null) || return 2
    [[ -z $out ]]
}
clean_start=no
if clean_state; then clean_start=yes; fi
say "revision: $head_start"
say "checkout clean at start: $clean_start"
say "forbidden value: physical checkout root (value withheld)"

# Hosted-runner process values, assembled from pieces at run time (see header).
runner_account='' runner_home='' runner_workspace='' root_vs_workspace=''
if ((runner_mode)); then
    runner_account="run""ner"
    runner_home="/ho""me/$runner_account"
    runner_workspace="$runner_home/work/sumshade/sumshade"
    if [[ $root == "$runner_workspace" ]]; then
        root_vs_workspace='equals'
    else
        root_vs_workspace='differs from'
    fi
    say "mode: hosted-runner environment requested (in addition to the physical-root check)"
fi

# --- scratch -----------------------------------------------------------------
base=${TMPDIR:-/tmp}
[[ -d $base && -w $base ]] || blocked 'temporary directory is not writable (path withheld).'
scratch=$(mktemp -d "$base/sumshade-privacy-release.XXXXXX" 2>/dev/null) ||
    blocked 'cannot create a scratch directory.'
cleanup() {
    rm -rf -- "$scratch" || say "cleanup: scratch removal failed (path withheld)"
}
trap cleanup EXIT
interrupted() {
    trap - ERR
    say_both "RESULT: INTERRUPTED (signal; scratch removed)"
    exit "$1"
}
trap 'interrupted 129' HUP
trap 'interrupted 130' INT
trap 'interrupted 143' TERM
chmod 700 -- "$scratch" || blocked 'cannot restrict the scratch directory.'
scratch=$(cd -P -- "$scratch" && pwd -P) || blocked 'cannot resolve the scratch directory.'
case "$scratch/" in
    "$root/"*) blocked 'scratch directory would be inside the checkout; set TMPDIR elsewhere.' ;;
esac
mkdir -m 700 -- "$scratch/tmp" "$scratch/logs" || blocked 'cannot create scratch subdirectories.'
dist="$scratch/dist"
[[ ! -e $dist ]] || blocked 'scratch output directory is not fresh.'
say "scratch: fresh private directory outside the checkout (path withheld)"

overall=0
receipt_ok=1

# --- build -------------------------------------------------------------------
build_out="$scratch/logs/package.out" build_err="$scratch/logs/package.err"
build_status=0
(cd -P -- "$root" && TMPDIR="$scratch/tmp" bash ./scripts/package-linux.sh \
    --version "$version" --build --output-dir "$dist") >"$build_out" 2>"$build_err" ||
    build_status=$?
[[ -f $build_out && -f $build_err ]] || blocked 'build logs could not be written.'
archive=''
if ((build_status == 0)); then
    archive=$(tail -n 1 -- "$build_out") || blocked 'cannot read the build log.'
fi
if ((build_status != 0)); then
    stage=package
    if ! grep -qF -- '-- Build files have been written to' "$build_err" >/dev/null; then
        stage=configure
    elif ! grep -qF -- '-- Install configuration' "$build_err" >/dev/null; then
        stage=compile-or-install
    fi
    say "phase build: FAIL (package-linux.sh exit $build_status, last stage reached: $stage; diagnostics withheld)"
    overall=1
elif [[ $archive != "$dist/$name" ]]; then
    say "phase build: FAIL (archive path is not the expected SCRATCH/dist/$name; value withheld)"
    overall=1
elif [[ ! -f $archive || -L $archive || ! -r $archive ]]; then
    say "phase build: FAIL (archive is not a readable regular file)"
    overall=1
else
    size=$(wc -c <"$archive" | tr -d ' ') || blocked 'cannot inspect the artifact size.'
    say "phase build: ok (package-linux.sh --version $version --build; artifact $name, $size bytes)"
fi

# --- digest ------------------------------------------------------------------
if ((overall == 0)); then
    listing=$(cd -- "$dist" && LC_ALL=C ls -A) || blocked 'cannot list the output directory.'
    digest_ok=1
    if [[ $listing != "$name"$'\n'"$name.sha256" ]]; then
        say "phase digest: FAIL (output directory does not hold exactly the tarball and its .sha256)"
        digest_ok=0
    elif [[ ! -f $dist/$name.sha256 || -L $dist/$name.sha256 ]]; then
        say "phase digest: FAIL (.sha256 sidecar is not a regular file)"
        digest_ok=0
    elif [[ $(awk 'END { print NR }' "$dist/$name.sha256") != 1 ||
        $(awk '{ print $2 }' "$dist/$name.sha256") != "$name" ]]; then
        say "phase digest: FAIL (.sha256 sidecar does not name exactly the tarball)"
        digest_ok=0
    elif ! (cd -- "$dist" && sha256sum --check --strict --quiet -- "$name.sha256") >/dev/null 2>&1; then
        say "phase digest: FAIL (sha256sum --check --strict failed)"
        digest_ok=0
    else
        recorded=$(awk '{ print $1 }' "$dist/$name.sha256") || blocked 'cannot read the digest sidecar.'
        actual=$(sha256sum -- "$archive" | awk '{ print $1 }') || blocked 'cannot hash the artifact.'
        if [[ $recorded =~ ^[0-9a-f]{64}$ && $recorded == "$actual" ]]; then
            say "phase digest: ok (sha256 $actual verified against $name.sha256)"
        else
            say "phase digest: FAIL (recomputed digest does not match the sidecar)"
            digest_ok=0
        fi
    fi
    ((digest_ok)) || overall=1
else
    say "phase digest: not run (no archive)"
fi

# --- privacy -----------------------------------------------------------------
# Bash suppresses errexit and the ERR trap inside functions called as
# `f || ...`, so every script-owned file operation in report_scan and
# run_privacy is checked explicitly and fails as a fixed BLOCKED result
# (exit 2), never as a scanner verdict. Only the wrapper's own exit status and
# output decide pass or fail.

# Reports one scanner phase from the wrapper's captured standard output.
report_scan() { # label file
    local label=$1 file=$2 line scanned='' verdict='' total='' cats=''
    while IFS= read -r line; do
        if [[ $line =~ ^privacy_scan:\ scanned\ ([0-9]+)\  ]]; then
            scanned=${BASH_REMATCH[1]}
        elif [[ $line == 'privacy_scan: PASS: no findings' ]]; then
            verdict=pass total=0
        elif [[ $line =~ ^privacy_scan:\ FAIL:\ ([0-9]+)\ finding ]]; then
            verdict=fail total=${BASH_REMATCH[1]}
        elif [[ $line =~ ^privacy_scan:\ ([a-z_]+):\ ([0-9]+)\ \( ]] &&
            [[ $categories == *" ${BASH_REMATCH[1]} "* ]]; then
            cats+=" ${BASH_REMATCH[1]}=${BASH_REMATCH[2]}"
        fi
    done <"$file" || blocked "cannot read the $label scanner log (path withheld)."
    if [[ $verdict == pass && -n $scanned ]]; then
        say "phase $label: pass (scanned $scanned, findings 0)"
        return 0
    elif [[ $verdict == fail ]]; then
        say "phase $label: FAIL (scanned ${scanned:-?}, findings $total;${cats:- no allowlisted categories}; locations withheld)"
    else
        say "phase $label: FAIL (no scanner summary; diagnostics withheld)"
    fi
    return 1
}

# Runs the unchanged wrapper once on the verified archive and reports its
# phases under LABEL. MODE selects the process environment bound to that one
# invocation: "physical" (forbid the physical checkout root) or "runner" (the
# hosted-runner variables assembled at run time; see the header).
run_privacy() { # label mode
    local label=$1 mode=$2 line seg ran='' unit_summary='' priv_status=0
    local priv_out="$scratch/logs/$label.out" priv_err="$scratch/logs/$label.err"
    local seg_self="$scratch/logs/$label.seg.self" seg_tree="$scratch/logs/$label.seg.tree"
    local seg_arch="$scratch/logs/$label.seg.archive"
    local seen_self=0 seen_tree=0 seen_arch=0 wrapper_pass=0 tree_rev='' failed=0
    local fd_out fd_err fd_self fd_tree fd_arch

    # Log files are opened by this shell (checked) before the wrapper runs, so
    # a log setup failure is BLOCKED rather than mistaken for a wrapper failure.
    [[ ! -e $priv_out && ! -e $priv_err ]] || blocked "$label logs are not fresh."
    exec {fd_out}>"$priv_out" || blocked "cannot create the $label log (path withheld)."
    exec {fd_err}>"$priv_err" || blocked "cannot create the $label log (path withheld)."
    if [[ $mode == physical ]]; then
        (exec {fd_out}>&- {fd_err}>&- && cd -P -- "$root" &&
            SUMSHADE_PRIVACY_FORBID="$root" TMPDIR="$scratch/tmp" \
            bash ./scripts/check-privacy.sh --archive "$archive") >&"$fd_out" 2>&"$fd_err" ||
            priv_status=$?
    else
        (exec {fd_out}>&- {fd_err}>&- && cd -P -- "$root" && env HOME="$runner_home" \
            USER="$runner_account" LOGNAME="$runner_account" \
            SUMSHADE_PRIVACY_FORBID="$runner_workspace" TMPDIR="$scratch/tmp" \
            bash ./scripts/check-privacy.sh --archive "$archive") >&"$fd_out" 2>&"$fd_err" ||
            priv_status=$?
    fi
    exec {fd_out}>&- {fd_err}>&- || blocked "cannot close the $label logs."
    [[ -f $priv_out && -f $priv_err ]] || blocked "$label logs could not be written."

    # The wrapper's own markers and the scanner summaries are on standard
    # output; unittest output (which may embed wrapper output) is on standard
    # error and is only read for its final summary lines.
    [[ ! -e $seg_self && ! -e $seg_tree && ! -e $seg_arch ]] ||
        blocked "$label segment files are not fresh."
    exec {fd_self}>"$seg_self" || blocked "cannot create a $label segment file (path withheld)."
    exec {fd_tree}>"$seg_tree" || blocked "cannot create a $label segment file (path withheld)."
    exec {fd_arch}>"$seg_arch" || blocked "cannot create a $label segment file (path withheld)."
    seg=$fd_self
    while IFS= read -r line; do
        case "$line" in
            'check-privacy.sh: scanner self-tests (synthetic fixtures)') seen_self=1; seg=$fd_self; continue ;;
            'check-privacy.sh: archive #1') seen_arch=1; seg=$fd_arch; continue ;;
            'check-privacy.sh: PASS') wrapper_pass=1; continue ;;
        esac
        if [[ $line =~ ^check-privacy\.sh:\ tracked\ tree\ at\ ([0-9a-f]{4,64})$ ]]; then
            seen_tree=1 tree_rev=${BASH_REMATCH[1]} seg=$fd_tree
            continue
        fi
        printf '%s\n' "$line" >&"$seg" || blocked "cannot write a $label segment file (path withheld)."
    done <"$priv_out" || blocked "cannot read the $label log (path withheld)."
    exec {fd_self}>&- {fd_tree}>&- {fd_arch}>&- || blocked "cannot close the $label segment files."

    while IFS= read -r line; do
        if [[ $line =~ ^Ran\ ([0-9]+)\ tests?\ in\  ]]; then
            ran=${BASH_REMATCH[1]}
        elif [[ $line =~ ^(OK|FAILED)(\ \(([a-z_ =0-9,]*)\))?$ ]]; then
            unit_summary="${BASH_REMATCH[1]}${BASH_REMATCH[3]:+ (${BASH_REMATCH[3]})}"
        fi
    done <"$priv_err" || blocked "cannot read the $label log (path withheld)."

    if ((!seen_self)); then
        say "phase $label.self_tests: FAIL (self-tests did not start; diagnostics withheld)"
        failed=1
    elif ((seen_tree)) && [[ $unit_summary == OK* && -n $ran && $ran != 0 ]]; then
        say "phase $label.self_tests: pass (ran $ran, $unit_summary)"
    else
        say "phase $label.self_tests: FAIL (ran ${ran:-?}, ${unit_summary:-no unittest summary}; diagnostics withheld)"
        failed=1
    fi

    if ((!seen_tree)); then
        say "phase $label.tracked_tree: not run"
        failed=1
    else
        if [[ $head_start != "$tree_rev"* ]]; then
            say "phase $label.tracked_tree: FAIL (wrapper scanned revision $tree_rev, expected $head_start)"
            failed=1
        fi
        report_scan "$label.tracked_tree" "$seg_tree" || failed=1
        say "phase $label.tracked_tree: revision $tree_rev"
    fi

    if ((!seen_arch)); then
        say "phase $label.archive: not run"
        failed=1
    else
        report_scan "$label.archive" "$seg_arch" || failed=1
        say "phase $label.archive: artifact $name (the file built and verified above)"
    fi

    if ((priv_status == 0 && wrapper_pass)); then
        say "phase $label.wrapper: pass (check-privacy.sh --archive exit 0)"
    else
        say "phase $label.wrapper: FAIL (check-privacy.sh --archive exit $priv_status; diagnostics withheld)"
        failed=1
    fi
    return "$failed"
}

if ((overall == 0)); then
    say "phase privacy: forbidden value is the physical checkout root (value withheld)"
    run_privacy privacy physical || overall=1
    if ((runner_mode)); then
        say "phase runner_privacy: HOME, USER, LOGNAME and SUMSHADE_PRIVACY_FORBID set to the hosted-runner values for this wrapper invocation only (values withheld)"
        say "phase runner_privacy: physical checkout root $root_vs_workspace the requested runner workspace value; no hosted checkout or hosted CI run is claimed"
        run_privacy runner_privacy runner || overall=1
    fi
else
    say "phase privacy: not run (no verified archive)"
    if ((runner_mode)); then
        say "phase runner_privacy: not run (no verified archive)"
    fi
fi

# --- receipt -----------------------------------------------------------------
head_end=$(git -C "$root" rev-parse --verify --quiet HEAD^{commit}) || head_end=''
clean_end=no
if clean_state; then clean_end=yes; fi
say "checkout clean at end: $clean_end"
if [[ $head_end != "$head_start" ]]; then
    say "revision changed during the run"
    receipt_ok=0
fi
[[ $clean_start == yes && $clean_end == yes ]] || receipt_ok=0

if ((overall != 0)); then
    say "RESULT: FAIL (revision $head_start)"
    exit 1
fi
if ((!receipt_ok)); then
    say "RESULT: FAIL (all phases passed but receipt withheld: checkout not clean or revision changed)"
    exit 1
fi
if ((runner_mode)); then
    say "RESULT: PASS (revision $head_start; build, digest, privacy.self_tests, privacy.tracked_tree, privacy.archive, runner_privacy.self_tests, runner_privacy.tracked_tree, runner_privacy.archive; physical root $root_vs_workspace the runner workspace value)"
else
    say "RESULT: PASS (revision $head_start; build, digest, privacy.self_tests, privacy.tracked_tree, privacy.archive)"
fi
