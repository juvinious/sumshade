#!/usr/bin/env bash
# Privacy regression check. Never prints matched text; see docs/testing.md.
#
#   ./scripts/check-privacy.sh                      scanner self-tests + tracked tree
#   ./scripts/check-privacy.sh --archive FILE ...   also scan release archive(s)
#   ./scripts/check-privacy.sh --history REV        also scan history reachable from REV
#   --skip-self-tests                                omit the unittest run (used by the self-tests)
#
# Archive names and revisions given on the command line are never echoed;
# archives are shown as "archive #N" and revisions by resolved object ID.
#
# Extra values to treat as forbidden (for example a build checkout path) are
# read from the newline-separated SUMSHADE_PRIVACY_FORBID environment variable
# and compared in memory only.
set -euo pipefail

prog=check-privacy.sh
usage() {
    printf 'Usage: %s [--skip-self-tests] [--archive FILE]... [--history REV]...\n' "$prog"
}
fail() {
    printf '%s: FAIL: %s\n' "$prog" "$*" >&2
    exit 1
}

archives=() revs=() self_tests=1
while (($#)); do
    case "$1" in
        --archive) (($# >= 2)) || { usage >&2; exit 2; }; archives+=("$2"); shift 2 ;;
        --history) (($# >= 2)) || { usage >&2; exit 2; }; revs+=("$2"); shift 2 ;;
        --skip-self-tests) self_tests=0; shift ;;
        -h|--help) usage; exit 0 ;;
        *) usage >&2; exit 2 ;;
    esac
done

root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
command -v python3 >/dev/null || fail 'python3 is required.'
command -v git >/dev/null || fail 'git is required.'
scanner=("python3" "-B" "$root/scripts/privacy_scan.py")

if ((self_tests)); then
    printf '%s: scanner self-tests (synthetic fixtures)\n' "$prog"
    python3 -B -m unittest discover -s "$root/tests/privacy" ||
        fail 'privacy scanner self-tests failed.'
fi

status=0
printf '%s: tracked tree at %s\n' "$prog" "$(git -C "$root" rev-parse --short HEAD)"
"${scanner[@]}" --tracked "$root" || status=1
n=0
for rev in "${revs[@]}"; do
    n=$((n + 1))
    oid=$(git -C "$root" rev-parse --verify --quiet --end-of-options "$rev^{object}") ||
        fail "history revision #$n does not resolve (value withheld)."
    printf '%s: history reachable from %s\n' "$prog" "${oid:0:12}"
    "${scanner[@]}" "--history=$oid" --repo "$root" || status=1
done
n=0
for archive in "${archives[@]}"; do
    n=$((n + 1))
    [[ -f $archive && -r $archive ]] || fail "archive #$n is not a readable file (path withheld)."
    printf '%s: archive #%d\n' "$prog" "$n"
    "${scanner[@]}" "--archive=$archive" || status=1
done
((status == 0)) || fail 'privacy findings reported above (redacted).'
printf '%s: PASS\n' "$prog"
