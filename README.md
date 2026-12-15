# QuickCalc

A compact, dark Qt Widgets calculator for Linux, inspired by Flameshot's overlay. It does not require or integrate with Flameshot. It remembers where you left off, but has no history browser, expression parser, or global hotkey.

## Build and launch

You need a C++17 compiler, CMake 3.20 or later, Make or Ninja, and Qt 6.2 or later with the Widgets development module. Install Qt's platform plugin for your desktop (`xcb` for X11 or `wayland` for native Wayland). For the dimmed X11 overlay, also install `pkg-config` (or `pkgconf`) and the XCB development files before configuring. Without XCB development files or a way for CMake to find them, the build uses the frameless fallback.

On Debian/Ubuntu, the development packages are `qt6-base-dev` and `libxcb1-dev`. The platform plugins may be packaged separately (`qt6-qpa-plugins` and `qt6-wayland`, depending on the release).

From the source directory, using a single-config generator such as Make or Ninja:

```sh
cmake -S . -B build -DBUILD_TESTING=OFF
cmake --build build
./build/quickcalc
```

To open QuickCalc from a keyboard shortcut, create a **custom keyboard shortcut** in your desktop settings. Use the absolute path to the executable (quote it if it contains spaces), and choose an unused key combination. QuickCalc does not register a system-wide shortcut itself.

## Controls

| Action | Button | Keyboard |
| --- | --- | --- |
| Enter a number | `0`–`9`, `.` | `0`–`9`, `.` |
| Add, subtract, multiply, divide | `+`, `−`, `×`, `÷` | `+`, `-`, `*`, `/` |
| Evaluate | `=` | `=`, Enter/Return, keypad Enter |
| Reset calculation and saved results | `AC` | `C` or Delete (also a hardware Clear key if present) |
| Delete the last entry character | `⌫` | Backspace |
| Dismiss QuickCalc | In-app `✕`, or click the dimmed backdrop when present | Escape |

Numeric keypad digits and operators work with Num Lock on; a keypad decimal comma is treated as `.`. Calculator keys also work when a keypad button has focus. You can select and copy the read-only display text with Ctrl+C; this does not clear the calculation. If division by zero shows an error, use **AC** or a Clear binding to start over.

## Local session and recent results

QuickCalc restores the display and any unfinished operation on launch. It saves the current calculation and up to 32 of the most recent completed results locally in a versioned `session.json` file. There is no UI for viewing or recalling those results. With an absolute `XDG_STATE_HOME`, the file is `$XDG_STATE_HOME/quickcalc/session.json`; if the variable is unset, empty, or relative, the file is `~/.local/state/quickcalc/session.json`.

Each calculator key attempts an atomic save. Dismissal is not a reset. **AC** and all Clear bindings reset the display to `0`, cancel any unfinished operation, and save an empty list of results. If state is missing, unreadable, or invalid, QuickCalc starts in the default state. If a write fails, you can keep calculating, but that change might not survive relaunch.

## Overlay and fallback

- **Composited X11 (`xcb`):** QuickCalc requests one frameless, above-normal window over the display containing the pointer at launch (primary display if none is detected). The calculator is centered on that display; the translucent backdrop dims that display only. A backdrop click dismisses the overlay and is not passed through. The window manager still controls focus, stacking, and placement; QuickCalc does not override system windows or reposition itself as the pointer moves.
- **X11 fallback:** If QuickCalc cannot use a translucent overlay (for example, no compositor, no suitable alpha visual, or a build without XCB development support), it requests a compact frameless window centered in the chosen screen's available area. Panel space can be included if Qt cannot obtain the work area, especially with multiple monitors.
- **Native Wayland:** QuickCalc uses the compact frameless fallback. The compositor controls placement and stacking. Where supported, you can configure a desktop window rule matching title `QuickCalc` or app ID `quickcalc`. Running via XWayland does not guarantee the X11 overlay or its placement.

With the fallback there is no dimming or outside-click dismissal. Use Escape or the in-app `✕`.

## Verification

The check script performs a fresh out-of-source build and runs `core.calculator`, `session.storage`, and `gui.calculator_window`. It needs Bash, the build tools above, Qt Test, and Qt's `offscreen` plugin; neither Qt Test nor `offscreen` is needed for the production-only build.

```sh
./scripts/check.sh
```

Add `--x11` to also test a separate **production-only `quickcalc` executable** on private Xvfb servers with no window manager. The smoke test checks centered fallback geometry, mouse and keyboard arithmetic, error recovery, and Escape. The restart test drives the GUI across fresh launches with isolated state directories. It checks restoration and completion of an unfinished calculation, retained results, reset across launches via AC and Delete, and usable calculation when state is missing, malformed, or cannot be written. Python reads the state file to check history, which the GUI does not expose.

```sh
./scripts/check.sh --x11
```

This mode requires `Xvfb`, `xvfb-run`, `xauth`, `xdotool`, `xclip`, `timeout`, `python3`, and Qt's `xcb` plugin. Missing prerequisites fail the check rather than silently skipping it.

### Desktop verification checklist

**Evidence for this change:** automated Qt offscreen widget tests and single-screen Xvfb fallback and restart tests. No real desktop session was exercised here. Composited X11, native Wayland, XWayland, and multi-display and mixed-scale setups remain untested on real desktops. Neither offscreen nor bare Xvfb verifies compositor focus, stacking, or translucency.

For a desktop test, record the desktop and compositor/window manager, Qt backend (`xcb` or `wayland`), display layout/scales, and which steps passed:

1. **Composited X11:** Start with the pointer away from the center and an ordinary window underneath. Confirm that the frameless calculator opens centered and above ordinary windows, with a visibly translucent backdrop on the chosen display. Check that the keypad is legible and that clicking inside it performs arithmetic without dismissal.
2. **Dismissal:** Try Escape, the in-app `✕`, and a backdrop click in separate launches. Each should remove both calculator and dimming. Place a harmless clickable control underneath the backdrop and verify that it does not receive the dismissing click.
3. **Multiple displays:** Relaunch with the pointer on each display, including a non-primary one, with mixed scales or offsets if available. Confirm that only the chosen display is dimmed and that the card is centered on it. Note any panel, focus, or window-manager effects.
4. **Fallback and native Wayland:** Test X11 without compositing and a native Wayland launch (`QT_QPA_PLATFORM=wayland ./build/quickcalc`). Expect a compact frameless window, no dimming, and no outside-click dismissal. Check input and both Escape and `✕`. Note Wayland placement and, if configured, verify a compositor rule separately. If testing XWayland, record it separately from native Wayland.
5. **Session:** To avoid changing normal history, launch each time with the same temporary absolute `XDG_STATE_HOME`. Enter `7 + 8.`, dismiss, reopen to `8.`, and finish with `5 =` to get `15.5`. Reopen and confirm the result. Use AC, dismiss, and relaunch to `0`; repeat with Delete after a new calculation. Verify keypad input, Backspace, Ctrl+C, and error recovery as needed.
