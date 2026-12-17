# Previous desktop test results

These records are from local fixture runs, not from GitHub-hosted jobs or physical desktops. See the [nested desktop procedures](testing.md#opt-in-nested-desktop-checks), the [XEmbed tray procedure](testing.md#opt-in-real-x11-tray-check), or the [physical desktop checklist](testing.md#physical-desktop-checklist) for coverage still to verify on real hardware.

## Results on Sumshade

On Ubuntu 26.04.1 with Qt 6.10.2, `./scripts/check.sh --x11` exited 0 (core, storage, offscreen GUI, bare-Xvfb smoke, and legacy session restart). `./scripts/check-desktop-local.sh` exited 0: all four of these child commands ran against production-only `sumshade` binaries, with no skipped modes.

| Exact child argv | Exit | Coverage |
| --- | --- | --- |
| `["./scripts/check.sh", "--desktop-x11"]` | 0 | XFWM/Xephyr at 1×, two side-by-side monitors: X11 identity, overlay geometry, dimming and stacking, no close control, live input and restart, Escape, and backdrop dismissal without click-through. |
| `["./scripts/check.sh", "--desktop-wayland"]` | 0 | Native Weston at 1×: `sumshade` app ID and `Sumshade` title, compact fallback without dimming or a close control, input, Escape, and no outside-click dismissal. Placement was left to Weston. |
| `["./scripts/check.sh", "--desktop-xwayland"]` | 0 | Weston/XWayland at 1×: X11 identity, centered alpha overlay without a close control, dimming, input, Escape, and backdrop dismissal. XWayland stacking against ordinary windows was not verified. |
| `["./scripts/check.sh", "--no-pkg-config"]` | 0 | XFWM/Xephyr at 1×: no compiled XCB overlay, X11 identity, centered frameless fallback without a close control, no dimming or outside-click dismissal, input, and Escape. |

## Tray verification

- **Offscreen regressions (`0c086cb`, `qt-tray-lifecycle`):** `./scripts/check.sh --x11` passed, including the offscreen tray cases and separate no-tray Xvfb tests. The tray cases simulated host availability and activation, checked the About text and intercepted the repository URL on click. A separate `-DSUMSHADE_BUILD_VERSION=v2.3.4` build passed all three CTest suites, including the versioned About text. CTest did not drive a real tray host or launch a browser.
- **Nested XFCE StatusNotifier (`0c086cb`, `qt-tray-lifecycle`):** A production build ran with an XFCE 4.20.7 StatusNotifier tray in private Xvfb/XFWM sessions, not on a physical desktop. X input on the panel icon reopened one calculator in both compact and composited modes, keeping `7+` and letting it evaluate to `15`. The compact run exercised Escape and single-click raise while visible; the composited run exercised backdrop dismissal. The worker also reported right-click access to About, Configuration, and Quit, an unchanged session checksum after Configuration, and a clean Quit while the calculator was hidden. This was a separate host check, not an XEmbed run or evidence of browser navigation.
- **Private Xvfb/stalonetray XEmbed baseline (`14ec44d`, `tray-host-verification-and-docs`):** With Ubuntu's `stalonetray` package `0.8.3-1build1`, `./scripts/check-tray.sh` built the pre-tray production binary, the host claimed the tray selection, and the calculator opened visibly. The command then exited 1 because no visible XEmbed icon docked. This is a baseline failure before tray implementation, not a combined production pass; no tray-click or menu interaction was reached in that run. See the [XEmbed test procedure and limits](testing.md#opt-in-real-x11-tray-check).
- **Private Xvfb/stalonetray XEmbed pass (`6eb1dc66524e85f7978a18051719b8b2b1549cca`, `checks-15`):** `./scripts/check-tray-local.sh` exited 0. The launcher extracted Ubuntu's `stalonetray` package `0.8.3-1build1` into the checkout without installing it. This real XEmbed host claimed the tray selection on isolated Xvfb. The production `sumshade` executable (`BUILD_TESTING=OFF`) opened one visible compact calculator and docked a visible icon.
  - X11 left-click input on the icon raised the existing calculator above an overlapping window. Escape hid it without exiting; another left click reopened one calculator in the same process, preserving `7+8.` and letting it continue to `7+8.5` and evaluate to `15.5`.
  - Right-click opened the tray menu. About and Configuration each opened a dialog that could be dismissed. Configuration left the displayed result and the private configuration and state directories unchanged. After Escape hid the calculator again, choosing Quit from the tray exited the process cleanly and the icon was no longer visible.
  - This fixture did not check the About build text or activate its repository URL. There was no window manager or compositor, so it did not check tray-backed backdrop dismissal or desktop focus policy.

These runs do not verify external browser navigation, behavior on physical desktops, native Wayland or XWayland tray hosts, other tray hosts, or tray-host loss and recovery. See the [manual checklist](testing.md#physical-desktop-checklist).

## Historical QuickCalc desktop results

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

## Scratch cleanup follow-up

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
