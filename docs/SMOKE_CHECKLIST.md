# Skyfall Real-Desktop Smoke Checklist

Run this checklist on real hardware before cutting a release build. Automated unit, protocol, and gate parity suites do not replace these physical desktop checks.

## Windows (Qt Workspace + `skyfall-surface` + `skyfall-windows`)

1. **Automated Hardware Fixture (`scripts/windows_fixture.py`):**
   - Run `.venv\Scripts\python.exe scripts/windows_fixture.py` (with `.tools\skyfall-fixture.exe` and `.tools\skyfall-surface.exe`).
   - Leave the pointer still and keep the fixture visible. The display check inspects fixture pixels locally without writing screenshots.
     - Single-app WGC frame matches fixture bounds (`App-only WGC`).
     - `IsPassword` control area is solid black and omitted from the UIA tree.
     - With optional text scanning disabled, full-screen capture shows a black password box and a visible non-password field.
     - Background mode enters `"hello from skyfall"` and presses the fixture button while leaving the mouse cursor unchanged.
     - Privacy Firewall masks pinned region pixels (`SKYFALL_REDACT_RECTS`) and halts capture when an excluded process is visible (`SKYFALL_NEVER_SHARE`).
     - Teach-by-demonstration routine replays in `dry-run` (`previewed`) and `background` via Hub with zero model calls. The fixture must receive `Sunset Ridge 2026` exactly.
2. **Qt Floating Bar & Layered Window Safety (`skyfall desktop`):**
   - Open `skyfall desktop` at 100%, 125%, and 150% Windows display scaling.
   - Drag the bar left/center/right, toggle all 4 tabs (`Controls`, `History`, `Voice setup`, `Privacy`), type multi-line prompts, open dropdowns, and resize. Confirm zero `UpdateLayeredWindowIndirect` console errors.
   - Verify **Try demo** works offline and leaves no saved task after restarting, with **Remember** both on and off.
   - In a test account with disposable data, enable **Remember** and preview a harmless task on the fixture. Restart and check that the task appears. Open a second workspace, turn off **Remember** and preview another task in the first workspace. It should report that saving is off. Restart both and verify neither task returns.
3. **All 4 Modes & Safety Controls:**
   - **Preview:** Run a task on a selected display and verify target circles appear without posting mouse/keyboard input.
   - **Guide:** Run a "how do I..." task in `Guide` mode; confirm click-through shapes (`box`, `circle`, `arrow`, `step`, `label`, `point`, `answer` markdown card) render cleanly without blocking mouse clicks underneath.
   - **Background:** Select a running non-elevated app under `Share` and run an element action; confirm cursor stays put.
   - **Drive:** Run `"Open Notepad and type Hello."` (or a multi-step Drive task). Confirm:
     - Confirmation pill (`Cancel` / `Now`) appears without stealing focus and restores the exact target `(HWND, PID)` on approval.
     - Pressing `Esc` twice within 1 s stops mid-line and releases any held modifiers.
     - Moving/clicking the mouse or pressing a key mid-run triggers user-takeover stop.
4. **Area Picker, Local OCR Grounding, Landmarks & Privacy Firewall:**
   - Click **Select area**, drag a rectangle (`>= 32x32 px`), verify capture & overlays stay confined to the crop, test `Esc` cancel, and clear back via **Full screen**.
   - Toggle **Local OCR labels**, **Visual landmarks**, and **Save check**; verify quoted `click "<Label>"` / `mark "<Label>"` and withdrawn phrases (`"... never mind"`) resolve locally and fail closed on 0 or >1 matches.
   - Save and remove a key in Windows Credential Manager via `Controls`; confirm `skyfall` reads it without writing plaintext files.
   - Configure a `Never-share` app, a `Pinned redact` region, and `Scan UI text for secrets` under `Privacy`; confirm capture refuses when the excluded app is visible and blacks out pinned/secret bounds.
   - Dictate (`Ctrl+D`) and test `Voice Drive` (`Ctrl+Shift+D`) with `whisper:small` or `parakeet:v3`; say `"stop"` to verify clean shutdown.
5. **Benchmarks & MSI Installer:**
   - Run `skyfall bench capture --display 1 -n 50` and `scripts/bench_speed.py`.
   - Build and smoke-check `make msi-windows` (`clients/windows/packaging/check-msi.ps1`).

## macOS (SwiftUI App + `skyfall-client`)

1. Build and verify `make app`, `app/scripts/test.sh`, and `make dmg && make dmg-check`.
2. Verify Screen Recording, Accessibility, Input Monitoring, and Microphone onboarding prompts.
3. Test `Private` mode (`FixtureApp`), Chromium/Chrome web password masking (`SecureFieldMask`), `Dry-run`, `Background`, `Drive` (`Cancel / Now` pill), `Guide` overlay, `Esc` twice, and `skyfall bench live`.

## Linux (`skyfall-linux`)

1. Run `clients/linux/scripts/e2e.sh` (X11 + Xvfb + AT-SPI + GTK windows) and `make check-linux`.
2. On a real Wayland session, test `ScreenCast` + `RemoteDesktop` + `GlobalShortcuts` portals (`--features pipewire`).
3. Build `make appimage-linux`. With no service running, check that `dist/Skyfall-linux-x86_64.AppImage demo` reaches `result: done` without a screen-sharing prompt. Try `demo --runs-dir demo-runs` followed by `replay demo-runs --summary` and verify the summary omits task text.
4. Verify `dist/Skyfall-linux-x86_64.AppImage --fake` completes a connection check without sending a screen. Confirm the build reports no host paths in the shipped Skyfall files.
