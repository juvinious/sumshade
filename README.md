# Sumshade

Sumshade is a compact, dark Qt Widgets calculator for Linux. Enter a full arithmetic expression, evaluate it when you're ready, and copy recent results or equations from the tray. Its overlay is inspired by Flameshot, but it does not require or integrate with it.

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
| Reset the current calculation (optionally clear saved history) | `AC` | `C`, Delete, or hardware Clear |

Type `5+5+20*30` (use `×` on the on-screen keypad). The full expression stays in the display without calculating intermediate results. Press `=` or any of the Enter keys above to get `610`. Multiplication and division take precedence over addition and subtraction; operators of equal precedence are evaluated from left to right.

When an expression is wider than the display, it scrolls horizontally to keep new input visible. No earlier text is lost: select the full read-only display with Ctrl+A and press Ctrl+C to copy it as entered. Calculator keys still work when an on-screen button has focus. Numeric keypad digits and operators work with Num Lock on; a keypad decimal comma counts as `.`. If division by zero shows an error, use `AC`, `C`, Delete, or hardware Clear to start over.

**Tray:** Sumshade opens visibly on normal launch. If your desktop tray supports single-click activation, left-click the Sumshade icon to reopen or raise the same calculator. Right-click the icon for **About** (build information and the project link), **Configuration** (choose whether a reset also clears saved history), **History** (copy a recent result or equation), or **Quit** (exit Sumshade).

**Dismiss:** Press Escape in either mode. With the dimmed X11 overlay, you can also click the backdrop; that click is not passed through. Dismissal hides Sumshade without losing the current calculation when the tray is usable, and exits when no tray is available. The compact fallback (including native Wayland) has no dimming or outside-click dismissal. Neither mode has an in-app close button. See [desktop setup](docs/desktop.md) for tray and compositor limits and custom shortcuts.

## Local session and recent history

Closing is not a reset. Sumshade saves the pending expression and completed expression/result pairs locally and restores them on launch. The session file is `$XDG_STATE_HOME/sumshade/session.json` when `XDG_STATE_HOME` is an absolute path, or `$HOME/.local/state/sumshade/session.json` when it is unset, empty, or relative.

Right-click the tray icon and open **History** to see up to five completed calculations, newest first. Longer expressions show their first ten characters and an ellipsis next to the result:

- **Left-click** a row to copy the exact result text.
- **Right-click** a row to copy the full equation as `expression = result`, even when the preview is shortened.
- Older result-only entries saved by previous versions copy just their result with either button.

Neither copy mode opens or raises the calculator or changes your current input. Pending expressions and failed calculations are not listed. Sumshade keeps up to 32 completed entries locally but has no full history browser.

`AC`, Delete, `C`, and hardware Clear all reset the display to `0` and cancel the current calculation, including any displayed result or error. By default, completed calculations remain in **History** even after a restart. To erase them with a reset, right-click the tray icon, open **Configuration**, and check **Also clear saved history with AC / Delete**. The checkbox is off by default, including for existing sessions without a saved choice. Changes take effect right away and are remembered across launches. Toggling the checkbox does not itself erase history; when it is on, the next reset clears History immediately and the erased entries do not return on relaunch. Uncheck it to keep history on future resets.

Backspace and the on-screen `⌫` only delete the last entry character. Neither erases saved history, even when the checkbox is on. An empty History submenu shows a disabled **No recent results** entry. If state is missing or invalid, Sumshade starts at `0`; if a save fails, changes may not survive relaunch.

## More information

[Testing](docs/testing.md) · [Changelog](CHANGELOG.md) · [Releasing](docs/releasing.md) · [Naming check](docs/naming-check.md)

The opt-in `./scripts/check-tray-local.sh` builds and tests the production executable with an isolated X11 tray, session, and clipboard. In addition to the [X11 tray prerequisites](docs/testing.md#opt-in-real-x11-tray-check), it reads menu labels via a private accessibility bus and needs `dbus-daemon`, `dbus-send`, the AT-SPI registry, and Python with PyGObject and the AT-SPI typelib (`dbus`, `at-spi2-core`, `python3-gi`, and `gir1.2-atspi-2.0` on Debian/Ubuntu).
