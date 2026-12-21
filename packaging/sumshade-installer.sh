#!/usr/bin/env bash
# Sumshade per-user installer and uninstaller.
#
# The release archive ships this script as install.sh and uninstall.sh; the
# mode comes from the file name (or an explicit first argument). A copy is
# installed as <data home>/sumshade-installer/uninstall.sh so uninstalling does
# not need the extracted archive.
#
# Installed (Sumshade-owned) paths, and nothing else:
#   $HOME/.local/bin/sumshade
#   <data home>/applications/sumshade.desktop
#   <data home>/sumshade-installer/manifest
#   <data home>/sumshade-installer/uninstall.sh
# where <data home> is $XDG_DATA_HOME when it is absolute and nonempty, and
# $HOME/.local/share otherwise.
#
# Ownership: the manifest records each path and the SHA-256 of every version
# of that file the installer wrote. A path counts as Sumshade-owned only when
# it is a regular file (not a symlink) whose contents match a recorded hash.
# The manifest also records whether the installer created the
# sumshade-installer directory ("dir meta created") or found it already there
# ("dir meta preexisting"); uninstall removes the directory only when it is
# recorded as created, and keeps it when the provenance is unknown.
# Anything else at a target path is refused, never followed, replaced or
# deleted. Session data and history ($XDG_STATE_HOME/sumshade or
# ~/.local/state/sumshade) are never touched.
#
# The whole script is wrapped in main() so bash parses it completely before
# running; this keeps the installed uninstaller safe while it removes itself.

main() {
    set -euo pipefail
    umask 022
    export LC_ALL=C

    local prog mode
    prog=$(basename -- "$0")
    mode=''
    case "${1-}" in
        install|uninstall) mode=$1; shift ;;
    esac
    if [[ -z "$mode" ]]; then
        case "$prog" in
            install.sh|install) mode=install ;;
            uninstall.sh|uninstall) mode=uninstall ;;
        esac
    fi

    local arg
    for arg in "$@"; do
        case "$arg" in
            -h|--help) usage; return 0 ;;
            *) printf '%s: unknown argument: %s\n' "$prog" "$arg" >&2; usage >&2; return 2 ;;
        esac
    done
    if [[ -z "$mode" ]]; then
        usage >&2
        return 2
    fi

    PROG=$prog
    WORK=''
    trap cleanup EXIT
    trap 'exit 129' HUP
    trap 'exit 130' INT
    trap 'exit 143' TERM

    resolve_paths
    case "$mode" in
        install) do_install ;;
        uninstall) do_uninstall ;;
    esac
}

usage() {
    cat <<'EOF'
Usage: ./install.sh      Install or update Sumshade for the current user.
       ./uninstall.sh    Remove the files this installer installed.

Installs $HOME/.local/bin/sumshade and an app-menu entry at
$XDG_DATA_HOME/applications/sumshade.desktop (default
$HOME/.local/share/applications/sumshade.desktop). No root access is needed;
do not run with sudo. Existing files that the installer did not create are
never overwritten or removed, and session data and history are kept.
EOF
}

cleanup() {
    local status=$?
    if [[ -n "${WORK-}" && -d "$WORK" ]]; then
        rm -rf -- "$WORK" || true
    fi
    if [[ -n "${PENDING_TMP-}" && ( -e "$PENDING_TMP" || -L "$PENDING_TMP" ) ]]; then
        rm -f -- "$PENDING_TMP" || true
    fi
    if (( status != 0 )) && [[ -n "${PHASE-}" ]]; then
        case "$PHASE" in
            *-preflight)
                printf '%s: %s failed (exit status %d); no files were changed.\n' \
                    "$PROG" "${PHASE%-preflight}" "$status" >&2
                ;;
            *)
                printf '%s: %s FAILED (exit status %d) after it started changing files.\n' "$PROG" "$PHASE" "$status" >&2
                printf '%s: the manifest still records every file it may have written; fix the problem and rerun %s.\n' \
                    "$PROG" "$PHASE" >&2
                ;;
        esac
    fi
    exit "$status"
}

die() {
    printf '%s: error: %s\n' "$PROG" "$*" >&2
    exit 1
}

note() {
    printf '%s: %s\n' "$PROG" "$*"
}

# Refuse paths the desktop entry and manifest cannot represent safely.
check_path_text() {
    local what=$1 value=$2
    [[ "$value" == /* ]] || die "$what must be an absolute path: $value"
    if [[ "$value" == *[[:cntrl:]]* ]]; then
        die "$what contains control characters (such as a newline or tab); refusing to install there."
    fi
    if command -v iconv >/dev/null 2>&1; then
        printf '%s' "$value" | iconv -f UTF-8 -t UTF-8 >/dev/null 2>&1 ||
            die "$what is not valid UTF-8; desktop entries cannot refer to it."
    fi
}

resolve_paths() {
    if (( EUID == 0 )) && [[ -n "${SUDO_USER-}" ]]; then
        die 'do not run the Sumshade installer with sudo; it installs only for the current user.'
    fi
    [[ -n "${HOME-}" ]] || die 'HOME is not set.'
    check_path_text HOME "$HOME"
    HOME_DIR=${HOME%/}
    [[ -n "$HOME_DIR" ]] || die 'HOME must not be the root directory.'
    [[ -d "$HOME_DIR" ]] || die "HOME is not an existing directory: $HOME"
    # The spec escapes % as %%, but GLib-based menus look up the unexpanded
    # Exec program and would hide the entry, so refuse rather than install a
    # menu entry that silently does not work.
    if [[ "$HOME_DIR" == *%* ]]; then
        die "HOME contains '%', which desktop menus cannot reliably launch; refusing to install there."
    fi

    if [[ -n "${XDG_DATA_HOME-}" && "$XDG_DATA_HOME" == /* ]]; then
        DATA_HOME=${XDG_DATA_HOME%/}
        [[ -n "$DATA_HOME" ]] || die 'XDG_DATA_HOME must not be the root directory.'
    else
        DATA_HOME="$HOME_DIR/.local/share"
    fi
    check_path_text 'the data directory' "$DATA_HOME"

    BIN_DIR="$HOME_DIR/.local/bin"
    APPS_DIR="$DATA_HOME/applications"
    META_DIR="$DATA_HOME/sumshade-installer"
    BIN_PATH="$BIN_DIR/sumshade"
    DESKTOP_PATH="$APPS_DIR/sumshade.desktop"
    UNINSTALLER_PATH="$META_DIR/uninstall.sh"
    MANIFEST_PATH="$META_DIR/manifest"
    ROLES=(bin desktop uninstaller)
}

role_path() {
    case "$1" in
        bin) printf '%s' "$BIN_PATH" ;;
        desktop) printf '%s' "$DESKTOP_PATH" ;;
        uninstaller) printf '%s' "$UNINSTALLER_PATH" ;;
        *) die "internal error: unknown role $1" ;;
    esac
}

file_hash() {
    local digest
    digest=$(sha256sum < "$1") || die "could not read $1"
    printf '%s' "${digest%% *}"
}

# A directory we may create files in: must not be a symlink to elsewhere only
# at the final component we create ourselves; existing user directories
# (including symlinked ones such as a dotfiles-managed ~/.local/bin) are used.
check_dir_usable() {
    local dir=$1 probe=$1
    if [[ -e "$dir" || -L "$dir" ]]; then
        [[ -d "$dir" ]] || die "$dir exists but is not a directory."
        [[ -w "$dir" && -x "$dir" ]] || die "$dir is not writable by the current user."
        return 0
    fi
    while [[ ! -e "$probe" && ! -L "$probe" ]]; do
        probe=$(dirname -- "$probe")
    done
    [[ -d "$probe" ]] || die "cannot create $dir: $probe is not a directory."
    [[ -w "$probe" && -x "$probe" ]] || die "cannot create $dir: $probe is not writable by the current user."
}

# Parses the manifest into MANIFEST_HASHES[role]="hash hash ..." after
# checking it and its directory are real (not symlinked) installer files.
declare -A MANIFEST_HASHES=()
HAVE_MANIFEST=0
META_ORIGIN=unknown
load_manifest() {
    MANIFEST_HASHES=()
    HAVE_MANIFEST=0
    META_ORIGIN=unknown
    if [[ -L "$META_DIR" ]]; then
        die "$META_DIR is a symlink; refusing to use it. Remove it if it is not yours to keep."
    fi
    if [[ ! -e "$META_DIR" ]]; then
        return 0
    fi
    [[ -d "$META_DIR" ]] || die "$META_DIR exists but is not a directory; refusing to touch it."
    if [[ -L "$MANIFEST_PATH" ]]; then
        die "$MANIFEST_PATH is a symlink; refusing to follow it."
    fi
    if [[ ! -e "$MANIFEST_PATH" ]]; then
        return 0
    fi
    [[ -f "$MANIFEST_PATH" ]] || die "$MANIFEST_PATH is not a regular file; refusing to use it."

    local line header='' kind role value
    local -A seen_path=()
    while IFS= read -r line || [[ -n "$line" ]]; do
        if [[ -z "$header" ]]; then
            header=$line
            [[ "$header" == 'sumshade-installer-manifest 1' ]] ||
                die "$MANIFEST_PATH is not a Sumshade installer manifest (version 1); refusing to continue."
            continue
        fi
        [[ -z "$line" ]] && continue
        IFS=$'\t' read -r kind role value <<< "$line"
        if [[ "$kind" == dir ]]; then
            [[ "$role" == meta ]] || die "$MANIFEST_PATH has an unknown entry: $line"
            case "$value" in
                created|preexisting) META_ORIGIN=$value ;;
                *) die "$MANIFEST_PATH has an unknown entry: $line" ;;
            esac
            continue
        fi
        case "$role" in
            bin|desktop|uninstaller) ;;
            *) die "$MANIFEST_PATH has an unknown entry: $line" ;;
        esac
        case "$kind" in
            path)
                [[ "$value" == "$(role_path "$role")" ]] ||
                    die "$MANIFEST_PATH records $role at $value, but this run resolves it to $(role_path "$role"). Use the same HOME and XDG_DATA_HOME as when Sumshade was installed."
                seen_path[$role]=1
                ;;
            hash)
                [[ "$value" =~ ^[0-9a-f]{64}$ ]] || die "$MANIFEST_PATH has a malformed hash: $line"
                MANIFEST_HASHES[$role]="${MANIFEST_HASHES[$role]-} $value"
                ;;
            *) die "$MANIFEST_PATH has an unknown entry: $line" ;;
        esac
    done < "$MANIFEST_PATH"
    [[ -n "$header" ]] || die "$MANIFEST_PATH is empty; refusing to continue."
    for role in "${ROLES[@]}"; do
        [[ -n "${seen_path[$role]-}" ]] || die "$MANIFEST_PATH does not record the $role path; refusing to continue."
    done
    HAVE_MANIFEST=1
}

# Prints absent | owned | symlink | notfile | foreign for a role's path.
entry_state() {
    local role=$1 path hash
    path=$(role_path "$role")
    if [[ -L "$path" ]]; then printf symlink; return; fi
    if [[ ! -e "$path" ]]; then printf absent; return; fi
    if [[ ! -f "$path" ]]; then printf notfile; return; fi
    hash=$(file_hash "$path")
    if [[ " ${MANIFEST_HASHES[$role]-} " == *" $hash "* ]]; then
        printf owned
    else
        printf foreign
    fi
}

refuse_entry() {
    local role=$1 state=$2 action=$3 path
    path=$(role_path "$role")
    case "$state" in
        symlink) die "$path is a symlink; refusing to $action through it. Nothing was changed." ;;
        notfile) die "$path exists and is not a regular file; refusing to $action it. Nothing was changed." ;;
        foreign)
            if (( HAVE_MANIFEST )); then
                die "$path was changed or replaced since Sumshade installed it; refusing to $action it. Move it aside if you want the installer to manage it. Nothing was changed."
            fi
            die "$path already exists and was not installed by this installer; refusing to $action it. Move it aside first if you want to install Sumshade there. Nothing was changed."
            ;;
    esac
}

write_manifest() {
    # write_manifest <role=hash list...>; each arg "role hash"
    local tmp entry role
    tmp=$(mktemp "$META_DIR/.manifest.XXXXXX") || die "could not create a temporary file in $META_DIR"
    PENDING_TMP=$tmp
    {
        printf 'sumshade-installer-manifest 1\n'
        for role in "${ROLES[@]}"; do
            printf 'path\t%s\t%s\n' "$role" "$(role_path "$role")"
        done
        case "$META_ORIGIN" in
            created|preexisting) printf 'dir\tmeta\t%s\n' "$META_ORIGIN" ;;
        esac
        for entry in "$@"; do
            printf 'hash\t%s\t%s\n' "${entry%% *}" "${entry#* }"
        done
    } > "$tmp" || die "could not write $tmp"
    chmod 644 -- "$tmp" || die "could not set permissions on $tmp"
    if [[ -L "$MANIFEST_PATH" ]] || { [[ -e "$MANIFEST_PATH" ]] && [[ ! -f "$MANIFEST_PATH" ]]; }; then
        die "$MANIFEST_PATH was replaced while installing; refusing to overwrite it."
    fi
    mv -f -T -- "$tmp" "$MANIFEST_PATH" || die "could not write $MANIFEST_PATH"
    PENDING_TMP=''
}

# Places $2 (a file in $WORK) at the role path, given the preflight state.
place_file() {
    local role=$1 src=$2 mode=$3 expected=$4 path dir tmp state
    path=$(role_path "$role")
    dir=$(dirname -- "$path")
    tmp=$(mktemp "$dir/.sumshade-install.XXXXXX") || die "could not create a temporary file in $dir"
    PENDING_TMP=$tmp
    cat -- "$src" > "$tmp" || die "could not write $tmp"
    chmod "$mode" -- "$tmp" || die "could not set permissions on $tmp"
    # Recheck right before replacing in case something changed since preflight.
    state=$(entry_state "$role")
    if [[ "$state" != "$expected" ]]; then
        if [[ "$state" == owned || "$state" == absent ]]; then
            : # Still safe: either ours or free.
        else
            refuse_entry "$role" "$state" install
        fi
    fi
    if [[ "$state" == absent ]]; then
        # No-clobber placement: fail rather than replace anything created meanwhile.
        if ln -T -- "$tmp" "$path" 2>/dev/null; then
            rm -f -- "$tmp"
        else
            mv -n -T -- "$tmp" "$path" 2>/dev/null || true
            if [[ -e "$tmp" ]]; then
                die "$path appeared while installing; refusing to overwrite it."
            fi
        fi
    else
        mv -f -T -- "$tmp" "$path" || die "could not replace $path"
    fi
    PENDING_TMP=''
}

# Desktop Entry Specification: quote the argument, escape \ " ` $ inside the
# quotes, then apply string-value escaping (\ -> \\) and double literal %.
desktop_exec_arg() {
    local s=$1
    s=${s//\\/\\\\}
    s=${s//\"/\\\"}
    s=${s//\`/\\\`}
    s=${s//\$/\\\$}
    s="\"$s\""
    s=${s//\\/\\\\}
    s=${s//%/%%}
    printf '%s' "$s"
}

runtime_check() {
    local bin=$1 out missing
    command -v ldd >/dev/null 2>&1 || return 0
    # ldd fails for non-dynamic files; only "not found" lines matter.
    out=$(ldd -- "$bin" 2>/dev/null) || return 0
    missing=$(printf '%s\n' "$out" | awk '/=> not found/ { print $1 }') || true
    if [[ -n "$missing" ]]; then
        printf '%s: error: Sumshade needs shared libraries that are not installed:\n' "$PROG" >&2
        printf '  %s\n' $missing >&2
        # Keep this package list identical to RUNTIME_PACKAGES in the
        # workflows, packaging/INSTALL.txt and README.md.
        printf '%s: on Ubuntu 24.04 install the runtime packages first (see INSTALL.txt):\n' "$PROG" >&2
        printf '  sudo apt install libqt6widgets6t64 libqt6network6t64 qt6-qpa-plugins libxcb1\n' >&2
        if [[ $'\n'"$missing" == *$'\n'libQt6Network.so* ]]; then
            printf '%s: libQt6Network.so.6 (Qt Network) is in libqt6network6t64; Sumshade needs it for its single-instance launcher.\n' "$PROG" >&2
        fi
        printf '%s: nothing was changed.\n' "$PROG" >&2
        exit 1
    fi
}

do_install() {
    PHASE=install-preflight
    local src_dir payload_bin payload_desktop self
    src_dir=$(cd -P -- "$(dirname -- "$0")" && pwd) || die 'could not locate the extracted archive.'
    self="$src_dir/$PROG"
    payload_bin="$src_dir/bin/sumshade"
    payload_desktop="$src_dir/share/applications/sumshade.desktop"
    if [[ "$src_dir" == "$META_DIR" ]]; then
        die 'this is the installed uninstaller; run install.sh from the extracted release archive.'
    fi
    [[ -f "$payload_bin" && ! -L "$payload_bin" ]] || die "missing $payload_bin; run install.sh from the extracted release archive."
    [[ -f "$payload_desktop" && ! -L "$payload_desktop" ]] || die "missing $payload_desktop; run install.sh from the extracted release archive."
    [[ -f "$self" ]] || die "could not find the installer script itself at $self."
    if [[ -f "$src_dir/SHA256SUMS" ]]; then
        (cd -- "$src_dir" && sha256sum --check --status --strict SHA256SUMS) ||
            die 'the extracted archive failed its SHA256SUMS check; download and extract it again.'
    else
        die "missing $src_dir/SHA256SUMS; run install.sh from an intact extracted release archive."
    fi
    runtime_check "$payload_bin"

    WORK=$(mktemp -d "${TMPDIR:-/tmp}/sumshade-install.XXXXXX") || die 'could not create a temporary directory.'
    cp -- "$payload_bin" "$WORK/bin" || die "could not read $payload_bin"
    cp -- "$self" "$WORK/uninstaller" || die "could not read $self"
    local exec_value line saw_exec=0
    exec_value=$(desktop_exec_arg "$BIN_PATH")
    while IFS= read -r line || [[ -n "$line" ]]; do
        case "$line" in
            Exec=*) printf 'Exec=%s\n' "$exec_value"; saw_exec=1 ;;
            TryExec=*) ;;
            *) printf '%s\n' "$line" ;;
        esac
    done < "$payload_desktop" > "$WORK/desktop" || die 'could not prepare the desktop entry.'
    (( saw_exec )) || die "$payload_desktop has no Exec line."

    local -A new_hash=()
    local role
    for role in "${ROLES[@]}"; do
        new_hash[$role]=$(file_hash "$WORK/$role")
    done

    load_manifest
    local -A state=()
    for role in "${ROLES[@]}"; do
        state[$role]=$(entry_state "$role")
        case "${state[$role]}" in
            absent|owned) ;;
            *) refuse_entry "$role" "${state[$role]}" overwrite ;;
        esac
    done
    if (( ! HAVE_MANIFEST )) && [[ -e "$META_DIR" ]]; then
        # Directory without a manifest: only proceed if it holds none of our names.
        if [[ -e "$UNINSTALLER_PATH" || -L "$UNINSTALLER_PATH" ]]; then
            refuse_entry uninstaller foreign overwrite
        fi
    fi
    check_dir_usable "$BIN_DIR"
    check_dir_usable "$APPS_DIR"
    check_dir_usable "$META_DIR"

    local all_owned=1
    for role in "${ROLES[@]}"; do
        if [[ "${state[$role]}" != owned || "$(file_hash "$(role_path "$role")")" != "${new_hash[$role]}" ]]; then
            all_owned=0
        fi
    done

    PHASE=install
    mkdir -p -- "$BIN_DIR" "$APPS_DIR" "$(dirname -- "$META_DIR")" || die 'could not create the installation directories.'
    # Establish who owns the bookkeeping directory. With a manifest, keep its
    # recorded provenance (unknown stays unknown, so it is never removed).
    # Without one, only a successful non -p mkdir proves we created it.
    if mkdir -- "$META_DIR" 2>/dev/null; then
        (( HAVE_MANIFEST )) || META_ORIGIN=created
    else
        [[ -L "$META_DIR" ]] && die "$META_DIR became a symlink; refusing to continue."
        [[ -d "$META_DIR" ]] || die "could not create $META_DIR"
        (( HAVE_MANIFEST )) || META_ORIGIN=preexisting
    fi
    [[ -L "$META_DIR" ]] && die "$META_DIR became a symlink; refusing to continue."

    # Record old and new hashes first so an interrupted run stays recoverable.
    local entries=() h
    for role in "${ROLES[@]}"; do
        for h in ${MANIFEST_HASHES[$role]-}; do
            [[ "$h" == "${new_hash[$role]}" ]] || entries+=("$role $h")
        done
        entries+=("$role ${new_hash[$role]}")
    done
    CHANGED=1
    write_manifest "${entries[@]}"

    place_file bin "$WORK/bin" 755 "${state[bin]}"
    place_file uninstaller "$WORK/uninstaller" 755 "${state[uninstaller]}"
    place_file desktop "$WORK/desktop" 644 "${state[desktop]}"

    entries=()
    for role in "${ROLES[@]}"; do
        entries+=("$role ${new_hash[$role]}")
    done
    write_manifest "${entries[@]}"
    PHASE=''

    if (( all_owned )); then
        note 'Sumshade was already installed with these files; reinstalled.'
    else
        note 'Sumshade installed.'
    fi
    note "  executable:    $BIN_PATH"
    note "  app-menu entry: $DESKTOP_PATH"
    note "  uninstall with: \"$UNINSTALLER_PATH\""
    case ":${PATH-}:" in
        *":$BIN_DIR:"*|*":$BIN_DIR/:"*) ;;
        *) note "note: $BIN_DIR is not on PATH; use the full path $BIN_PATH for shortcuts." ;;
    esac
}

do_uninstall() {
    PHASE=uninstall-preflight
    load_manifest
    local role state any=0
    if (( ! HAVE_MANIFEST )); then
        for role in "${ROLES[@]}"; do
            local p
            p=$(role_path "$role")
            if [[ -e "$p" || -L "$p" ]]; then
                printf '%s: %s exists but is not recorded as installed by the Sumshade installer; leaving it in place.\n' \
                    "$PROG" "$p" >&2
                any=1
            fi
        done
        if (( any )); then
            die 'no Sumshade installer manifest was found for this HOME and XDG_DATA_HOME; nothing was removed.'
        fi
        note "Sumshade is not installed for this user (no manifest at $MANIFEST_PATH); nothing to remove."
        return 0
    fi

    local -A states=()
    for role in "${ROLES[@]}"; do
        states[$role]=$(entry_state "$role")
        case "${states[$role]}" in
            absent|owned) ;;
            *) refuse_entry "$role" "${states[$role]}" remove ;;
        esac
    done

    PHASE=uninstall
    CHANGED=1
    for role in bin desktop uninstaller; do
        [[ "${states[$role]}" == owned ]] || continue
        local path
        path=$(role_path "$role")
        state=$(entry_state "$role")
        case "$state" in
            owned) rm -f -- "$path" || die "could not remove $path" ;;
            absent) ;;
            *) refuse_entry "$role" "$state" remove ;;
        esac
        note "removed $path"
    done
    if [[ -L "$MANIFEST_PATH" || ! -f "$MANIFEST_PATH" ]]; then
        die "$MANIFEST_PATH changed during uninstall; leaving it."
    fi
    rm -f -- "$MANIFEST_PATH" || die "could not remove $MANIFEST_PATH"
    case "$META_ORIGIN" in
        created)
            rmdir -- "$META_DIR" 2>/dev/null ||
                note "kept $META_DIR because it contains other files."
            ;;
        preexisting)
            note "kept $META_DIR because it existed before Sumshade was installed."
            ;;
        *)
            note "kept $META_DIR because the installer did not record creating it."
            ;;
    esac
    PHASE=''
    note 'Sumshade uninstalled. Session data and history were kept.'
}

main "$@"
