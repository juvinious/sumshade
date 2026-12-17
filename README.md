# Sumshade

Sumshade is a compact, dark Qt Widgets calculator for Linux. It shows your calculation as you type and picks up where you left off. Its overlay is inspired by Flameshot, but it does not require or integrate with it.

## Build and launch

You need a C++17 compiler, CMake 3.20+, Make or Ninja, and Qt 6.2+ with Widgets and the platform plugin for your desktop (`xcb` for X11 or `wayland` for native Wayland). On Debian/Ubuntu, start with `qt6-base-dev`; the plugins may be packaged separately as `qt6-qpa-plugins` or `qt6-wayland`.

For the optional dimmed X11 overlay, install `pkg-config` (or `pkgconf`) and XCB development files (`libxcb1-dev` on Debian/Ubuntu) before configuring. Otherwise Sumshade builds without the overlay.

From the source directory, using Make or Ninja:

```sh
cmake -S . -B build -DBUILD_TESTING=OFF
cmake --build build
./build/sumshade
```

To label a versioned build, add `-DSUMSHADE_BUILD_VERSION=vX.Y.Z` to the CMake configure command, using the actual release tag (for example, `-DSUMSHADE_BUILD_VERSION=v1.2.3` shows `Version v1.2.3` in About). With the option unset in a fresh build, About shows `Sumshade` and `Development build`; it does not infer a version from Git or from the CMake project version. To clear a previously cached version, configure with `-DSUMSHADE_BUILD_VERSION=`.

## Controls

| Action | On-screen keypad | Keyboard |
| --- | --- | --- |
| Enter a number | `0`–`9`, `.` | `0`–`9`, `.` |
| Add, subtract, multiply, divide | `+`, `−`, `×`, `÷` | `+`, `-`, `*`, `/` |
| Evaluate | `=` | `=`, Enter/Return, keypad Enter |
| Delete the last entry character | `⌫` | Backspace |
| Reset calculation and saved results | `AC` | `C`, Delete, or hardware Clear |

Enter `2`, `+`, `3` to see `2+3`, then evaluate to get `5`. Calculator keys still work when an on-screen button has focus. Numeric keypad digits and operators work with Num Lock on; a keypad decimal comma counts as `.`. Select the read-only display text and press Ctrl+C to copy it without clearing. If division by zero shows an error, use `AC` or a Clear binding to start over.

**Tray:** Sumshade opens visibly on normal launch. If your desktop tray supports single-click activation, left-click the Sumshade icon to reopen or raise the same calculator. Right-click the icon for **About** (build information and the project link), **Configuration** (a placeholder that changes nothing), **History** (copy a recent result), or **Quit** (exit Sumshade).

**Dismiss:** Press Escape in either mode. With the dimmed X11 overlay, you can also click the backdrop; that click is not passed through. Dismissal hides Sumshade without losing the current calculation when the tray is usable, and exits when no tray is available. The compact fallback (including native Wayland) has no dimming or outside-click dismissal. Neither mode has an in-app close button. See [desktop setup](docs/desktop.md) for tray and compositor limits and custom shortcuts.

## Local session and recent results

Closing is not a reset. Sumshade saves its session after calculator input and restores the display and any unfinished operation on launch. It saves to `$XDG_STATE_HOME/sumshade/session.json` when `XDG_STATE_HOME` is an absolute path, or to `$HOME/.local/state/sumshade/session.json` when it is unset, empty, or relative.

Right-click the tray icon and open **History** to see up to five completed results, newest first. Select a result to copy its exact text to the desktop clipboard without showing or raising the calculator or changing your calculation. Pending expressions and errors are not listed. Sumshade stores up to 32 results locally and restores them on relaunch, but has no full history browser.

`AC` and the Clear bindings reset the display to `0`, cancel pending arithmetic, and empty the saved results. An empty History submenu shows a disabled **No recent results** entry. If state is missing or invalid, Sumshade starts at `0`; if a save fails, changes may not survive relaunch.

## More information

[Testing](docs/testing.md) · [Changelog](CHANGELOG.md) · [Releasing](docs/releasing.md) · [Naming check](docs/naming-check.md)
