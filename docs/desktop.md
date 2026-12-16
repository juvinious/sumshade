# Desktop setup and limits

## Launch from a desktop shortcut

Sumshade does not register a global hotkey or provide a `.desktop` file. To launch it from a shortcut, create a custom keyboard shortcut in your desktop settings that runs the absolute path to `build/sumshade`. Quote the path if it contains spaces. If you already have a QuickCalc shortcut, launcher, or window rule, see [what to update](migration.md#update-shortcuts-launchers-and-window-rules).

## Overlay and fallback

- **Composited X11 (`xcb`):** Sumshade requests one frameless, above-normal window over the display containing the pointer at launch (the primary display if none is detected). The calculator is centered and the translucent backdrop dims only that display. A backdrop click dismisses the overlay without clicking the window underneath. The window manager controls focus, stacking, and placement; Sumshade does not override system windows or reposition itself as the pointer moves.
- **X11 fallback:** Without a compositor, a suitable alpha visual, or compiled-in XCB support, Sumshade requests a compact frameless window centered in the chosen screen's available area. Panel space can be included if Qt cannot obtain the work area, especially with multiple monitors.
- **Native Wayland:** Sumshade uses the compact frameless fallback. The compositor controls placement and stacking. Running via XWayland does not guarantee the X11 overlay or its placement.

Use Escape in either mode. There is no in-app close button, and the compact fallback has no dimming or outside-click dismissal.

For compositor-specific fixtures and a manual test plan, see [desktop testing](testing.md#opt-in-nested-desktop-checks) and the [physical desktop checklist](testing.md#physical-desktop-checklist).
