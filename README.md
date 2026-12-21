# Sumshade

Sumshade is a compact, dark Qt Widgets calculator for Linux. Enter a full arithmetic expression, evaluate it when you're ready, and copy recent results or equations from the tray. Its overlay is inspired by Flameshot, but it does not require or integrate with it.

## Install the prebuilt Linux release

Releases include `sumshade-vX.Y.Z-linux-x86_64.tar.gz`, a prebuilt executable with a per-user installer, and its `.sha256` digest. The supported target is **Ubuntu 24.04 LTS on x86-64**, using the system Qt 6 (6.4). Other distributions and releases are not supported; build from source there.

Install the runtime packages once. This is the only step that needs administrator rights, and it needs no compiler or development packages:

```sh
sudo apt install libqt6widgets6t64 libqt6network6t64 qt6-qpa-plugins libxcb1
```

`qt6-qpa-plugins` provides the X11 (`xcb`) platform plugin, which Wayland desktops use through XWayland. For native Wayland, also install `qt6-wayland` (optional).

Then, as your regular user (never with `sudo`), in the download directory:

```sh
sha256sum --check sumshade-vX.Y.Z-linux-x86_64.tar.gz.sha256
tar -xzf sumshade-vX.Y.Z-linux-x86_64.tar.gz
cd sumshade-vX.Y.Z-linux-x86_64
./install.sh
```

The archive's single top-level directory contains `bin/sumshade`, `share/applications/sumshade.desktop`, `install.sh`, `uninstall.sh`, `INSTALL.txt`, and `SHA256SUMS`. `install.sh` checks `SHA256SUMS` and installs only:

- `~/.local/bin/sumshade`
- `$XDG_DATA_HOME/applications/sumshade.desktop`, an app-menu entry that runs that full path (`~/.local/share/...` when `XDG_DATA_HOME` is unset, empty, or relative)
- `$XDG_DATA_HOME/sumshade-installer/` with a manifest and a copy of the uninstaller

Afterward, start Sumshade from the app menu or run `~/.local/bin/sumshade` from any directory; neither the extracted archive nor a source checkout is needed. Running `./install.sh` again, or the `install.sh` from a newer archive, reinstalls or upgrades. It refuses to overwrite files it did not install, and changes nothing in that case. Quit Sumshade from the tray before upgrading.

To uninstall, run the installed uninstaller (or `./uninstall.sh` from the archive) with the same `HOME` and `XDG_DATA_HOME` as for the install:

```sh
~/.local/share/sumshade-installer/uninstall.sh          # default data directory
"$XDG_DATA_HOME/sumshade-installer/uninstall.sh"         # if you installed with an absolute XDG_DATA_HOME
```

It removes only installer-owned files that are unchanged since installation, and refuses (removing nothing) if `XDG_DATA_HOME` differs from the install. It does not stop a running Sumshade. Your saved session and history in `$XDG_STATE_HOME/sumshade` (default `~/.local/state/sumshade`) are kept through reinstall and uninstall.

To open Sumshade with a key, bind the full path (for example `/home/you/.local/bin/sumshade`) as a custom shortcut in your desktop or window-manager settings. Sumshade does not register global shortcuts. Pressing the shortcut again shows and raises the running calculator instead of starting a second one, but the compositor decides about keyboard focus. See [desktop setup](docs/desktop.md#launch-from-a-keyboard-shortcut) for X11 and Wayland examples, how the running instance is found, and what happens when it does not answer.

To build the archive yourself and verify it without a tag, use `./scripts/package-linux.sh --version v0.0.0 --build --output-dir DIR`, then `./scripts/check-install.sh --archive PATH` and `./scripts/check-installed-desktop.sh --archive PATH`. `v0.0.0` is a test version. See [Linux archive checks](docs/testing.md#linux-archive-checks) for prerequisites, the separate desktop test tools, and a clean Ubuntu 24.04 reproduction with Docker.

## Build and launch

You need a C++17 compiler, CMake 3.20+, Make or Ninja, and Qt 6.2+ with Widgets and the platform plugin for your desktop (`xcb` for X11 or `wayland` for native Wayland). On Debian/Ubuntu, start with `qt6-base-dev`; the plugins may be packaged separately as `qt6-qpa-plugins` or `qt6-wayland`.

For the optional dimmed X11 overlay, install `pkg-config` (or `pkgconf`) and XCB development files (`libxcb1-dev` on Debian/Ubuntu) before configuring. Otherwise Sumshade builds without the overlay.

Building from source is for development and for systems other than the prebuilt target. From the source directory, using Make or Ninja:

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

**Tray:** Sumshade opens visibly on normal launch. Launching it again in the same session shows or raises the existing calculator instead of starting another. If your desktop tray supports single-click activation, left-click the Sumshade icon to reopen or raise the same calculator. Right-click the icon for **About** (build information and the project link), **Configuration** (choose whether a reset also clears saved history), **History** (copy a recent result or equation), or **Quit** (exit Sumshade).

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
