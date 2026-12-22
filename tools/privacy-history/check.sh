#!/usr/bin/env bash
# Synthetic check for the local-only history rewrite tool. Every fixture is a
# throwaway Git repository under a private temporary directory; no project
# repository or ref is read or written.
set -euo pipefail

here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
scratch=$(mktemp -d)
chmod 700 "$scratch"
trap 'rm -rf -- "$scratch"' EXIT

cd -- "$scratch"
python3 -B -c 'import sys; [compile(open(p, encoding="utf-8").read(), p, "exec") for p in sys.argv[1:]]' \
    "$here/rewrite_history.py" "$here/test_rewrite_history.py" \
    "$here/exact_rewrite.py" "$here/test_exact_rewrite.py" \
    "$here/verify_handoff.py" "$here/test_verify_handoff.py"
TMPDIR=$scratch PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover -s "$here" -p 'test_rewrite_history.py' -v
# The exact rewrite recipe: synthetic source, synthetic read-only "public"
# repository, drift, failure and cleanup cases. No network is used.
TMPDIR=$scratch PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover -s "$here" -p 'test_exact_rewrite.py' -v
# Read-only verification of an existing handoff: synthetic handoffs built by
# the recipe, then verified or tampered with. No network is used.
TMPDIR=$scratch PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover -s "$here" -p 'test_verify_handoff.py' -v
# Every scratch directory the recipe or the verifier created must have been removed.
if find "$scratch" -maxdepth 1 \( -name 'sumshade-rewrite-scratch-*' -o -name 'sumshade-verify-handoff-*' \) | grep -q .; then
    echo 'check.sh: FAIL: recipe or verifier scratch directory left behind' >&2
    exit 1
fi
