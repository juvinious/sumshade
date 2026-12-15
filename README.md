# Sumshade

Sumshade (formerly QuickCalc) is a compact, dark Qt Widgets calculator for Linux, inspired by Flameshot's overlay. It does not require or integrate with Flameshot. It remembers where you left off, but has no history browser, expression parser, or global hotkey. See the [cursory GitHub naming check](docs/naming-check.md) for the search results and their limits.

## Build and launch

You need a C++17 compiler, CMake 3.20 or later, Make or Ninja, and Qt 6.2 or later with the Widgets development module. Install Qt's platform plugin for your desktop (`xcb` for X11 or `wayland` for native Wayland). For the dimmed X11 overlay, also install `pkg-config` (or `pkgconf`) and the XCB development files before configuring. Without XCB development files or a way for CMake to find them, the build uses the frameless fallback.

On Debian/Ubuntu, the development packages are `qt6-base-dev` and `libxcb1-dev`. The platform plugins may be packaged separately (`qt6-qpa-plugins` and `qt6-wayland`, depending on the release).

From the source directory, using a single-config generator such as Make or Ninja:

```sh
cmake -S . -B build -DBUILD_TESTING=OFF
cmake --build build
./build/sumshade
```

### Update shortcuts and window rules

Sumshade does not register a system-wide shortcut. Create a **custom keyboard shortcut** in your desktop settings or edit your existing shortcut to point to the absolute path to `build/sumshade` (quote the path if it contains spaces). The CMake target is `sumshade`; it does not build a `quickcalc` alias. A reused build directory can still contain the old binary, so a shortcut pointing to it may launch the old app instead of failing.

If you made a `.desktop` launcher, update its `Exec=` command and set `Name=Sumshade`. The project does not ship or update a `.desktop` file. If your desktop groups windows by desktop-file ID, use `sumshade.desktop` for your launcher; update any pins that referred to `quickcalc.desktop` if you rename the file. If you use `StartupWMClass=`, change a `quickcalc` match to `sumshade`.

Update custom rules that match the old identifiers. These are the defaults without desktop or Qt overrides, verified with Qt 6.10.2:

| Match | QuickCalc | Sumshade |
| --- | --- | --- |
| Window title (X11, XWayland, and native Wayland) | `QuickCalc` | `Sumshade` |
| Native Wayland `xdg-shell` app ID (Qt desktop file name, without `.desktop`) | `quickcalc` | `sumshade` |
| X11 / XWayland `WM_CLASS` (instance, class) | `"quickcalc", "quickcalc"` | `"sumshade", "sumshade"` |
| X11 / XWayland `_GTK_APPLICATION_ID` and `_KDE_NET_WM_DESKTOP_FILE` | `quickcalc` | `sumshade` |

Use the match fields your compositor or window manager supports. A rule based on the executable name or path also needs the updated command name. These changes do not affect [saved sessions](#local-session-and-recent-results).

## Controls

| Action | Button | Keyboard |
| --- | --- | --- |
| Enter a number | `0`–`9`, `.` | `0`–`9`, `.` |
| Add, subtract, multiply, divide | `+`, `−`, `×`, `÷` | `+`, `-`, `*`, `/` |
| Evaluate | `=` | `=`, Enter/Return, keypad Enter |
| Reset calculation and saved results | `AC` | `C` or Delete (also a hardware Clear key if present) |
| Delete the last entry character | `⌫` | Backspace |
| Dismiss Sumshade | Click the dimmed backdrop when present | Escape |

The display shows the calculation as you type it, using `+`, `-`, `*`, and `/`: for example, `2+`, then `2+3`, then `5` after evaluation. This works with both the keyboard and the on-screen keypad.

Numeric keypad digits and operators work with Num Lock on; a keypad decimal comma is treated as `.`. Calculator keys also work when a keypad button has focus. You can select and copy the read-only display text with Ctrl+C; this does not clear the calculation. If division by zero shows an error, use **AC** or a Clear binding to start over.

## Local session and recent results

Sumshade restores the display and any unfinished operation on launch. It saves the current calculation and up to 32 of the most recent completed results locally in a versioned `session.json` file. There is no UI for viewing or recalling those results.

Sumshade still reads and writes QuickCalc's original version-1 session file in place; there is no move, copy, or conversion to perform. With an absolute `XDG_STATE_HOME`, the file is `$XDG_STATE_HOME/quickcalc/session.json`; if the variable is unset, empty, or relative, the file is `~/.local/state/quickcalc/session.json`. Keep the same state directory when switching executables. If you also run an old QuickCalc binary, it uses the same file, so avoid running both against it at once.

Each calculator key attempts an atomic save. Dismissal is not a reset. **AC** and all Clear bindings reset the display to `0`, cancel any unfinished operation, and save an empty list of results. If state is missing, unreadable, or invalid, Sumshade starts in the default state. If a write fails, you can keep calculating, but that change might not survive relaunch.

## Overlay and fallback

- **Composited X11 (`xcb`):** Sumshade requests one frameless, above-normal window over the display containing the pointer at launch (primary display if none is detected). The calculator is centered on that display; the translucent backdrop dims that display only. A backdrop click dismisses the overlay and is not passed through. The window manager still controls focus, stacking, and placement; Sumshade does not override system windows or reposition itself as the pointer moves.
- **X11 fallback:** If Sumshade cannot use a translucent overlay (for example, no compositor, no suitable alpha visual, or a build without XCB development support), it requests a compact frameless window centered in the chosen screen's available area. Panel space can be included if Qt cannot obtain the work area, especially with multiple monitors.
- **Native Wayland:** Sumshade uses the compact frameless fallback. The compositor controls placement and stacking. Running via XWayland does not guarantee the X11 overlay or its placement.

Neither mode has an in-app close button. Use Escape in either mode; the fallback has no dimming or outside-click dismissal.

## Verification

The check script performs a fresh out-of-source build and runs `core.calculator`, `session.storage`, and `gui.calculator_window`. It needs Bash, the build tools above, Qt Test, and Qt's `offscreen` plugin; neither Qt Test nor `offscreen` is needed for the production-only build.

```sh
./scripts/check.sh
```

Add `--x11` to also test a separate **production-only `sumshade` executable** on private Xvfb servers with no window manager. The smoke test checks centered fallback geometry, mouse and keyboard arithmetic, error recovery, and Escape. The restart test drives the GUI across fresh launches with isolated state directories. It checks restoration and completion of an unfinished calculation, retained results, reset across launches via AC and Delete, and usable calculation when state is missing, malformed, or cannot be written. For compatibility, it also launches Sumshade from fresh copies of a checked-in QuickCalc v1 fixture: it verifies the restored expression, checks that evaluation retains the old results, then clears and relaunches with each of AC and Delete. Python reads the state file to check history, which the GUI does not expose. The fixture is synthetic; no real user state is used.

```sh
./scripts/check.sh --x11
```

This mode requires `Xvfb`, `xvfb-run`, `xauth`, `xdotool`, `xclip`, `timeout`, `python3`, and Qt's `xcb` plugin. Missing prerequisites fail the check rather than silently skipping it.

### Opt-in nested desktop checks

Each command builds and runs the production executable (`BUILD_TESTING=OFF`). These checks start their own cookie-authenticated X displays, use a private Wayland socket and separate home, configuration, and state directories, and do not send input to the calling desktop. The configure and build steps each have a 120-second deadline, and the desktop driver has a 75-second deadline. The driver stops and waits for the processes it launched before `check.sh` removes its scratch directory. A missing tool, unsupported fixture, failed assertion, or scratch-removal error exits nonzero; there are no skipped passes.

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

#### Checkout-local tools on Ubuntu

On **Ubuntu 26.04 LTS x86-64 (amd64)**, run this from a writable checkout as a regular user if you do not have the nesting tools on `PATH`:

```sh
./scripts/check-desktop-local.sh
```

With no arguments it downloads the tools once and runs all four modes in the order shown above. It reports each exit status and, if any mode fails, returns the first nonzero status after running the rest. To run only one mode, pass its flag, for example `./scripts/check-desktop-local.sh --desktop-wayland`.

This entry point requires Bash, APT, `dpkg-deb`, network access to the configured Ubuntu repositories, and existing package indexes covering `main` and `universe`. All other build tools, Qt plugins, and fixture dependencies listed above must already be available. For an APT error, check that the existing indexes contain the packages and that the configured mirrors are reachable.

The script uses `apt-get download` for `xserver-xephyr`, `weston`, `xwayland`, `libweston-14-0`, `libaml0t64`, `libei1`, `libfreerdp-server3-3`, `libneatvnc0`, `liboeffis1`, and `libseat1`. It extracts them into a unique `.check-build.tools.*` directory in the checkout and removes that directory on exit. It does not install packages, update indexes, or change package sources. The tool and library search paths and Weston's module map, data directory, and helper directory are set only for the `check.sh` subprocesses.

#### Results on Sumshade

On Ubuntu 26.04.1 with Qt 6.10.2, `./scripts/check.sh --x11` exited 0 (core, storage, offscreen GUI, bare-Xvfb smoke, and legacy session restart). `./scripts/check-desktop-local.sh` exited 0: all four of these child commands ran against production-only `sumshade` binaries, with no skipped modes.

| Exact child argv | Exit | Coverage |
| --- | --- | --- |
| `["./scripts/check.sh", "--desktop-x11"]` | 0 | XFWM/Xephyr at 1×, two side-by-side monitors: X11 identity, overlay geometry, dimming and stacking, no close control, live input and restart, Escape, and backdrop dismissal without click-through. |
| `["./scripts/check.sh", "--desktop-wayland"]` | 0 | Native Weston at 1×: `sumshade` app ID and `Sumshade` title, compact fallback without dimming or a close control, input, Escape, and no outside-click dismissal. Placement was left to Weston. |
| `["./scripts/check.sh", "--desktop-xwayland"]` | 0 | Weston/XWayland at 1×: X11 identity, centered alpha overlay without a close control, dimming, input, Escape, and backdrop dismissal. XWayland stacking against ordinary windows was not verified. |
| `["./scripts/check.sh", "--no-pkg-config"]` | 0 | XFWM/Xephyr at 1×: no compiled XCB overlay, X11 identity, centered frameless fallback without a close control, no dimming or outside-click dismissal, input, and Escape. |

#### Historical QuickCalc desktop results

These runs predate the Sumshade rename and the removal of the in-app close button. They are retained for fixture and cleanup context.

Ubuntu 26.04.1, Qt 6.10.2, XFWM 4.20.0, Xephyr 21.1.22, Weston 14.0.2, and Xwayland 24.1.10. Before running the bootstrap, direct calls to the four `check.sh` commands below each exited 1 before configuring: `--desktop-x11` and `--no-pkg-config` required `Xephyr`; `--desktop-wayland` and `--desktop-xwayland` required `weston`. These reproduced the combined-base prerequisite failures.

With `Xephyr`, `weston`, and `Xwayland` all absent from the caller's `PATH`, the first `["./scripts/check-desktop-local.sh"]` run downloaded and extracted all ten packages. The first three child commands below exited 0. The `--no-pkg-config` assertions completed, but the child exited 1 during scratch cleanup (`rm: cannot remove '…/desktop': Directory not empty`, with an Xfconf directory left behind). The wrapper returned 1 and removed its tool directory. The leftover child directory was removed before rerunning.

A fresh `["./scripts/check-desktop-local.sh"]` invocation, again without those three tools on `PATH`, downloaded and extracted the packages again, ran the commands below, and exited 0. No check scratch directories remained, and none of the tools were added to the caller's `PATH`.

| Exact child argv | Exit | Nested layout and observations |
| --- | --- | --- |
| `["./scripts/check.sh", "--desktop-x11"]` | 0 | XFWM/Xephyr, Qt `xcb`: one X root with two side-by-side 800×650 RandR monitors at 1×, no panels. Launches on each monitor mapped an 800×650 alpha window and a centered 308×394 card, with zero frame extents and the overlay above the ordinary `xev` window in the EWMH stack. White sentinel pixels changed from `(255,255,255)` to `(105,105,105)` on the selected monitor and stayed white at the sampled location on the other. Keypad clicks and keyboard input survived dismissal and relaunch (`7 + 8.` resumed and completed as `15.5`). Escape, `✕`, and backdrop click restored the baseline frame. The sentinel saw neither press nor release from the backdrop click, but saw both from the identical click after dismissal. |
| `["./scripts/check.sh", "--desktop-wayland"]` | 0 | Weston nested on Xvfb, Qt `wayland`, one 1024×768 output at 1×, no panels, XWayland disabled. The native `xdg-shell` surface was 308×394; Weston placed it without a centering assertion. The surrounding output stayed unchanged apart from the test cursor. An outside click did not dismiss; keypad and keyboard input, Escape, and `✕` worked. |
| `["./scripts/check.sh", "--desktop-xwayland"]` | 0 | Separate Weston run on Xvfb, Qt `xcb` on Weston's Xwayland, same 1024×768 layout. This fixture chose an alpha overlay, not the fallback. The centered card rendered over a background shaded from `(80,120,149)` to `(33,49,61)` with no visible title bar in the output. Input and all three dismissal paths worked. Weston reported nonzero `_NET_FRAME_EXTENTS` (`38, 38, 59, 38`) and an empty `_NET_WM_STATE` despite the no-decoration hint. **XWayland stacking against ordinary windows was not verified.** |
| `["./scripts/check.sh", "--no-pkg-config"]` | 0 | XFWM/Xephyr with the two-monitor layout above and the compositor selection present. The build without `QUICKCALC_HAVE_XCB` or the direct XCB selection-owner import opened an opaque compact frameless window centered on the right monitor. Both sampled sentinel pixels stayed unchanged, and the window stayed open when the exposed sentinel was clicked. Input and `✕` worked. |

The earlier exploratory Xephyr and Weston probes were used to choose fixtures, not counted as passes. In particular, using Xephyr's two `-screen` arguments with Xinerama exposed two heads but did not make both visible to Qt via RandR; the tracked check instead splits a single composited X root with `xrandr --setmonitor`. The Weston probe showed compact native placement and a different XWayland path; the checks above independently exercised both with the integrated binary. `["./scripts/check.sh", "--x11"]` also exited 0: the core, storage, and offscreen GUI tests passed, as did the bare-Xvfb smoke and session-restart checks. Those checks do not cover compositor behavior.

#### Scratch cleanup follow-up

Traces on `7243c27` showed that the private bus activated `xfconfd`, which wrote under `desktop/config/xfce4/xfconf` and exited after the bus. The driver waited for the bus, not for `xfconfd`, so a pending settings flush could race scratch removal. The historical `Directory not empty` error above did not recur in the traced baseline runs. The fixture now disables bus activation, launches `xfconfd` directly, and waits for XFWM, then Xfconf, then the bus before scratch removal.

On the same Ubuntu release, three fresh `--no-pkg-config` runs were traced with:

```bash
# $audit is a writable directory for the trace files.
for i in 1 2 3; do
    strace -f -tt -s 300 -o "$audit/fixed-$i.trace" \
        -e trace=execve,exit_group,kill,wait4,mkdir,mkdirat,unlinkat,rename,renameat,renameat2 \
        ./scripts/check-desktop-local.sh --no-pkg-config
done
```

All three wrappers and child checks exited 0. In every trace, Xvfb, Xephyr, both `xev` sentinels, QuickCalc, XFWM, Xfconf, and the private bus had exited and been reaped before scratch removal. None of their PIDs or either scratch directory remained. An interrupted run with a queued private Xfconf write confirmed that `xfconfd` flushed the write during shutdown and was reaped before removal; the check exited 1 with no scratch left. A deliberately unreadable subdirectory caused removal to fail with a diagnostic and exit 1; the test directory was then restored and removed. A fresh `./scripts/check-desktop-local.sh` passed all four modes, and `./scripts/check.sh --x11` passed the core, storage, GUI, smoke, and restart checks.

#### Physical desktop checklist

No physical desktop, mixed-DPI or fractional-scale setup, vertically offset monitor layout, panel work area, compositor window rule, XWayland stacking against ordinary windows, or other compositor was exercised. The nested checks assert geometry and inspect composited pixels; they do not replace a visual check on a real desktop.

For a desktop test, record the desktop and compositor/window manager, Qt backend (`xcb` or `wayland`), display layout/scales, and which steps passed:

1. **Composited X11:** Start with the pointer away from the center and an ordinary window underneath. Confirm that the frameless calculator opens centered and above ordinary windows, with a visibly translucent backdrop on the chosen display. Check that the keypad is legible and that clicking inside it performs arithmetic without dismissal.
2. **Dismissal:** Check that there is no in-app close button. Try Escape and a backdrop click in separate launches. Each should remove both calculator and dimming. Place a harmless clickable control underneath the backdrop and verify that it does not receive the dismissing click.
3. **Multiple displays:** Relaunch with the pointer on each display, including a non-primary one, with mixed scales or offsets if available. Confirm that only the chosen display is dimmed and that the card is centered on it. Note any panel, focus, or window-manager effects.
4. **Fallback and native Wayland:** Test X11 without compositing and a native Wayland launch (`QT_QPA_PLATFORM=wayland ./build/sumshade`). Expect a compact frameless window, no dimming, and no outside-click dismissal. Check input, the absence of a close button, and Escape dismissal. Note Wayland placement and, if configured, verify a compositor rule separately. If testing XWayland, record it separately from native Wayland.
5. **Session:** To avoid changing normal history, launch each time with the same temporary absolute `XDG_STATE_HOME`. Enter `7 + 8.`, dismiss, reopen to `7+8.`, and finish with `5 =` to get `15.5`. Reopen and confirm the result. Use AC, dismiss, and relaunch to `0`; repeat with Delete after a new calculation. Verify keypad input, Backspace, Ctrl+C, and error recovery as needed.
