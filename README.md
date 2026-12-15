# QuickCalc

A compact, dark Qt Widgets calculator for Linux, inspired by Flameshot's utility-window style. It does not require or integrate with Flameshot. No expression parser, history, or global hotkey is included.

## Build and launch

You need a C++17 compiler, CMake 3.20 or later, a build tool (such as Make or Ninja), and Qt 6.2 or later with the Widgets development module. Install the Qt platform plugin for your desktop (`xcb` for X11 or `wayland` for native Wayland); package names vary by distribution. On Debian/Ubuntu, the development package is `qt6-base-dev`; the platform plugins may be packaged separately (`qt6-qpa-plugins` and `qt6-wayland`, depending on the release).

From the source directory, using a single-config generator such as Make or Ninja:

```sh
cmake -S . -B build -DBUILD_TESTING=OFF
cmake --build build
./build/quickcalc
```

To open QuickCalc with a desktop shortcut, create a **custom keyboard shortcut** in your desktop settings. Use the absolute path to the executable, for example `/home/you/src/quickcalc/build/quickcalc` (quote the path if it contains spaces), and choose an unused key combination. QuickCalc does not register a system-wide shortcut itself.

## Controls

| Action | Button | Keyboard |
| --- | --- | --- |
| Enter a number | `0`–`9`, `.` | `0`–`9`, `.` |
| Add, subtract, multiply, divide | `+`, `−`, `×`, `÷` | `+`, `-`, `*`, `/` |
| Evaluate | `=` | `=`, Enter/Return, keypad Enter |
| Clear | `AC` | `C` or Delete (also a hardware Clear key if present) |
| Delete the last entry character | `⌫` | Backspace |
| Dismiss the window | Window close control | Escape |

Numeric keypad digits and operators work with Num Lock on; a keypad decimal comma is treated as `.`. The calculator keys work even when a keypad button has focus. You can select the read-only display text and copy it with Ctrl+C; that shortcut does not clear the calculation. If division by zero shows an error, use **AC** or a Clear binding to start over.

## Startup placement

- **X11 (`xcb`):** QuickCalc requests a centered position on the screen containing the pointer at launch, using that screen's available geometry (which can include panel space if Qt cannot obtain the work area, particularly on multi-monitor X11). If Qt cannot identify the screen under the pointer, it uses the primary screen. Window manager policy can override the request, and decorations or mixed scaling may affect the apparent center. QuickCalc does not reposition the window after it opens.
- **Native Wayland:** QuickCalc does not request an absolute position. The compositor decides where the window opens. If your desktop supports window rules, you can optionally match QuickCalc (title `QuickCalc`, app ID `quickcalc`) and set its initial placement there. For example, in KDE Plasma's Window Rules, use window detection and choose a centered initial placement if available. Other compositors may have different options or none. Running under XWayland also does not guarantee that a placement request will be honored.

## Verification

The noninteractive check script uses a fresh out-of-source build, builds the production executable, and runs the exact CTest entries `core.calculator` and `gui.calculator_window`. It needs Bash, the build tools above, Qt Test, and Qt's `offscreen` plugin; neither a running desktop nor Qt Test is needed for the production-only build above.

```sh
./scripts/check.sh
```

Add `--x11` to run those same checks and then launch the **built `quickcalc` executable** under `xcb` on a private 1024×768 Xvfb server, with no window manager. The smoke test checks mapped window geometry against the available screen, clicks the keypad, sends keyboard input, checks the displayed result and division-by-zero recovery, and verifies that Escape exits. This mode requires `Xvfb`, `xvfb-run`, `xauth`, `xdotool`, `xclip`, `timeout`, and Qt's `xcb` plugin; it fails if prerequisites are missing rather than silently skipping.

```sh
./scripts/check.sh --x11
```

Offscreen tests do not check placement, and Xvfb only checks a permissive single-screen X11 setup. The following are manual checks for the actual desktop, not results claimed by either script:

1. Run `./build/quickcalc` (and try your desktop shortcut if configured). Check that the small dark window shows `0` and all keypad labels are legible at your normal display scale.
2. Click `7 + 8 =` and confirm `15`. Click `AC`, then type `7.5 * 2` and press Enter to confirm `15`. Try the numeric keypad and its Enter key if available.
3. With a button focused, press `C`, type `8.5`, and press Backspace twice; the display should go from `8.5` to `8.` to `8`. Press Delete and confirm `0`.
4. Enter `9 / 0` and press Enter; confirm a readable error. Clear it and calculate `6 / 2` to confirm `3`. Click a button and press Escape; the window should close.
5. On real X11, start with the pointer away from the screen center. Confirm the first window is approximately centered in that screen's usable area if your window manager honors application placement. If you have multiple displays, close the app and repeat with the pointer on each display, including a non-primary display. Note any panel, decoration, scaling, or window manager effects.
6. On native Wayland, confirm input and dismissal; expect compositor-controlled placement. If you've configured a window rule, relaunch to check the rule separately.
