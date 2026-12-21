#!/usr/bin/env bash
# Builds and checks the real Linux release archive on Ubuntu 24.04 (Noble)
# x86-64 in two disposable Docker containers.
#
#   bash ./scripts/check-linux-noble.sh
#
# The source is the committed snapshot of HEAD in this checkout
# (`git archive HEAD`); uncommitted edits and earlier build outputs are never
# used. Steps:
#   1. Build container (fresh ubuntu:24.04): install the build packages,
#      extract the snapshot, run
#      `scripts/package-linux.sh --version v0.0.0 --build`, require exactly the
#      tarball and its .sha256 sidecar, verify the digest and run
#      `scripts/check-install.sh --archive` on it.
#   2. On the host: verify the sidecar again and record the digest.
#   3. Runtime container (separate, fresh ubuntu:24.04): verify the same
#      tarball, sidecar and digest; install only the documented runtime
#      packages (packaging/INSTALL.txt, cross-checked against both
#      workflows); fail if any development package is present or if `ldd`
#      cannot resolve a library of the installed `sumshade` or the Qt `xcb`
#      and `offscreen` platform plugins. Then, separately, install the
#      documented desktop test tools (DESKTOP_TEST_TOOLS in the workflows) and,
#      as an unprivileged user working outside the source tree, run
#      `check-install.sh --archive` and
#      `check-installed-desktop.sh --archive ... --require-wm`. Both the bare
#      X11 and the XFWM 4 phases must pass.
#
# Prerequisites: Bash, git, sha256sum, an x86-64 host, a Docker daemon this
# user may use, the image below already present locally (this script does not
# pull it), and network access from the containers to the Ubuntu archive for
# apt-get. Override the image with SUMSHADE_NOBLE_IMAGE (it must still be
# Ubuntu 24.04 amd64). Nothing is written to the caller's home directory or to
# the repository; the scratch directory and both containers are removed on exit.
# No tag, push, release or publication happens.
set -euo pipefail

prog=check-linux-noble.sh
default_image='ubuntu:24.04@sha256:541f4bc68ba6724c7bbf055e3f8e9fd1be134f690a5521a22e7904249ed82f09'
image=${SUMSHADE_NOBLE_IMAGE:-$default_image}
version=v0.0.0
name="sumshade-$version-linux-x86_64.tar.gz"
# Same build packages as the linux-archive job in .github/workflows/ci.yml.
build_packages='build-essential cmake pkg-config qt6-base-dev libqt6widgets6t64 qt6-qpa-plugins libxcb1-dev desktop-file-utils python3'

usage() { printf 'Usage: bash %s\n' "$0"; }
fail() { printf '%s: FAIL: %s\n' "$prog" "$*" >&2; exit 1; }
note() { printf '%s: %s\n' "$prog" "$*"; }

case "$#:${1-}" in
    0:) ;;
    1:-h|1:--help) usage; exit 0 ;;
    *) usage >&2; exit 2 ;;
esac

for tool in git docker sha256sum mktemp awk; do
    command -v "$tool" >/dev/null || fail "missing prerequisite: $tool"
done
[[ $(uname -m) == x86_64 ]] || fail "an x86-64 host is required (this host is $(uname -m))."

root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
root=$(git -C "$root" rev-parse --show-toplevel) || fail "$root is not a Git checkout."
commit=$(git -C "$root" rev-parse --verify 'HEAD^{commit}') || fail 'HEAD does not name a commit.'
commit_time=$(git -C "$root" log -1 --format=%ct "$commit")
if [[ -n $(git -C "$root" status --porcelain --untracked-files=no) ]]; then
    note "note: the checkout has uncommitted changes; they are ignored (checking committed $commit)."
fi

docker info >/dev/null 2>&1 ||
    fail 'cannot reach the Docker daemon as this user (prerequisite: a running Docker daemon and permission to use it, e.g. membership in the docker group).'
if ! docker image inspect "$image" >/dev/null 2>&1; then
    fail "Docker image $image is not available locally (prerequisite: run 'docker pull $image' or set SUMSHADE_NOBLE_IMAGE to a local Ubuntu 24.04 amd64 image)."
fi
image_id=$(docker image inspect --format '{{.Id}}' "$image")
image_digests=$(docker image inspect --format '{{join .RepoDigests " "}}' "$image")
image_platform=$(docker image inspect --format '{{.Os}}/{{.Architecture}}' "$image")
[[ $image_platform == linux/amd64 ]] || fail "image $image is $image_platform, not linux/amd64."

# Package lists come from the committed snapshot, not from working files.
show() { git -C "$root" show "$commit:$1" || fail "cannot read $1 at $commit"; }
runtime_packages=$(show packaging/INSTALL.txt | sed -n 's/^ *sudo apt install //p' | head -n 1)
[[ -n $runtime_packages ]] || fail 'no runtime package list (sudo apt install ...) in packaging/INSTALL.txt.'
desktop_tools=''
for workflow in .github/workflows/ci.yml .github/workflows/release.yml; do
    wf=$(show "$workflow")
    wf_runtime=$(sed -n 's/^ *RUNTIME_PACKAGES: //p' <<< "$wf")
    [[ $wf_runtime == "$runtime_packages" ]] ||
        fail "RUNTIME_PACKAGES in $workflow ('$wf_runtime') differs from packaging/INSTALL.txt ('$runtime_packages')."
    wf_tools=$(awk '
        /^ *DESKTOP_TEST_TOOLS: >-$/ { on = 1; match($0, /^ */); indent = RLENGTH; next }
        on { match($0, /^ */); if (RLENGTH <= indent || $0 ~ /^ *$/) exit; sub(/^ */, ""); out = out (out ? " " : "") $0 }
        END { print out }' <<< "$wf")
    [[ -n $wf_tools ]] || fail "no DESKTOP_TEST_TOOLS in $workflow."
    [[ -z $desktop_tools || $desktop_tools == "$wf_tools" ]] ||
        fail "DESKTOP_TEST_TOOLS differ between the workflows."
    desktop_tools=$wf_tools
done

scratch=$(mktemp -d "${TMPDIR:-/tmp}/sumshade-noble.XXXXXX")
tag=$(basename -- "$scratch" | tr -c 'a-zA-Z0-9\n' '-' | tr 'A-Z' 'a-z')
build_name="$tag-build"
runtime_name="$tag-runtime"
cleanup() {
    local status=$?
    docker rm -f "$build_name" "$runtime_name" >/dev/null 2>&1 || true
    rm -rf -- "$scratch" || { printf '%s: could not remove %s\n' "$prog" "$scratch" >&2; status=1; }
    exit "$status"
}
trap cleanup EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM

mkdir -- "$scratch/in" "$scratch/dist"
git -C "$root" archive --format=tar --prefix=src/ -o "$scratch/in/src.tar" "$commit"

note "source commit: $commit"
note "image: $image"
note "image id: $image_id (repo digests: ${image_digests:-none}; $image_platform)"
note "runtime packages: $runtime_packages"
note "desktop test tools: $desktop_tools"

# --- 1. build container ----------------------------------------------------
# shellcheck disable=SC2016 # Expanded inside the container.
build_script='
set -euo pipefail
(
    . /etc/os-release
    printf "build container: %s (%s), uname -m %s, dpkg arch %s\n" "$PRETTY_NAME" "$VERSION_CODENAME" "$(uname -m)" "$(dpkg --print-architecture)"
    [[ $ID == ubuntu && $VERSION_ID == 24.04 && $VERSION_CODENAME == noble && $(uname -m) == x86_64 ]]
) || { echo "build container is not Ubuntu 24.04 x86-64" >&2; exit 1; }
export DEBIAN_FRONTEND=noninteractive
apt-get update -q
# shellcheck disable=SC2086
apt-get install -y -q --no-install-recommends $BUILD_PACKAGES
mkdir /tmp/work && tar -xf /in/src.tar -C /tmp/work
src=/tmp/work/src
archive=$(SOURCE_DATE_EPOCH=$COMMIT_TIME "$src/scripts/package-linux.sh" --version "$ARCHIVE_VERSION" --build --output-dir /tmp/dist | tail -n 1)
[[ $archive == "/tmp/dist/$NAME" ]] || { echo "unexpected archive path: $archive" >&2; exit 1; }
cd /tmp/dist
[[ "$(ls -A | tr "\n" " ")" == "$NAME $NAME.sha256 " ]] || { ls -la; echo "output must hold only the tarball and its sidecar" >&2; exit 1; }
[[ "$(awk "{print \$2}" "$NAME.sha256")" == "$NAME" ]] || { echo "sidecar names the wrong file" >&2; exit 1; }
sha256sum --check --strict -- "$NAME.sha256"
printf "build container: archive sha256 %s\n" "$(cut -d" " -f1 "$NAME.sha256")"
cd /
"$src/scripts/check-install.sh" --archive "/tmp/dist/$NAME"
cp -- "/tmp/dist/$NAME" "/tmp/dist/$NAME.sha256" /out/
chown "$HOST_IDS" "/out/$NAME" "/out/$NAME.sha256"
'
note '== build container =='
docker run --rm --name "$build_name" --platform linux/amd64 --pull never \
    -v "$scratch/in:/in:ro" -v "$scratch/dist:/out" \
    -e "BUILD_PACKAGES=$build_packages" -e "COMMIT_TIME=$commit_time" -e "ARCHIVE_VERSION=$version" \
    -e "NAME=$name" -e "HOST_IDS=$(id -u):$(id -g)" \
    "$image" bash -c "$build_script" || fail 'the build container failed (see output above).'

# --- 2. host-side digest -----------------------------------------------------
[[ "$(cd -- "$scratch/dist" && ls -A)" == "$name"$'\n'"$name.sha256" ]] ||
    fail 'the build container did not hand over exactly the tarball and its sidecar.'
(cd -- "$scratch/dist" && sha256sum --check --strict --quiet -- "$name.sha256") ||
    fail 'the handed-over tarball does not match its sidecar.'
digest=$(sha256sum -- "$scratch/dist/$name" | cut -d' ' -f1)
note "tarball: $name sha256 $digest"

# --- 3. runtime container --------------------------------------------------
# shellcheck disable=SC2016 # Expanded inside the container.
runtime_script='
set -euo pipefail
(
    . /etc/os-release
    printf "runtime container: %s (%s), uname -m %s, dpkg arch %s\n" "$PRETTY_NAME" "$VERSION_CODENAME" "$(uname -m)" "$(dpkg --print-architecture)"
    [[ $ID == ubuntu && $VERSION_ID == 24.04 && $VERSION_CODENAME == noble && $(uname -m) == x86_64 ]]
) || { echo "runtime container is not Ubuntu 24.04 x86-64" >&2; exit 1; }
export DEBIAN_FRONTEND=noninteractive
(cd /dist && sha256sum --check --strict -- "$NAME.sha256")
[[ "$(sha256sum -- "/dist/$NAME" | cut -d" " -f1)" == "$DIGEST" ]] || { echo "tarball digest differs from the built one" >&2; exit 1; }

echo "== runtime packages only =="
apt-get update -q
# shellcheck disable=SC2086
apt-get install -y -q --no-install-recommends $RUNTIME_PACKAGES
if dpkg-query -W -f "\${Package}\n" | grep -E -- "-dev\$|^build-essential\$|^cmake\$|^g\+\+"; then
    echo "development packages are installed; the runtime check would not be clean" >&2
    exit 1
fi
echo "no development packages installed"
x=$(mktemp -d)
tar -xzf "/dist/$NAME" -C "$x"
plugins=/usr/lib/x86_64-linux-gnu/qt6/plugins/platforms
for file in "$x/${NAME%.tar.gz}/bin/sumshade" "$plugins/libqxcb.so" "$plugins/libqoffscreen.so"; do
    [[ -f $file ]] || { echo "missing $file" >&2; exit 1; }
    out=$(ldd "$file") || { echo "ldd failed for $file" >&2; exit 1; }
    if grep "not found" <<< "$out"; then echo "unresolved libraries for $file" >&2; exit 1; fi
    echo "ldd ok: $file"
done
ldd "$x/${NAME%.tar.gz}/bin/sumshade" | grep -q "libQt6Network\.so\.6 => /" || { echo "libQt6Network.so.6 not resolved" >&2; exit 1; }
rm -rf -- "$x"

echo "== desktop test tools (not runtime requirements) =="
# shellcheck disable=SC2086
apt-get install -y -q --no-install-recommends $DESKTOP_TEST_TOOLS

useradd --create-home tester
mkdir /home/tester/dist /home/tester/work
tar -xf /in/src.tar -C /home/tester
cp -- "/dist/$NAME" "/dist/$NAME.sha256" /home/tester/dist/
chown -R tester: /home/tester
cd /home/tester/work
as_tester() { runuser -u tester -- env HOME=/home/tester TMPDIR=/tmp "$@"; }
[[ "$(as_tester id -u)" != 0 ]] || { echo "tester must be unprivileged" >&2; exit 1; }
echo "== check-install.sh --archive (unprivileged) =="
as_tester /home/tester/src/scripts/check-install.sh --archive "/home/tester/dist/$NAME"
echo "== check-installed-desktop.sh --archive --require-wm (unprivileged) =="
as_tester /home/tester/src/scripts/check-installed-desktop.sh --archive "/home/tester/dist/$NAME" --require-wm \
    2>&1 | tee /tmp/desktop.log
grep -q "== phase 1: X11 (Xvfb), stalonetray, no window manager ==" /tmp/desktop.log || { echo "bare X11 phase did not run" >&2; exit 1; }
grep -q "== phase 2: X11 with a window manager ==" /tmp/desktop.log || { echo "window-manager phase did not run" >&2; exit 1; }
grep -q "bare X11: passed; xfwm4 phase: passed;" /tmp/desktop.log || { echo "both bare X11 and XFWM 4 phases must pass" >&2; exit 1; }
echo "runtime container: bare X11 and XFWM 4 phases passed"
'
note '== runtime container =='
docker run --rm --name "$runtime_name" --platform linux/amd64 --pull never \
    -v "$scratch/in:/in:ro" -v "$scratch/dist:/dist:ro" \
    -e "RUNTIME_PACKAGES=$runtime_packages" -e "DESKTOP_TEST_TOOLS=$desktop_tools" \
    -e "NAME=$name" -e "DIGEST=$digest" \
    "$image" bash -c "$runtime_script" || fail 'the runtime container failed (see output above).'

note '== summary =='
note "PASS: source commit $commit"
note "PASS: image $image_id ($image_platform)"
note "PASS: tarball $name sha256 $digest"
note 'PASS: built in one Noble container; clean runtime, library resolution, installer lifecycle, bare X11 and XFWM 4 desktop phases passed in a separate one.'
