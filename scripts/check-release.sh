#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."

if ! command -v actionlint >/dev/null; then
    printf '%s\n' 'check-release.sh: actionlint is required to validate GitHub Actions workflows.' \
        'Extract a binary for your platform from https://github.com/rhysd/actionlint/releases and put its directory on PATH; no system install is needed.' >&2
    exit 1
fi

python3 -B -m unittest discover -s tests/release -v
actionlint
