#!/usr/bin/env bash
set -euo pipefail

CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."

fail() {
    printf 'check-release.sh: %s\n' "$*" >&2
    exit 1
}

command -v python3 >/dev/null || fail 'python3 is required to run the extractor tests.'
python3 -B -m unittest discover -s tests/release -v

repo=$PWD
workflows=("$repo/.github/workflows/ci.yml" "$repo/.github/workflows/release.yml")
if command -v actionlint >/dev/null; then
    exec actionlint "${workflows[@]}"
fi

for tool in uname curl mktemp sha256sum tar chmod rm; do
    command -v "$tool" >/dev/null || fail "$tool is required when actionlint is not on PATH."
done

# Archive hashes from the pinned upstream release's checksums file and asset metadata.
version=1.7.12
platform=$(uname -s):$(uname -m)
case "$platform" in
    Linux:x86_64)
        arch=amd64
        sha256=8aca8db96f1b94770f1b0d72b6dddcb1ebb8123cb3712530b08cc387b349a3d8
        ;;
    Linux:aarch64)
        arch=arm64
        sha256=325e971b6ba9bfa504672e29be93c24981eeb1c07576d730e9f7c8805afff0c6
        ;;
    *) fail "No actionlint fallback for $platform; put a trusted actionlint binary on PATH." ;;
esac

archive="actionlint_${version}_linux_${arch}.tar.gz"
url="https://github.com/rhysd/actionlint/releases/download/v${version}/${archive}"
tmpdir=$(mktemp -d) || fail 'Could not create a temporary directory for actionlint (check TMPDIR).'
trap 'rm -rf -- "$tmpdir"' EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM

(
    CDPATH= cd -- "$tmpdir" || fail 'Could not enter the temporary directory for actionlint.'
    printf 'check-release.sh: downloading actionlint v%s for Linux %s\n' "$version" "$arch" >&2
    curl -q --fail --silent --show-error --location --proto '=https' --proto-redir '=https' \
        --connect-timeout 10 --max-time 120 --output "$archive" "$url" ||
        fail "Could not download $url; check GitHub access or put actionlint on PATH."
    printf '%s  %s\n' "$sha256" "$archive" | sha256sum --check --status ||
        fail "SHA-256 verification failed for $archive; refusing to extract or run actionlint."

    tar -xOzf "$archive" -- actionlint > actionlint || fail "Could not extract actionlint from $archive."
    chmod u+x actionlint || fail 'Could not make the temporary actionlint executable.'
    printf 'check-release.sh: running verified actionlint v%s on %s and %s\n' \
        "$version" "${workflows[@]#"$repo/"}" >&2
    ./actionlint "${workflows[@]}"
)
