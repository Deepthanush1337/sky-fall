# Skyfall repository audit

Reviewed December 16, 2026 against the initial import (`335bc6c`). The review covered the Python planner, shared protocol and input handling, Windows clients, native Mac interfaces, Linux preview, packaging, CI and public documentation. Windows desktop was the priority.

## Findings and fixes

| Area | What changed | Regression checks |
| --- | --- | --- |
| Desktop startup | Added a Windows workspace, launcher and optional Qt dependency. The offline demo runs on a generated image. | `tests/test_desktop.py` |
| Screen sharing | Require a selected display and per-run consent. Recheck the display before and after grabbing a frame. Stop Mac CLI capture when exclusions cannot be applied. | `tests/test_desktop.py`, `tests/test_mss_capture.py` |
| Input | Reject an unavailable display, restore the target for Windows CLI confirmations and preserve UTF-16 limits and CRLF across Python and Rust. | `tests/test_cli_refocus.py`, `tests/test_lines_parity_fixture.py`, `clients/brain/lines/tests/act_parity.rs` |
| Configuration and cleanup | Reject ambiguous booleans, non-finite values and invalid limits. Close session resources on early returns. | `tests/test_config_errors.py`, `tests/test_desktop.py` |
| Windows coverage | Fix the recursive listener in the bridge test and run it on Windows. Resolve Git Bash on Windows for installer tests. | `tests/test_windows_control.py`, `tests/test_install_script.py` |
| Product and docs | Refresh the app icons, Mac styling, Windows layout and web guides. Replace unsupported install and popularity claims with source builds and platform-specific disclosures. | `scripts/render_brand.py`, Swift tests, browser checks from 320 to 1440 pixels |

The [Helm](https://github.com/rushmanthnalluri/helm) comparison informed the local voice workflow. A bounded recording becomes an editable draft. Users choose when to share it, and can discard the recording with Escape. Reusing a task starts in Preview.

## Verification and release limits

Run `python -m pytest -p no:cacheprovider` with the development and desktop extras installed. The [CI workflow](.github/workflows/ci.yml) also exercises the native clients, Linux virtual display, Swift build, Windows installer, dependency and repository checks.

- The automated workspace tests use generated frames, simulated audio and an HTTP test transport. Validate real microphones, mixed-DPI display switching, the emergency stop and physical input in a disposable desktop before distributing a build.
- Preview and Drive share the entire selected Windows display. Close private windows and review [SECURITY.md](SECURITY.md) before testing a model. A new Drive run observes the current screen and can choose different actions.
- Windows does not support the POSIX ownership checks used by the Codex CLI provider. Use a supported provider from the workspace. Platform-specific test skips are documented in `tests/conftest.py`.
- Linux remains a preview. Native client features vary by platform. See [clients](clients/README.md) for the support matrix.
- Source builds are documented in [README.md](README.md). A passing build does not verify installer signing, notarization, end-user permissions or live service access.

## December 17, 2026 Upgrade & Hardware Verification

| Area | Verified changes & measurements | Notes & limits |
| --- | --- | --- |
| Phase 1 parity & gate speed | Paced Windows Drive typing (`15 ms/char`, `1,000`-char cap, per-char modifier/takeover/foreground guards), Windows deny rules parity (`clients/brain/gate/`), Live `act` limits & 2 s stop timeout, TLD normalization, and fast-path `ansi_c_strings`/`normalize_for_deny` (`starts_skyfall_agent` `< 3.3 ms` at `2,000` chars). | `test_gate_self_launch.py` and `clients/brain/gate` parity suite passed. |
| Windows Qt Workspace & all 4 modes | Connected `src/skyfall/desktop/` to `Hub` over mutual HMAC (`wire.py`) + `skyfall-surface.exe`. Unlocked `Preview`, `Background`, `Drive` (`Cancel / Now` pill + `WindowsFrontApp` focus restore), and `Guide` (click-through `Overlay` for shapes, ink, `point`, and markdown `answer`). Fixed `UpdateLayeredWindowIndirect` bounds by clipping shadow paint inside `Floating.paintEvent` (verified 0 Qt warnings at `1.0x`, `1.25x`, `1.5x` scale). Added Credential Manager key store, DPAPI SQLite history/routines/privacy rules, and 4 local STT models. | Tested on Windows 11 (`test_desktop.py`, `test_workspace_wire.py`, `test_handsfree.py`, plus live Qt scale check). |
| Differentiators (Verify, Routines, Firewall) | Added pre/post-action checkpoints (`verify.py`) stopping on focus drift/unchanged targets (`postcondition_failed`), zero-token routine teach/replay (`teach.py`, `server/routines.py`) escalating to `locate`/vision planner on mismatched steps/modals, and local Privacy Firewall (`firewall.rs`, `Privacy` tab, `PrivacyRules.swift`, `pixels.rs::protect`). | Real Windows 11 hardware smoke (`scripts/windows_fixture.py` against `skyfall-fixture.exe`) verified WGC single-app crop, `IsPassword` blackout, UIA Background text entry/button click with unchanged cursor, pinned rect blackout, excluded-app fail-closed stop, and routine replay. |
| Benchmarks & Installers | Measured on Windows 11: `skyfall bench capture --display 1 -n 50` (`1280x720` MSS grab median `47.3 ms`, JPEG q70 `2.7 ms`, `72 KB`) and `scripts/bench_speed.py` offline `click` (`endpoint 516 ms`, `feedback 813 ms`, `action 2516 ms`, `done 3047 ms`, 10/10). Pinned `pyreadline3==3.5.6` in `scripts/brain-lock-windows.txt`, documented reproducible targets (`make msi-windows`, `make dmg`, `make appimage-linux`), and added [docs/SMOKE_CHECKLIST.md](docs/SMOKE_CHECKLIST.md). | macOS (`SecureFieldMask` web password scan, Swift tests, `Skyfall.dmg`) and Linux (`e2e.sh`, `AppImage`) were NOT run on local macOS/Linux hardware from this Windows host; they are verified via CI runners. |
| Open-Skydive audit parity | Added `grounding/ocr.py` (`OcrReader`, AX-first + Tesseract/WinRT OCR fallback, fail-closed disambiguation), `capture/landmarks.py` (Set-of-Mark pixel badges), `brain/goal_check.py` (save-receipt guard), `instant.withdrawn()` + expanded shortcuts, mid-turn focus/display drift invalidation in `_replan_watch`, and `AreaPicker` + local toggles in the Qt workspace (`tests/test_grounding_ocr.py`, `tests/test_landmarks_and_goal_check.py`). | `tesseract` CLI binary was not installed on this Windows host (TSV parser & sparse+page fusion verified offline; built-in Windows WinRT `Windows.Media.Ocr` verified live on a synthetic `"Save Changes"` image on Windows 11). |
