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
