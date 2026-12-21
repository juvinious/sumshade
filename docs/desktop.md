# Desktop setup and limits

## Launch from a keyboard shortcut

Sumshade does not register a global hotkey, change window-manager settings, or set up autostart. Instead, create a custom shortcut in your desktop or window-manager settings that runs the **full path** of the executable:

- Installed from the [prebuilt release](../README.md#install-the-prebuilt-linux-release): `/home/you/.local/bin/sumshade`. Use your real home directory; shortcut daemons may not expand `~` or include `~/.local/bin` in `PATH`.
- Built from source: the absolute path to `build/sumshade`, quoted if it contains spaces.

Examples (menu names vary by version):

| Desktop or window manager | Where to add the command |
| --- | --- |
| GNOME on X11 or Wayland | Settings → Keyboard → View and Customize Shortcuts → Custom Shortcuts; Command `/home/you/.local/bin/sumshade` |
| KDE Plasma on X11 or Wayland | System Settings → Shortcuts → Add New → Command or Script |
| Xfce (X11) | Settings → Keyboard → Application Shortcuts |
| i3 (X11) or Sway (Wayland) | `bindsym $mod+c exec /home/you/.local/bin/sumshade` in the config file |
| Hyprland (Wayland) | `bind = SUPER, C, exec, /home/you/.local/bin/sumshade` |

On Wayland, applications cannot grab global keys; only the compositor can bind them, as shown above. The installer's app-menu entry (`sumshade.desktop`) runs the same full path. If you write your own launcher for a source build instead, name it `sumshade.desktop`, set `Name=Sumshade`, point `Exec=` at the absolute path, and set `StartupWMClass=sumshade`.

### Pressing the shortcut again

Each launch first looks for a running Sumshade. If one answers, the new process asks it to show its calculator (if it is hidden in the tray) and raise it, then exits with status 0. No second calculator process or tray icon is created, and the current calculation is unchanged.

**Show and raise are not focus.** Sumshade maps the window and requests raise and activation. The window manager or compositor decides whether the calculator comes to the front and gets keyboard focus. Focus-stealing prevention on X11, and activation rules on Wayland compositors such as GNOME and KDE Plasma, may leave it unfocused, show an "is ready" notification, or highlight it in the task list. In that case, click the calculator or switch to it with the desktop's own window switching. Sumshade does not try to bypass these policies.

**Scope.** Only launches for the same user, with the same `XDG_RUNTIME_DIR` and the same display, find each other. The display is `WAYLAND_DISPLAY` when set, otherwise `DISPLAY` without its screen number (`:0` and `:0.0` match). Another user, a different runtime directory (for example, a shell that has no `XDG_RUNTIME_DIR`), or another display (a nested or test X server) gets its own instance. The private endpoint is a user-only socket in `XDG_RUNTIME_DIR`, or in a per-user `sumshade-UID` directory under the temporary directory when the runtime path is unusable or too long. If no private directory works, Sumshade prints a warning and starts without the duplicate check.

**Unresponsive instance.** If a Sumshade process for the same scope is alive but does not answer (for example, stopped or hung), a new launch waits about 5 seconds and then prints `sumshade: a running Sumshade did not answer at PATH`. It exits with status 1 without opening a second calculator. End the stuck process (for example, `pkill -x sumshade`), then launch again. A crashed instance does not block launches; its stale lock is taken over.

Hiding into the tray needs a usable system tray (see below). Without one, Escape exits, and the next launch starts a new calculator with the saved session restored.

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
