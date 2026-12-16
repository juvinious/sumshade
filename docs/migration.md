# Migrate from QuickCalc

Sumshade is the new name for QuickCalc. Build and run [`sumshade`](../README.md#build-and-launch); CMake does not build a `quickcalc` alias. If you reuse a build directory, it may still contain the old binary, so a stale shortcut can launch QuickCalc instead of failing.

## Keep your saved session

Sumshade reads and writes QuickCalc's version-1 session file in place. There is no move, copy, or conversion to perform. With an absolute `XDG_STATE_HOME`, the file is `$XDG_STATE_HOME/quickcalc/session.json`. If the variable is unset, empty, or relative, the file is `~/.local/state/quickcalc/session.json`.

Keep the same state directory when switching executables. Avoid running both binaries against the same file at once. Changing desktop shortcuts or window rules does not change where Sumshade [saves and restores its session](../README.md#local-session-and-recent-results).

## Update shortcuts, launchers, and window rules

Update any [custom keyboard shortcut](desktop.md#launch-from-a-desktop-shortcut) to point to the new binary. If you made a `.desktop` launcher, update `Exec=` and set `Name=Sumshade`. The project does not install or update your launcher. If your desktop groups windows by desktop-file ID, use `sumshade.desktop` and update any pins to the old `quickcalc.desktop` ID. If you use `StartupWMClass=`, change `quickcalc` to `sumshade`.

Update custom rules that match the old identifiers. These are the defaults without desktop or Qt overrides, verified with Qt 6.10.2:

| Match | QuickCalc | Sumshade |
| --- | --- | --- |
| Window title (X11, XWayland, and native Wayland) | `QuickCalc` | `Sumshade` |
| Native Wayland `xdg-shell` app ID (Qt desktop file name, without `.desktop`) | `quickcalc` | `sumshade` |
| X11 / XWayland `WM_CLASS` (instance, class) | `"quickcalc", "quickcalc"` | `"sumshade", "sumshade"` |
| X11 / XWayland `_GTK_APPLICATION_ID` and `_KDE_NET_WM_DESKTOP_FILE` | `quickcalc` | `sumshade` |

Use the match fields your compositor or window manager supports. A rule that matches the executable name or path also needs the new name or path.
