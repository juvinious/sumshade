# Testing Sumshade

## Standard checks

From the source directory:

```sh
./scripts/check.sh
```

This creates a fresh out-of-source build and runs `core.calculator`, `session.storage`, and `gui.calculator_window`. It needs Bash, the [build prerequisites](../README.md#build-and-launch), Qt Test, and Qt's `offscreen` plugin. Neither Qt Test nor `offscreen` is needed for a production-only build.

## X11 smoke and session restart

```sh
./scripts/check.sh --x11
```

This adds a separate **production-only** `sumshade` build and drives it on private Xvfb servers with no window manager. It is the suite configured for GitHub Actions on pull requests and pushes to `main`; hosted Xvfb coverage does not include compositor behavior or physical desktops.

- The smoke test checks centered fallback geometry, mouse and keyboard arithmetic, error recovery, and Escape.
- The restart test uses isolated state directories across launches. It checks restoration and completion of unfinished arithmetic, retained results, reset via AC and Delete across launches, and usable calculation when state is missing, malformed, or cannot be written. It also checks that Sumshade restores a [synthetic QuickCalc v1 session](../tests/gui/fixtures/quickcalc-session-v1.json), retains its results when evaluating, and clears them on reset. Each Clear test starts from a fresh fixture copy; no real user state is used. Python checks the history on disk because the GUI does not expose it.

This mode also requires `Xvfb`, `xvfb-run`, `xauth`, `xdotool`, `xclip`, `timeout`, `python3`, and Qt's `xcb` plugin. Missing prerequisites fail the check rather than silently skipping it.

## Opt-in nested desktop checks

Each command builds and runs the production executable (`BUILD_TESTING=OFF`). These checks start their own cookie-authenticated X displays, use separate home, configuration, and state directories, and do not send input to the calling desktop. The Weston checks also use a private Wayland socket. The configure and build steps each have a 120-second deadline, and the desktop driver has a 75-second deadline. The driver stops and waits for the processes it launched before `check.sh` removes its scratch directory. A missing tool, unsupported fixture, failed assertion, or scratch-removal error exits nonzero; there are no skipped passes.

```sh
./scripts/check.sh --desktop-x11
./scripts/check.sh --desktop-wayland
./scripts/check.sh --desktop-xwayland
./scripts/check.sh --no-pkg-config
```

- **All four** need the production build tools, Bash, `Xvfb`, `xauth`, `mcookie`, `xdotool`, `xwininfo`, ImageMagick `import` for X11 RGB capture, `python3`, GNU `timeout`, and `nm`. ImageMagick must allow reading the private Xvfb output window.
- **`--desktop-x11` and `--no-pkg-config`** additionally need `Xephyr`, XFWM 4 with compositing and Xfconf, `dbus-daemon`, `dbus-send`, `xrandr` with RandR 1.5 monitor support, `xprop`, `xev`, `stdbuf`, `libX11.so.6`, and Qt's `xcb` plugin. The fixture looks for `xfconfd` on `PATH` or uses the absolute `Exec` path in the installed `org.xfce.Xfconf.service` file under `/usr/local/share` or `/usr/share`. The `--desktop-x11` check additionally needs `xclip`, `pkg-config`, and XCB development files. The fixture requires Qt to recognize both virtual RandR monitors; it fails rather than falling back to a single monitor.
- **`--desktop-wayland` and `--desktop-xwayland`** need Weston with its X11 backend, Pixman renderer, and desktop shell (tested with Weston 14.0.2). The native Wayland check needs Qt's `wayland` plugin. The XWayland check needs Weston's XWayland module, `Xwayland`, `xprop`, `libX11.so.6`, Qt's `xcb` plugin, `pkg-config`, and XCB development files. It exercises Weston from parent X11 input, not by faking Wayland input or connecting to an existing compositor.

To reproduce just the production build with CMake's pkg-config discovery disabled, use a fresh directory:

```sh
cmake -S . -B build/no-pkg-config -DBUILD_TESTING=OFF -DCMAKE_DISABLE_FIND_PACKAGE_PkgConfig=TRUE
cmake --build build/no-pkg-config
```

`--no-pkg-config` does this in a scratch build, checks that `SUMSHADE_HAVE_XCB` is absent from the compile commands and that `sumshade` does not directly import `xcb_get_selection_owner`, then runs the fallback over a compositor that owns the X11 compositing selection. Qt's `xcb` plugin can still use XCB; the optional Sumshade overlay implementation is the code omitted from this build.

### Checkout-local tools on Ubuntu

On **Ubuntu 26.04 LTS x86-64 (amd64)**, run this from a writable checkout as a regular user if you do not have the nesting tools on `PATH`:

```sh
./scripts/check-desktop-local.sh
```

With no arguments it downloads the tools once and runs all four modes in the order shown above. It reports each exit status and, if any mode fails, returns the first nonzero status after running the rest. To run only one mode, pass its flag, for example `./scripts/check-desktop-local.sh --desktop-wayland`.

This entry point requires Bash, APT, `dpkg-deb`, network access to the configured Ubuntu repositories, and existing package indexes covering `main` and `universe`. All other build tools, Qt plugins, and fixture dependencies listed above must already be available. For an APT error, check that the existing indexes contain the packages and that the configured mirrors are reachable.

The script uses `apt-get download` for `xserver-xephyr`, `weston`, `xwayland`, `libweston-14-0`, `libaml0t64`, `libei1`, `libfreerdp-server3-3`, `libneatvnc0`, `liboeffis1`, and `libseat1`. It extracts them into a unique `.check-build.tools.*` directory in the checkout and removes that directory on exit. It does not install packages, update indexes, or change package sources. The tool and library search paths and Weston's module map, data directory, and helper directory are set only for the `check.sh` subprocesses.

See the [previous nested desktop results](desktop-test-results.md) for fixture observations and cleanup history.

## Physical desktop checklist

The [previous nested runs](desktop-test-results.md) did not exercise physical desktops, mixed-DPI or fractional scaling, vertically offset monitors, panel work areas, compositor window rules, XWayland stacking against ordinary windows, or compositors other than the fixtures. Nested geometry and pixel assertions do not replace a visual check on a real desktop.

For a desktop test, record the desktop and compositor/window manager, Qt backend (`xcb` or `wayland`), display layout/scales, and which steps passed:

1. **Composited X11:** Start with the pointer away from the center and an ordinary window underneath. Confirm that the frameless calculator opens centered and above ordinary windows, with a visibly translucent backdrop on the chosen display. Check that the keypad is legible and that clicking inside it performs arithmetic without dismissal.
2. **Dismissal:** Check that there is no in-app close button. Try Escape and a backdrop click in separate launches. Each should remove both calculator and dimming. Place a harmless clickable control underneath the backdrop and verify that it does not receive the dismissing click.
3. **Multiple displays:** Relaunch with the pointer on each display, including a non-primary one, with mixed scales or offsets if available. Confirm that only the chosen display is dimmed and that the card is centered on it. Note any panel, focus, or window-manager effects.
4. **Fallback and native Wayland:** Test X11 without compositing and a native Wayland launch (`QT_QPA_PLATFORM=wayland ./build/sumshade`). Expect a compact frameless window, no dimming, and no outside-click dismissal. Check input, the absence of a close button, and Escape dismissal. Note Wayland placement and, if configured, verify a compositor rule separately. If testing XWayland, record it separately from native Wayland.
5. **Session:** To avoid changing normal history, launch each time with the same temporary absolute `XDG_STATE_HOME`. Enter `7 + 8.`, dismiss, reopen to `7+8.`, and finish with `5 =` to get `15.5`. Reopen and confirm the result. Use AC, dismiss, and relaunch to `0`; repeat with Delete after a new calculation. Verify keypad input, Backspace, Ctrl+C, and error recovery as needed.
