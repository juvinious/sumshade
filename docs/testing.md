# Testing Sumshade

## Standard checks

From the source directory:

```sh
./scripts/check.sh
```

This creates a fresh out-of-source build and runs `core.calculator`, `session.storage`, and `gui.calculator_window`. It needs Bash, the [build prerequisites](../README.md#build-and-launch), Qt Test, and Qt's `offscreen` plugin. Neither Qt Test nor `offscreen` is needed for a production-only build.

The offscreen GUI tests simulate tray availability and activation. They exercise Escape and a simulated backdrop click with and without a tray, reopening the same calculator with its pending expression intact, and Quit while hidden. They trigger the menu actions directly and check the About build text and link. Focused offscreen GUI tests exercise the reset bindings, including a simulated `Qt::Key_Clear` event; storage tests cover session compatibility. Neither requires a real tray. A test-only URL handler captures the link destination when clicked; this does not launch a browser. These tests do not verify icon registration, desktop click delivery, or desktop focus and stacking.

## X11 smoke and session restart

```sh
./scripts/check.sh --x11
```

This adds a separate **production-only** `sumshade` build and drives it on private Xvfb servers with no window manager. It is the suite configured for GitHub Actions on pull requests and pushes to `main`; hosted Xvfb coverage does not include compositor behavior or physical desktops.

- The smoke test checks centered fallback geometry, mouse and keyboard arithmetic, Backspace and on-screen `⌫`, the `C` and Clear reset bindings, error recovery, and Escape. It sends the `Clear` X11 keysym with `xdotool`; this does not test a physical Clear key.
- The restart test uses isolated configuration and state. It checks that unfinished arithmetic can be resumed and evaluated after launch and that AC and Delete reset the calculation to `0` even after restarting. It checks loading a legacy pending expression, recovery from missing, malformed, or unwritable sessions, and that a session file under the former application name is neither loaded nor changed. Without a tray host, this check cannot observe **History** or **Configuration**; the real tray check verifies those behaviors through the UI rather than by parsing saved state.

This mode also requires `Xvfb`, `xvfb-run`, `xauth`, `xdotool`, `xclip`, `timeout`, `python3`, and Qt's `xcb` plugin. Missing prerequisites fail the check rather than silently skipping it.

## Linux archive checks

These checks exercise the prebuilt release archive without a tag, a release, or changes to your own home directory. Use a **test version** such as `v0.0.0` in place of a real tag; it only sets the archive name and the About text.

```sh
./scripts/package-linux.sh --version v0.0.0 --build --output-dir DIR   # build the archive and .sha256
(cd DIR && sha256sum --check --strict sumshade-v0.0.0-linux-x86_64.tar.gz.sha256)
./scripts/check-install.sh --archive DIR/sumshade-v0.0.0-linux-x86_64.tar.gz
./scripts/check-installed-desktop.sh --archive DIR/sumshade-v0.0.0-linux-x86_64.tar.gz --require-wm
```

`./scripts/check-linux-archive.sh --build v0.0.0 [--require-wm]` runs those four steps on one freshly built file in a scratch directory and removes it afterward. Between the digest and install steps it also runs the [redacted privacy scan](#privacy-regression-check) on the archive, with the checkout and scratch paths as forbidden values; it therefore needs Python 3. `./scripts/check-install.sh --build v0.0.0` builds and runs only the lifecycle check.

- **Building** with `package-linux.sh --build` needs the [build prerequisites](../README.md#build-and-launch), including `pkg-config` and XCB development files so the archive matches a release build.
- **`check-install.sh --archive`** extracts the archive into a temporary directory and tests its layout and `SHA256SUMS`. It runs install, reinstall, upgrade, refusal, and uninstall cases in temporary homes, including preservation of unrelated files, session, and history. It then starts the installed executable and the desktop entry's `Exec` from `/` on Qt's `offscreen` plugin. It needs Bash, `tar`, `gzip`, `sha256sum`, GNU `timeout`, `find`, `sort`, `cmp`, and Python 3, plus the archive's runtime packages (`qt6-qpa-plugins` provides `offscreen`). `desktop-file-validate` is used when present.
- **`check-installed-desktop.sh --archive`** installs the same archive into a scratch home, then uses a private, cookie-authenticated Xvfb display with the `stalonetray` XEmbed tray host. It launches the desktop entry with `gtk-launch`, hides the calculator, and runs the absolute installed path as a shortcut would. It checks that the same process reappears with one window, one tray icon, and its pending input. It also runs the installed executable directly. **Phase 1** runs with no window manager. **Phase 2** repeats the cycle under XFWM 4, recording focus without asserting it. Without XFWM it is reported as a limitation, unless `--require-wm` is given, in which case it fails. Native Wayland is not exercised. See [`tests/install/desktop-check-results.md`](../tests/install/desktop-check-results.md) for the script's own notes.
- **`check-install.sh --fixture`** packages a stand-in script and proves installer behavior only. It is not evidence for the real archive or application.

### Desktop test tools

The tools below are needed only for testing and are **not** runtime requirements. Keep them separate from the runtime packages. On Ubuntu 24.04, install them with `--no-install-recommends`:

| Package | Used for |
| --- | --- |
| `python3` | both checks |
| `xvfb`, `xauth`, `util-linux` (`mcookie`) | private, cookie-authenticated display |
| `xdotool`, `x11-utils` (`xwininfo`, `xprop`), `xclip`, `libx11-6` (`libX11.so.6`) | input and observation |
| `libgtk-3-bin` (`gtk-launch`) | launching the installed desktop entry |
| `stalonetray` (`universe`) | XEmbed tray host; alternatively, `--fetch-tray-host` fetches it with `apt-get download` |
| `xfwm4`, `xfconf` (`xfconfd`), `dbus-daemon` | the window-manager phase, which `--require-wm` makes mandatory |

`DESKTOP_TEST_TOOLS` in both workflows is exactly this list.

### Archive checks in GitHub Actions

GitHub Actions runs the real-archive checks without a tag. In **Linux CI** (pull requests and pushes to `main`), `linux-archive` builds `sumshade-v0.0.0-linux-x86_64.tar.gz` on Ubuntu 24.04 with `package-linux.sh`, verifies that the output directory holds only the tarball and its `.sha256`, and checks the digest. It then runs `check-privacy.sh --archive` (scanner self-tests, tracked tree, and the archive with the workspace path forbidden), `check-install.sh --archive`, and keeps the archive as a short-lived workflow artifact.

`linux-archive-runtime` downloads that artifact into a clean `ubuntu:24.04` container, then:

1. Verifies the digest.
2. Installs only the documented runtime packages (`libqt6widgets6t64 libqt6network6t64 qt6-qpa-plugins libxcb1`).
3. Fails if a development package is present, or if `ldd` reports a missing library for `sumshade` or for the `xcb` and `offscreen` plugins.
4. In a separate step, installs the desktop test tools.
5. As an unprivileged user, runs `check-install.sh --archive` and `check-installed-desktop.sh --archive --require-wm`.

**Both desktop phases are mandatory in CI** (bare X11 and XFWM 4). The draft-release workflow repeats the same jobs, with identical runtime steps, for the tagged version before attaching anything (see [releasing](releasing.md)). Keep the runtime list identical in `packaging/INSTALL.txt`, the README, and both workflows.

### Reproduce the clean runtime check with Docker

On an x86-64 Linux host with Docker, run the two-container Ubuntu 24.04 check from the checkout:

```sh
bash ./scripts/check-linux-noble.sh
```

It checks the **committed** snapshot of `HEAD` (`git archive HEAD`); uncommitted edits and earlier build outputs are ignored. It prints the source commit, each container's OS and architecture, the image ID, and the tarball's SHA-256 digest, then:

1. In a disposable `ubuntu:24.04` build container, installs the build packages from the `linux-archive` job, runs `scripts/package-linux.sh --version v0.0.0 --build`, requires exactly the tarball and its `.sha256`, verifies the digest, and runs `check-install.sh --archive`.
2. In a separate fresh `ubuntu:24.04` container, verifies the same tarball, sidecar, and digest, and installs only the runtime packages from `packaging/INSTALL.txt`. The script fails if that list differs from `RUNTIME_PACKAGES` in either workflow.
3. Fails if a development package is present, or if `ldd` fails or reports a missing library for `sumshade` or for the `xcb` and `offscreen` plugins.
4. Separately installs the desktop test tools (`DESKTOP_TEST_TOOLS` from the workflows).
5. As an unprivileged user, working outside the extracted source tree, runs `check-install.sh --archive` and `check-installed-desktop.sh --archive --require-wm`. Both the bare X11 and the XFWM 4 phases must pass.

Prerequisites: Bash, Git, `sha256sum`, a Docker daemon your user can reach, and network access from the containers to the Ubuntu archive for `apt-get`. The image `ubuntu:24.04@sha256:541f4bc68ba6724c7bbf055e3f8e9fd1be134f690a5521a22e7904249ed82f09` (the workflow's pinned image) must already be present; the script does not pull it. To provide it, run `docker pull` with that reference, or set `SUMSHADE_NOBLE_IMAGE` to another local Ubuntu 24.04 amd64 image. A missing prerequisite or any failed step exits nonzero with the reason. The script uses a scratch directory under `${TMPDIR:-/tmp}`, never your home directory or the repository, and removes that directory and both containers on exit. It does not tag, push, or publish anything. Passing locally does not prove that GitHub Actions ran.

## Privacy regression check

```sh
./scripts/check-privacy.sh                               # self-tests + tracked tree
./scripts/check-privacy.sh --archive DIR/sumshade-v0.0.0-linux-x86_64.tar.gz
./scripts/check-privacy.sh --history HEAD                # everything reachable from HEAD
python3 scripts/privacy_scan.py --tracked .              # scanner alone, one mode per run:
python3 scripts/privacy_scan.py --history HEAD --repo .
python3 scripts/privacy_scan.py --archive DIR/sumshade-v0.0.0-linux-x86_64.tar.gz
python3 scripts/privacy_scan.py --path FILE_OR_DIR...
python3 -B -m unittest discover -s tests/privacy        # self-tests alone
bash ./scripts/check-portable-archive.sh [--fetch-tray-host] [--require-wm]
```

`check-privacy.sh` needs Bash, Git, and Python 3. It runs the scanner's self-tests (`python3 -B -m unittest discover -s tests/privacy`) and then scans every tracked file of the checkout (path and contents). `--archive` adds a release archive. `--history` adds everything reachable from a revision: it walks the full tree of every reachable commit and scans each distinct path (files, symlinks, submodule entries, and directories) by name and each distinct blob reachable from at least one non-excluded path once by content, plus every commit message, the author/committer header of every commit, and an annotated tag named by the revision (message and tagger). Results do not depend on the order in which Git lists objects. It exits nonzero on any finding. `--skip-self-tests` omits the unittest run; the self-tests use it to exercise the wrapper itself. GitHub Actions runs it with `--archive` in the `linux-archive` and release `package` jobs.

**Output is redacted.** A finding is printed as `LOCATION:LINE: CATEGORY` with a category count summary. It never contains the matched text. A file or archive member whose own name matches is shown as `<redacted path #N>`, and history objects are shown by abbreviated object ID (paths found in history are reported separately from blob contents). Control and non-ASCII characters in a displayed path are escaped as `\x{HEX}`. An archive is never shown by its file name: its gzip header is reported as `<archive>` and a matching file name as `<redacted archive name>`. `check-privacy.sh` does not echo its arguments either; it prints `archive #N` and the resolved object ID of each `--history` revision. Output lines for binary members say `binary` instead of a line number. A `credential` finding also prints an **URGENT** notice: revoke or rotate the credential at its issuer, because deleting it from files or rewriting history does not revoke it.

**Categories.** Each rule is generic and no private value is stored in the scanner, its fixtures, or this document:

| Category | Detects |
| --- | --- |
| `personal_home_path` | `/home/NAME`, `/var/home/NAME`, `/Users/NAME`, or `C:\Users\NAME` for a non-placeholder `NAME` |
| `local_identity` | values derived **in process** from the scanning machine: login name, host name and FQDN, home directory, and the repository's Git `user.name`/`user.email`; plus `--identity`/`--identity-env` values and the newline-separated `SUMSHADE_PRIVACY_FORBID` variable (used for checkout, scratch, and build paths). Values are only compared in memory |
| `scm_ssh_remote` | `user@host:owner/repo` SSH remotes from a developer's Git configuration |
| `contact_email` | e-mail addresses outside documentation domains |
| `private_network` | RFC 1918 and link-local IPv4 addresses, unique-local/link-local IPv6 literals, and URLs to single-label or `.local`, `.lan`, `.internal`, `.intranet`, `.corp`, `.home`, `.home.arpa`, `.localdomain`, or `.private` hosts |
| `credential` | GitHub, GitLab, AWS, Slack, and Google token formats, private-key headers, and quoted `password`/`secret`/`api_key`/`token` assignments |
| `archive_metadata` | tar owner/group names other than `root`, absolute or `..` member names, and a gzip original-file-name header |
| `commit_identity` (`--history`) | author/committer/tagger e-mails that are not a well-formed GitHub noreply address, the automation identity, or in an allowed domain. The name and e-mail of those headers are also checked against every other rule, including `local_identity` |

**Allowlist and rationale.**

- Home-directory accounts `you`, `user`, `username`, `me`, `example`, and similar placeholders are portable documentation examples. `/home/you/.local/bin/sumshade` is the shortcut example in the README, `packaging/INSTALL.txt`, and [desktop integration](desktop.md), which need an absolute path. `tester` is the unprivileged container user in both workflows and the Docker check, and `runner` is the GitHub-hosted runner account. Home paths that follow a variable or word (for example `$scratch/home/.config`) are scratch layouts, not homes. System paths such as `/usr/share`, `/usr/local/share`, `/etc/xdg`, `/root`, `/run/user/UID`, and `/tmp` are never matched.
- E-mail domains `example.com`/`.org`/`.net`, `*.example`, `*.test`, `*.invalid` (RFC 2606/6761), and `users.noreply.github.com` are allowed. `localhost` URLs and `127.0.0.1` are portable.
- The public repository URL form `github.com/OWNER/sumshade` and `ID+NAME@users.noreply.github.com` are masked before derived identity values are compared. The About dialog, its test, and the docs link to the canonical public repository; that is required attribution, not a machine identifier. Other public GitHub links (for example the third-party projects in [naming check](naming-check.md) and the pinned actionlint release) contain no derived value and are not affected.
- Derived values shorter than four characters, or generic ones (such as `root`, `runner`, `tester`, `localhost`, `ubuntu`, `sumshade`), are ignored so that CI hosts do not produce false positives. The automation identity `waywr@localhost` is allowed as a commit identity only.
- Commit and tag identity headers: a well-formed `[ID+]LOGIN@users.noreply.github.com` address is public attribution, so that address and whole-word occurrences of the same `LOGIN` in that header's name are not compared. Any other text in the name, and the full address in any other e-mail, is still checked; for example a derived host name next to the public login, or a derived login inside an `example.com` address, is reported.
- Two exceptions hold only **synthetic** leak material and are skipped by `--tracked` and `--history`: the directory `tests/privacy/fixtures/positive/` (everything below it) and the exact file `tests/privacy/test_privacy_scan.py`. Siblings such as `tests/privacy/fixtures/positive-extra/` or `tests/privacy/test_privacy_scan.py.orig` are scanned. In `--history`, a blob whose content also appears at a non-excluded path is scanned. `--exclude` replaces the defaults with the same rule: a value ending in `/` is a directory prefix, any other value an exact path. The self-tests prove that the fixtures are detected, that `tests/privacy/fixtures/negative/` (portable examples and system paths) passes, and that the exclusions do not extend to other files, shared content, or similarly named paths. Credential-shaped test values are assembled at run time and are never tracked.

**Coverage and limits.** The scanner reads text files directly and reduces binary files, including the archive's `bin/sumshade`, to printable ASCII and UTF-16LE runs of four or more characters (Qt's `QStringLiteral` stores UTF-16). Archive scans cover every member name and content: the executable, desktop entry, `install.sh`, `uninstall.sh`, `INSTALL.txt`, and `SHA256SUMS`. It cannot recognize personal names or identifiers that match no rule and were not derived on the scanning machine (for example, another contributor's login on a different host), compressed or encoded content inside files, images, or phone numbers and postal addresses. It cannot inspect hosted surfaces such as pull requests, releases, CI logs, artifacts, forks, or caches. `--history` covers only objects reachable from the given revision, not other refs, reflogs, unreachable objects, or notes. A submodule entry is scanned by path only, not the submodule's own repository. Path bytes that are not valid UTF-8 are kept (never replaced) for matching and shown escaped. A clean result means only that no rule matched.

### Portable archive check

`./scripts/check-portable-archive.sh` checks that the release archive does not depend on or record the checkout it was built from. It clones the **committed** `HEAD` into a scratch directory under `${TMPDIR:-/tmp}`, below a synthetic home path `SCRATCH/home/fixture-RANDOM/` whose user-name-like segment is generated at run time, removes the clone's remote, and privacy-scans the clone's tracked tree. Then, from `/`, with `HOME` set to that synthetic home and the XDG directories and `TMPDIR` inside it, it runs the clone's `scripts/check-linux-archive.sh --build v0.0.0`. That builds the package, verifies its digest, and privacy-scans the archive with the original checkout, the clone, the scratch directory, and the caller's home as forbidden values. It then runs the temporary-home install lifecycle and launches the installed desktop entry with `gtk-launch` on a private Xvfb display, outside both checkouts. Finally it confirms that the original checkout's status and `HEAD` are unchanged. `--fetch-tray-host` and `--require-wm` are forwarded to the desktop check. Prerequisites are those of [Linux archive checks](#linux-archive-checks) and the [desktop test tools](#desktop-test-tools), plus Git. `check-linux-archive.sh` labels the archive `<release archive>` and its scratch directory `<scratch>` in its own diagnostics instead of printing absolute paths. The portable check captures the run's output and fails if any `check-linux-archive.sh:` or `privacy_scan:` line contains the synthetic user segment or the scratch path; it prints only line counts. The nested path makes the desktop check's Unix sockets longer, so a long `TMPDIR` is refused up front (dbus-daemon accepts socket paths of at most 99 bytes; the default `/tmp` fits). Output from other tools (compiler, installer and desktop helpers) may still contain scratch paths and is only counted for information. Paths and synthetic values are never written to tracked files. The scratch directory is removed on exit.

## Nested XFCE StatusNotifier coverage

The [recorded nested XFCE runs](desktop-test-results.md#tray-verification) used an XFCE panel's StatusNotifier tray on private Xvfb/XFWM sessions. They were separate production-binary checks with a real panel, not part of the offscreen tests, the XEmbed check below, or the panel-free nested desktop checks.

## Opt-in real X11 tray check

```sh
./scripts/check-tray-local.sh
```

The local wrapper runs `./scripts/check-tray.sh` directly if `stalonetray` is on `PATH`. Otherwise, it downloads the Ubuntu package and extracts it into the writable checkout. This fallback requires `apt-get`, `dpkg-deb`, `ldd`, existing Ubuntu indexes covering `universe`, access to the configured mirror, and the package's runtime libraries already installed. The wrapper installs nothing and does not update package indexes.

The check builds the production `sumshade` executable (`BUILD_TESTING=OFF`) and runs it with **stalonetray**, a real XEmbed tray host, on a private cookie-authenticated Xvfb display. It uses scratch home, configuration, state, cache, and runtime directories and does not connect to the caller's display or desktop session bus. Configure and build each have a 120-second deadline; the desktop driver has a 60-second deadline, with time for cleanup. The driver stops and reaps its children before `check-tray.sh` removes the scratch tree. A missing tool, unsupported host or Qt platform configuration, or failed interaction is an error, not a successful skip.

Prerequisites: Bash, the [production build tools](../README.md#build-and-launch) including Make or Ninja, Qt's `xcb` plugin, GNU `timeout`, `Xvfb`, `xauth`, `mcookie`, `stalonetray` (0.8.3 used for host setup on Ubuntu), `xdotool`, `xwininfo`, `xprop`, `xclip`, `xev`, Python 3, and `libX11.so.6`. Observing the **History** and **Configuration** submenus requires Qt's Linux accessibility bridge, `dbus-daemon`, `dbus-send`, `at-spi2-registryd`, and a `python3` on `PATH` that can import PyGObject and the AT-SPI 2.0 typelib in the driver's clean environment. On Debian/Ubuntu the D-Bus tools, registry, and Python dependencies are provided by `dbus-daemon`, `dbus-bin`, `at-spi2-core`, `python3-gi`, and `gir1.2-atspi-2.0`.

The check looks for the docked XEmbed icon and uses X11 mouse and keyboard input, not synthetic Qt tray signals. It checks visible startup, single-click raise and reopen, continuing pending arithmetic, opening and dismissing the **About** dialog, copying results and equations from **History**, and clean exit via **Quit**. It does not read the About build text or activate its link; use the checklist below for those.

The driver right-clicks the tray icon, then uses the arrow keys to open the **Configuration** submenu. A private AT-SPI bus lets it read submenu labels, row positions, and the state of the checkable menu item **Also clear saved history with AC / Delete**. AT-SPI only observes: the driver clicks outside to dismiss the menus without changing the setting, or clicks the item to toggle it. Selecting the item closes the menus, so the driver reopens the submenu to verify the new state.

The test verifies that the item starts unchecked in both fresh and legacy sessions and that a default reset keeps the legacy result. AC and Delete preserve completed entries immediately and through restart when the item is unchecked; when checked, both empty **History** immediately and the erased entries do not return after restart. The test checks that the preference survives restart in both states, toggling does not itself erase history, and Backspace and on-screen `⌫` edit the pending expression without erasing history in either mode.

There is no window manager or compositor in this tray fixture, so it does not verify desktop focus policy or backdrop dismissal with a tray. It does not cover other tray hosts, native Wayland or XWayland trays, or physical desktops. The bare-Xvfb smoke and restart checks run **without** a tray host.

## Opt-in nested desktop checks

Each command builds and runs the production executable (`BUILD_TESTING=OFF`). These checks start their own cookie-authenticated X displays, use separate home, configuration, and state directories, and do not send input to the calling desktop. The Weston checks also use a private Wayland socket. The configure and build steps each have a 120-second deadline, and the desktop driver has a 75-second deadline. The driver stops and waits for the processes it launched before `check.sh` removes its scratch directory. A missing tool, unsupported fixture, failed assertion, or scratch-removal error exits nonzero; there are no skipped passes.

```sh
./scripts/check.sh --desktop-x11
./scripts/check.sh --desktop-wayland
./scripts/check.sh --desktop-xwayland
./scripts/check.sh --no-pkg-config
```

- **All four** need the production build tools, Bash, `Xvfb`, `xauth`, `mcookie`, `xdotool`, `xwininfo`, ImageMagick `import` for X11 RGB capture, `python3`, GNU `timeout`, and `nm`. ImageMagick must allow reading the private Xvfb output window.
- **`--desktop-x11` and `--no-pkg-config`** additionally need `Xephyr`, XFWM 4 with compositing and Xfconf, `dbus-daemon`, `dbus-send`, `xrandr` with RandR 1.5 monitor support, `xprop`, `xev`, `stdbuf`, `libX11.so.6`, and Qt's `xcb` plugin. The fixture looks for `xfconfd` on `PATH` or uses the absolute `Exec` path in the installed `org.xfce.Xfconf.service` file under `/usr/local/share` or `/usr/share`. The `--desktop-x11` check additionally needs `xclip`, `pkg-config`, and XCB development files. The fixture requires Qt to recognize both virtual RandR monitors; it fails rather than falling back to a single monitor.
- **`--desktop-wayland` and `--desktop-xwayland`** need Weston with its X11 backend, Pixman renderer, and desktop shell (tested with Weston 14.0.2). The native Wayland check needs Qt's `wayland` plugin. The XWayland check needs Weston's XWayland module, `Xwayland`, `xprop`, `libX11.so.6`, Qt's `xcb` plugin, `pkg-config`, and XCB development files. It exercises Weston from parent X11 input, not by faking Wayland input or connecting to an existing compositor.

To reproduce just the production build with CMake's pkg-config discovery disabled, use a fresh directory:

```sh
cmake -S . -B build/no-pkg-config -DBUILD_TESTING=OFF -DCMAKE_DISABLE_FIND_PACKAGE_PkgConfig=TRUE
cmake --build build/no-pkg-config
```

`--no-pkg-config` does this in a scratch build, checks that `SUMSHADE_HAVE_XCB` is absent from the compile commands and that `sumshade` does not directly import `xcb_get_selection_owner`, then runs the fallback over a compositor that owns the X11 compositing selection. Qt's `xcb` plugin can still use XCB; the optional Sumshade overlay implementation is the code omitted from this build.

### Checkout-local tools on Ubuntu

On **Ubuntu 26.04 LTS x86-64 (amd64)**, run this from a writable checkout as a regular user if you do not have the nesting tools on `PATH`:

```sh
./scripts/check-desktop-local.sh
```

With no arguments it downloads the tools once and runs all four modes in the order shown above. It reports each exit status and, if any mode fails, returns the first nonzero status after running the rest. To run only one mode, pass its flag, for example `./scripts/check-desktop-local.sh --desktop-wayland`.

This entry point requires Bash, APT, `dpkg-deb`, network access to the configured Ubuntu repositories, and existing package indexes covering `main` and `universe`. All other build tools, Qt plugins, and fixture dependencies listed above must already be available. For an APT error, check that the existing indexes contain the packages and that the configured mirrors are reachable.

The script uses `apt-get download` for `xserver-xephyr`, `weston`, `xwayland`, `libweston-14-0`, `libaml0t64`, `libei1`, `libfreerdp-server3-3`, `libneatvnc0`, `liboeffis1`, and `libseat1`. It extracts them into a unique `.check-build.tools.*` directory in the checkout and removes that directory on exit. It does not install packages, update indexes, or change package sources. The tool and library search paths and Weston's module map, data directory, and helper directory are set only for the `check.sh` subprocesses.

See the [previous nested desktop results](desktop-test-results.md) for fixture observations and cleanup history.

## Physical desktop checklist

The [previous nested runs](desktop-test-results.md) did not exercise physical desktops, mixed-DPI or fractional scaling, vertically offset monitors, panel work areas, compositor window rules, XWayland stacking against ordinary windows, or compositors other than the fixtures. Nested geometry and pixel assertions do not replace a visual check on a real desktop.

Use a disposable desktop session (for example, a VM with a panel and its tray already enabled) for manual tray testing. Do not reconfigure a live desktop to add or remove tray support. Build the production binary there and launch from a terminal with fresh state:

```sh
scratch=$(mktemp -d)
XDG_CONFIG_HOME="$scratch/config" XDG_STATE_HOME="$scratch/state" QT_QPA_PLATFORM=xcb ./build/sumshade
```

For a native Wayland session use `QT_QPA_PLATFORM=wayland` instead. Reuse those same absolute configuration and state paths for restart checks; after the last Sumshade instance exits, remove the temporary directory with `rm -rf -- "$scratch"`. Record the tray host or absence of one, compositor/window manager, Qt backend, display layout/scales, and which steps actually passed:

1. **Tray activation:** Confirm that the calculator opens visibly on launch and an icon appears in the notification area (check overflow if applicable). With a host that supports single-click activation, click once while the calculator is open: it should raise the same window without creating another. Enter `7 + 8.`, press Escape, and wait for the calculator to disappear while the icon remains. Single-click to reopen `7+8.`, then enter `5 =` to get `15.5`. If the host does not send single-click activation, record that limitation, not a pass.
2. **Tray menu:** Right-click the tray icon and confirm **About**, the **Configuration** and **History** submenus, and **Quit**. Open the **About** dialog and verify `Sumshade` and either `Development build` or `Version vX.Y.Z` with the tag supplied at configure time. Activate the link using a browser only inside the disposable session and confirm it opens <https://github.com/juvinious/sumshade>. Close **About**, then open the tray menu again and expand **Configuration**. Confirm that **Also clear saved history with AC / Delete** is unchecked in a fresh session. Click outside the menus without selecting the item and confirm the calculation is unchanged. Dismiss the calculator, choose **Quit** from the tray, and confirm the icon disappears and the launch command returns successfully.
3. **Composited X11:** Start with the pointer away from the center and an ordinary window underneath. Confirm that the frameless calculator opens centered and above ordinary windows, with a visibly translucent backdrop on the chosen display. Check that the keypad is legible and that clicking inside it performs arithmetic without dismissal. Try Escape and a backdrop click separately; each should remove both calculator and dimming. Place a harmless clickable control underneath the backdrop and verify it does not receive the dismissing click. With a tray, reopen via the icon and confirm the current calculation is unchanged.
4. **Multiple displays:** Relaunch with the pointer on each display, including a non-primary one, with mixed scales or offsets if available. Confirm that only the chosen display is dimmed and that the card is centered on it. Note any panel, focus, or window-manager effects.
5. **Fallback and no tray:** Test X11 without compositing and a native Wayland launch. Expect a compact frameless window, no dimming or outside-click dismissal, working input, and no in-app close button. In a disposable session with no tray host, confirm the app still starts visibly and Escape exits the process. Note Wayland placement and, if configured, verify a compositor rule separately. Record XWayland separately from native Wayland.
6. **Reset and restart:** Complete `7+5`, begin another expression, and use AC. Verify the display is `0` and `7+5 = 12` remains in **History**, including after quitting and relaunching. In the tray's **Configuration** submenu, click **Also clear saved history with AC / Delete** to check it. With the option on, verify that Backspace and `⌫` shorten an entry without clearing **History**, then verify that Delete resets to `0` and **History** shows **No recent results**. Quit and relaunch: reopen **Configuration** and confirm the item is still checked and the old history has not returned. Click the item again to uncheck it, complete a new equation, and verify that the next reset preserves the new entry. If your keyboard has a physical Clear key, try it on a reset and record the result separately from the automated checks.
