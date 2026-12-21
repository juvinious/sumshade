# Installed-archive desktop check

`scripts/check-installed-desktop.sh --archive PATH [--fetch-tray-host] [--require-wm]`
checks a **real** archive produced by `scripts/package-linux.sh` (fixture
archives are refused; nothing is rebuilt). The driver is
`tests/install/installed_desktop.sh`. Fixture-only installer evidence stays in
`scripts/check-install.sh --fixture` and is never accepted here.

## What it does

1. Resolves `PATH` (relative to the caller) before changing directories,
   verifies the name, the optional `.sha256` sidecar and the package's
   `SHA256SUMS`, and prints the archive and packaged-binary SHA-256 and the
   system Qt the binary resolves.
2. Creates a temporary tree under `$TMPDIR` (refused if inside the checkout)
   with its own `HOME`, `XDG_*` directories and runtime directory, and runs the
   archive's `install.sh` from `/` with `env -i` (no privileges). The extracted
   package is then deleted so nothing can run from it.
3. Starts a private, cookie-authenticated `Xvfb` (`-displayfd`, no TCP) and a
   real XEmbed tray host, `stalonetray`, which must own `_NET_SYSTEM_TRAY_S0`.
   D-Bus is disabled, so Qt uses the XEmbed tray.
4. **Phase 1, bare X11 (no window manager):**
   - `gtk-launch sumshade` (the installed XDG application ID, looked up in the
     temporary `XDG_DATA_HOME/applications`) with `PATH=/usr/bin:/bin`, so only
     the absolute `Exec` can start the program; asserts exactly one process
     whose `/proc/PID/exe` is the installed `$HOME/.local/bin/sumshade`, one
     visible `Sumshade` window owned by it, and one docked tray icon;
   - types `2+3`, hides with Escape (process and icon remain), runs the
     absolute `$HOME/.local/bin/sumshade` with no arguments from another
     directory, as a shortcut would; asserts exit 0, the same PID, exactly one
     calculator window, exactly one tray icon and the preserved `2+3`;
   - quits from the tray menu, then runs the installed executable directly
     and checks its window, icon and restored session.
5. **Phase 2, real window manager:** starts XFWM 4 (compositor off) with a
   private D-Bus and `xfconfd` on the same display and repeats the
   gtk-launch/hide/shortcut cycle on managed windows (`_NET_CLIENT_LIST`),
   checking the calculator is framed. `_NET_ACTIVE_WINDOW` is recorded as an
   observation only; focus is never asserted. Without XFWM/Xfconf the phase is
   reported as a limitation, or fails with `--require-wm`.
6. Stops every child and any process running the installed executable,
   removes the temporary tree, and fails if anything is left.

Missing prerequisites (including no tray host) exit non-zero; they never
produce a pass.

## Prerequisites (Ubuntu 24.04 x86-64)

These are the current lists, kept identical to `RUNTIME_PACKAGES` and
`DESKTOP_TEST_TOOLS` in `.github/workflows/ci.yml` and `release.yml`, the
package's `INSTALL.txt` and `docs/testing.md`.

Runtime for the archive itself (no development packages):

    sudo apt install libqt6widgets6t64 libqt6network6t64 qt6-qpa-plugins libxcb1

`libqt6network6t64` provides Qt Network (`libQt6Network.so.6`), which the
single-instance launcher links against.

Test-only tools for this check, never runtime requirements:

    sudo apt install --no-install-recommends python3 xvfb xauth util-linux \
        xdotool x11-utils xclip libgtk-3-bin libx11-6 stalonetray \
        xfwm4 xfconf dbus-daemon   # last three: window-manager phase

`stalonetray` is in `universe`. Without installing it, `--fetch-tray-host`
uses `apt-get download stalonetray` and extracts it into the temporary tree
(no installation, no privileges; needs existing APT indexes and network).

## Recorded run (historical)

This run predates the current prerequisite lists above and is kept as
recorded. It is **not** a clean Ubuntu 24.04 (Noble) verification; the clean
24.04 runtime check is the `linux-archive-runtime` workflow job (see
`docs/testing.md`).

- Host OS exercised: Ubuntu 26.04.1 LTS x86-64, not the documented 24.04
  target. Packages were installed for that host, not from the lists above,
  which were not re-verified on a 24.04 host by this run.
- Desktop environments exercised: only a private Xvfb display, bare (no
  window manager) and then under XFWM 4 with the stalonetray XEmbed tray. The
  caller's own X11 session was not used. No full desktop session (GNOME, KDE,
  Xfce panel) and no Wayland or XWayland session was exercised.
- Archive provenance: built from commit
  `86cdc63e636ee39f2e60d2bf693626ac98344aa8` with
  `scripts/package-linux.sh --version v0.0.1 --build --output-dir /tmp/sumshade-art`
  (local verification build, not a release; no tag created).
  `sumshade-v0.0.1-linux-x86_64.tar.gz` sha256
  `84cadd894fe60afdbe28d5c5edb374c670710b8c08708fa11a5c9a468359356e`;
  packaged `bin/sumshade` sha256
  `a88a62cd93fee3924f01ee7be5e79df6afef4bbd9fe8cd9ba0dec9a66f1e087b`;
  system Qt 6.10.2.
- Tools: gtk-launch 3.24.52, stalonetray 0.8.3-1build1 (fetched), xfwm4 4.20.0.
- Commands and outcomes:
  - `./scripts/check-installed-desktop.sh --archive <relative path to the archive> --fetch-tray-host --require-wm`
    from the checkout: **11 checks passed**, exit 0; bare X11 passed; xfwm4
    phase passed; temporary tree removed, no leftover processes.
  - `PATH=<extracted stalonetray>:$PATH scripts/check-installed-desktop.sh --archive sumshade-v0.0.1-linux-x86_64.tar.gz`
    from the archive's directory: 11 checks passed.
  - From `/` without stalonetray on `PATH` and without `--fetch-tray-host`:
    exit 1, `missing prerequisite stalonetray` (no false pass).
  - A `*-FIXTURE-NOT-FOR-RELEASE` archive name: refused, exit 1.
  - A missing archive: refused, exit 1.
  - The caller's `~/.local/bin/sumshade` and
    `~/.local/share/applications/sumshade.desktop` were absent before and after.
- Observations under XFWM 4: the calculator was framed; `_NET_ACTIVE_WINDOW`
  equalled the calculator after gtk-launch and after the shortcut. This is an
  observation on a test display with no competing focused application, not a
  focus guarantee.

## Limitations

- Native Wayland and XWayland were **not exercised**: no nested/headless
  compositor (weston, sway, labwc, cage, kwin_wayland, mutter) or Xwayland was
  available on the host. The check prints this probe; it never uses the
  caller's own Wayland or X session because that would not be isolated.
- Only the XEmbed tray path (stalonetray) is exercised; StatusNotifierItem
  hosts (GNOME extensions, KDE, waybar) are not.
- gtk-launch is the desktop-entry launcher used; menus of specific desktops
  (GNOME Shell, KDE) are not driven.
- No production defect was found by this check.
