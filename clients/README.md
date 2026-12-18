# Skyfall clients for Windows and Linux

Rust workspace: `core` (shared, OS-neutral), `windows`, `linux`. The macOS
client is the Swift package in `app/` (moving to `clients/macos/`). Layout,
technology choice and first tasks: `MONOREPO.md`.

```
make test-clients       # every Rust test, plus end-to-end runs against the real brain with the fake model
make test-windows       # Windows crate only
make check-windows      # type-check the real Windows backends from any OS (needs the msvc target in rustup)
make test-linux         # Linux crate only
make check-linux        # type-check the Linux backends for x86_64 Linux from any OS (rustup target)
make e2e-linux          # Linux only: real backends against Xvfb, at-spi2-core and GTK windows
make appimage-linux     # Linux x86_64 only: AppImage with the bundled brain (never published)
make build-clients      # release binaries
```

The Windows client's real backends, its fixture app, end-to-end test and MSI
packaging: `windows/README.md`.

Every test runs on any OS: the OS seams (`core/src/backend.rs`: capture,
accessibility, input, process identity) have fakes (`core/src/fakes.rs`) that
never capture the real screen or touch the real pointer or keyboard. The
end-to-end tests start the brain with the scripted fake model
(`scripts/fake_brain.py`, loopback only, no key) when `SKYFALL_PYTHON` points
at a Python with the brain installed; `make test-clients` sets it.

Run `skyfall-linux --help` or `skyfall-windows --help` to check options without connecting to a brain. Both clients support `--version`. A connection check without `--text` shares no screen. To pass a literal request beginning with two hyphens, use `--text="--example"`.

Try a client against a [local demo brain](../README.md#linux) with simulated capture and input. The brain still receives the request and a sample screen, so check which provider it uses.

```
cargo run --locked --manifest-path clients/Cargo.toml -p skyfall-linux -- --fake --text "show me a dry run"
```

In the demo, look for `preview: click at (640, 360)` and `preview: type 18 characters`. A dry-run lists proposed actions as they arrive. Coordinates refer to the captured image. Previews show text lengths and omit app and folder names. Model replies and error messages can still contain private information.

Dry-run is the default. Guide refuses input and returns explanations in the terminal. Background requires a bound app. The headless binaries refuse Drive, which needs the app’s consent flow.

## Manage screen-sharing consent

Before the first real task the terminal asks you to approve the recipients. A new recipient triggers another prompt. Saved approvals are shared by the Rust clients under `~/.skyfall/client-consent.json`. A local-only approval still counts. These approvals cover recipients across tasks and capture scopes. Check `--private` and the selected mode for each run.

| Command | Effect |
|---|---|
| `skyfall-linux --show-consent` | List saved recipients. The list can include private hostnames. |
| `skyfall-linux --forget-consent` | Clear saved approvals. The next real task will prompt again. |
| `skyfall-linux --consent-once --private Editor --text "Describe the toolbar"` | Ask for this task, ignoring prior approvals and leaving them unchanged. |

The first two commands run offline and must be used alone. Substitute `skyfall-windows` or the AppImage filename as appropriate. Clearing consent does not stop an active task, clear history or change app settings.

`--yes` accepts every recipient the service names and normally saves that decision. Combine it with `--consent-once` to accept only for this run. A real task can share screenshots in dry-run mode. Use `--fake` for simulated capture.

## Linux client

```
skyfall-linux [--brain URL] [--text TEXT] [--mode dry-run|background|guide] [--private NAME|pid:N]
```

| Part | X11 | Wayland |
|---|---|---|
| Full screen (default) | root window, RandR monitors | ScreenCast portal, monitor source, PipeWire (`pipewire` feature) |
| Private mode (fail closed) | the target's own window pixmaps (Composite) on a black frame; windows by `_NET_WM_PID` plus /proc start time; a window shows only after Damage reports the app redrew all of it since its pixmap was made (first redirect, map, resize) | ScreenCast portal, window source (the compositor streams that one window) |
| Accessibility (Private mode only) | AT-SPI over zbus, only connections whose pid (and start time) is the target, checked again for every bus name met while walking; password text never read; full-screen runs never touch AT-SPI | same |
| Background mode | AT-SPI Action (a press-like action only, never "action 0"), EditableText, Component.GrabFocus; pointer and keyboard untouched; coordinate input refused | same |
| Drive mode | XTest (refused while the user holds a modifier) | RemoteDesktop portal |
| Esc twice | XInput2 raw events; XTest input is tagged as the agent's | GlobalShortcuts portal stop shortcut (default Super+Esc), stops everything at once; counts only when the compositor reports the keys it bound |

Background mode needs a working stop monitor: without one (no XInput2, or a
stop shortcut the compositor did not bind) only dry-run and guide run.
Portal calls time out (10 s for a call, 120 s for a dialog answer).

`--private NAME` matches /proc comm, the executable name, X11 WM_CLASS or the
AT-SPI application name; two running instances are refused (use `pid:N`).
The client sends `platform: "linux"` in session.create (the core derives it
from the client name).

What has run where:

- macOS: every pure part (pixels and JPEG, window ownership, paint tracking,
  the AT-SPI walk over a scripted bus, key maps, XInput2 mapping, portal
  parsing, target resolution, the stop-monitor rule) is unit-tested;
  `make check-linux` type-checks and clippy-checks all Linux code except the
  `pipewire` module.
- Real Linux (Ubuntu 24.04, Xvfb, throwaway machine): `scripts/e2e.sh`
  passes, and `pw.rs` type-checks against libpipewire. The Wayland portals
  at runtime have not run; the AppImage script has run there (see the PR).
- Wayland Private mode: the portal does not say which process owns the
  window the user picked, so the binding is the user's pick in the dialog.

The AppImage script remaps build paths in the binary (`--remap-path-prefix`),
drops pip's `direct_url.json`, and fails if the home or repo path appears in
the client, the brain or its metadata.

Dependencies are pinned exactly in `Cargo.toml` and fixed with checksums in
`Cargo.lock`; build with `--locked`. Add one only pinned, with a reason.
Linux: `x11rb` 0.13.2, `zbus` 5.13.2 (pure Rust), `jpeg-encoder` 0.6.1 (pure
Rust, all OSes), `pipewire` 0.9.2 (optional, needs libpipewire-0.3 and clang).
