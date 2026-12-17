# Desktop setup and limits

## Launch from a desktop shortcut

Sumshade does not register a global hotkey or provide a `.desktop` file. To launch it from a shortcut, create a custom keyboard shortcut in your desktop settings that runs the absolute path to `build/sumshade`. Quote the path if it contains spaces.

If you create a desktop launcher, name the file `sumshade.desktop`, set `Name=Sumshade`, and point `Exec=` at the absolute path to the executable. If you use `StartupWMClass=` for X11 window grouping, set it to `sumshade`.

## Match Sumshade in window rules

Use the fields your compositor or window manager supports. These are the default identifiers without desktop or Qt overrides (verified with Qt 6.10.2):

| Match | Value |
| --- | --- |
| Window title (X11, XWayland, and native Wayland) | `Sumshade` |
| Native Wayland `xdg-shell` app ID | `sumshade` |
| X11 or XWayland `WM_CLASS` (instance, class) | `"sumshade", "sumshade"` |
| X11 or XWayland `_GTK_APPLICATION_ID` and `_KDE_NET_WM_DESKTOP_FILE` | `sumshade` |

For rules that match an executable, use `sumshade` or its absolute path, as required by the rule.

## System tray

Normal launch always shows the calculator. If the desktop provides a usable system tray, Escape (or a backdrop click in the X11 overlay) hides the calculator without ending the process. A single left click on the icon reopens or raises the same calculator on hosts that deliver that activation. Right-click for **About**, **Configuration**, **History**, and **Quit**. About shows `Sumshade` and `Development build` unless a [release tag was supplied at build time](../README.md#build-and-launch), and links to [the Sumshade GitHub repository](https://github.com/juvinious/sumshade). Quit ends the process whether the calculator is visible or hidden. If there is no usable tray, dismissal exits as before.

In **Configuration**, **Also clear saved history with AC / Delete** is off by default. `AC`, Delete, `C`, and hardware Clear always reset the calculation; when the option is on, they also empty **History** immediately and across restarts. The setting takes effect without restarting and is remembered locally. Checking or unchecking it does not erase history by itself. Backspace and the on-screen `⌫` only delete an entry character and never erase saved history.

The tray is separate from the window's presentation mode. Whether there is a visible icon, how it opens its context menu, and whether a single click activates it depend on the host and its Qt integration. Some desktops have no notification area by default or keep icons in an overflow area. On native Wayland, a desktop needs compatible tray integration (such as a StatusNotifierItem host); an X11-only tray is not a substitute. Even when the host provides activation, the compositor/window manager has the final say on focus and stacking. See [tray verification results](desktop-test-results.md#tray-verification) for the differences between offscreen coverage, the nested XFCE StatusNotifier host, and the isolated X11 XEmbed check.

## Overlay and fallback

- **Composited X11 (`xcb`):** Sumshade requests one frameless, above-normal window over the display containing the pointer at launch (the primary display if none is detected). The calculator is centered and the translucent backdrop dims only that display. A backdrop click dismisses the overlay without clicking the window underneath. The window manager controls focus, stacking, and placement; Sumshade does not override system windows or reposition itself as the pointer moves.
- **X11 fallback:** Without a compositor, a suitable alpha visual, or compiled-in XCB support, Sumshade requests a compact frameless window centered in the chosen screen's available area. Panel space can be included if Qt cannot obtain the work area, especially with multiple monitors.
- **Native Wayland:** Sumshade uses the compact frameless fallback. The compositor controls placement and stacking. Running via XWayland does not guarantee the X11 overlay or its placement.

Use Escape in either mode; hiding or exiting follows the tray availability rule above. There is no in-app close button, and the compact fallback has no dimming or outside-click dismissal.

For compositor-specific fixtures and a manual test plan, see [desktop testing](testing.md#opt-in-nested-desktop-checks) and the [physical desktop checklist](testing.md#physical-desktop-checklist).
