#!/usr/bin/env bash
# Builds the versioned prebuilt Linux archive from a CMake install layout.
#
#   scripts/package-linux.sh --version vX.Y.Z --build --output-dir DIR
#       Configure a Release build with SUMSHADE_BUILD_VERSION=vX.Y.Z in a
#       scratch directory, `cmake --install` it into a staging prefix and
#       package that prefix.
#   scripts/package-linux.sh --version vX.Y.Z --prefix STAGE --output-dir DIR
#       Package an existing staging prefix produced by
#       `cmake --install <build> --prefix STAGE`.
#   --fixture (test only) accepts a non-ELF stand-in executable and marks the
#       archive name and contents as a fixture that must never be released.
#
# The staging prefix must contain exactly bin/sumshade and
# share/applications/sumshade.desktop (identical to packaging/sumshade.desktop).
# Output: DIR/sumshade-vX.Y.Z-linux-x86_64.tar.gz with a
# top-level directory of the same name, plus a .sha256 file. The archive path
# is printed as the last line of standard output.
set -euo pipefail

usage() {
    printf 'Usage: %s --version vX.Y.Z (--build | --prefix STAGE) --output-dir DIR [--fixture]\n' "$0"
}

fail() {
    printf 'package-linux.sh: %s\n' "$*" >&2
    exit 1
}

root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
version='' prefix='' build=false fixture=false outdir=''
while (($#)); do
    case "$1" in
        --version) (($# >= 2)) || { usage >&2; exit 2; }; version=$2; shift 2 ;;
        --prefix) (($# >= 2)) || { usage >&2; exit 2; }; prefix=$2; shift 2 ;;
        --output-dir) (($# >= 2)) || { usage >&2; exit 2; }; outdir=$2; shift 2 ;;
        --build) build=true; shift ;;
        --fixture) fixture=true; shift ;;
        -h|--help) usage; exit 0 ;;
        *) usage >&2; exit 2 ;;
    esac
done
[[ "$version" =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]] || fail "--version must be a release tag of the form vX.Y.Z (got '$version')."
if { "$build" && [[ -n "$prefix" ]]; } || { ! "$build" && [[ -z "$prefix" ]]; }; then
    usage >&2
    exit 2
fi
[[ -n "$outdir" ]] || { usage >&2; exit 2; }
if "$build" && "$fixture"; then
    fail '--fixture only applies to --prefix staging trees.'
fi
for tool in tar gzip sha256sum mktemp cmp find sort; do
    command -v "$tool" >/dev/null || fail "$tool is required."
done

scratch=$(mktemp -d "${TMPDIR:-/tmp}/sumshade-package.XXXXXX")
tmp_archive=''
trap 'rm -rf -- "$scratch"; [[ -z "$tmp_archive" ]] || rm -f -- "$tmp_archive"' EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM

if "$build"; then
    command -v cmake >/dev/null || fail 'cmake is required for --build.'
    cmake -S "$root" -B "$scratch/build" -DCMAKE_BUILD_TYPE=Release -DBUILD_TESTING=OFF \
        "-DSUMSHADE_BUILD_VERSION=$version" >&2
    cmake --build "$scratch/build" --config Release >&2
    prefix="$scratch/stage"
    mkdir -p -- "$prefix"
    cmake --install "$scratch/build" --config Release --prefix "$prefix" --strip >&2
fi
[[ -d "$prefix" ]] || fail "staging prefix is not a directory: $prefix"
prefix=$(cd -- "$prefix" && pwd)

# The staged layout is a fixed contract with the CMake install rules.
expected=$'bin/sumshade\nshare/applications/sumshade.desktop'
actual=$(cd -- "$prefix" && find . -mindepth 1 ! -type d -printf '%P\n' | LC_ALL=C sort)
if [[ "$actual" != "$expected" ]]; then
    printf 'package-linux.sh: staged prefix %s must contain exactly:\n%s\nbut contains:\n%s\n' \
        "$prefix" "$expected" "${actual:-(nothing)}" >&2
    if [[ -z "$actual" ]]; then
        fail 'nothing was installed; the CMake install rules for bin/sumshade and share/applications/sumshade.desktop are required.'
    fi
    exit 1
fi
stage_bin="$prefix/bin/sumshade"
stage_desktop="$prefix/share/applications/sumshade.desktop"
[[ -f "$stage_bin" && ! -L "$stage_bin" && -x "$stage_bin" ]] || fail "$stage_bin must be an executable regular file."
[[ -f "$stage_desktop" && ! -L "$stage_desktop" ]] || fail "$stage_desktop must be a regular file."
cmp -s -- "$stage_desktop" "$root/packaging/sumshade.desktop" ||
    fail "$stage_desktop differs from packaging/sumshade.desktop."
if command -v desktop-file-validate >/dev/null; then
    desktop-file-validate "$stage_desktop" || fail "$stage_desktop failed desktop-file-validate."
fi

if ! "$fixture"; then
    # ELF64, little-endian, e_machine 0x3e (x86-64).
    header=$(od -An -tx1 -N20 -- "$stage_bin" | tr -d ' \n')
    [[ "${header:0:12}" == 7f454c460201 && "${header:36:4}" == 3e00 ]] ||
        fail "$stage_bin is not an x86-64 ELF executable."
fi
# The tag is embedded as UTF-16 by QStringLiteral (fixtures use plain ASCII).
utf16=''
for ((i = 0; i < ${#version}; i++)); do
    c=${version:i:1}
    [[ "$c" == . ]] && c='\.'
    utf16+="$c"'\x00'
done
LC_ALL=C grep -aqF -- "$version" "$stage_bin" || LC_ALL=C grep -aqP -- "$utf16" "$stage_bin" ||
    fail "$stage_bin does not contain the version $version; build with -DSUMSHADE_BUILD_VERSION=$version."

name="sumshade-$version-linux-x86_64"
if "$fixture"; then
    name="$name-FIXTURE-NOT-FOR-RELEASE"
fi
top="$scratch/pkg/$name"
mkdir -p -- "$top/bin" "$top/share/applications"
cp -- "$stage_bin" "$top/bin/sumshade"
cp -- "$stage_desktop" "$top/share/applications/sumshade.desktop"
cp -- "$root/packaging/sumshade-installer.sh" "$top/install.sh"
cp -- "$root/packaging/sumshade-installer.sh" "$top/uninstall.sh"
cp -- "$root/packaging/INSTALL.txt" "$top/INSTALL.txt"
if "$fixture"; then
    printf 'This archive contains a test fixture instead of Sumshade. Do not release it.\n' > "$top/FIXTURE-NOT-FOR-RELEASE"
fi
chmod 755 "$top" "$top/bin" "$top/share" "$top/share/applications" \
    "$top/bin/sumshade" "$top/install.sh" "$top/uninstall.sh"
chmod 644 "$top/share/applications/sumshade.desktop" "$top/INSTALL.txt"
(
    cd -- "$top"
    sha256sum -- bin/sumshade share/applications/sumshade.desktop install.sh uninstall.sh > SHA256SUMS
)
chmod 644 "$top/SHA256SUMS"
[[ ! -f "$top/FIXTURE-NOT-FOR-RELEASE" ]] || chmod 644 "$top/FIXTURE-NOT-FOR-RELEASE"

if [[ -z "${SOURCE_DATE_EPOCH-}" ]]; then
    SOURCE_DATE_EPOCH=$(git -C "$root" log -1 --format=%ct 2>/dev/null || date +%s)
fi
mkdir -p -- "$outdir"
outdir=$(cd -- "$outdir" && pwd)
archive="$outdir/$name.tar.gz"
tmp_archive=$(mktemp "$outdir/.$name.XXXXXX")
tar --create --directory="$scratch/pkg" --sort=name --format=gnu \
    --owner=0 --group=0 --numeric-owner --mtime="@$SOURCE_DATE_EPOCH" -- "$name" |
    gzip -9n > "$tmp_archive"
chmod 644 -- "$tmp_archive"
mv -f -T -- "$tmp_archive" "$archive"
tmp_archive=
(cd -- "$outdir" && sha256sum -- "$name.tar.gz" > "$name.tar.gz.sha256")
printf 'package-linux.sh: wrote %s\n' "$archive" >&2
printf '%s\n' "$archive"
