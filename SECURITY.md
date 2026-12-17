# Security

Skyfall can see your screen and, in `--live` mode, control your mouse and keyboard. Treat it like any tool with those powers.

## Reporting a vulnerability

Please report privately to the maintainers (open a private security advisory on the repository once it is public). Do not open a public issue for vulnerabilities. We aim to reply within 7 days.

## Windows workspace

The Windows offline demo uses a generated frame. Preview, Background, Guide, and Drive send the task and frames from the selected display or single-app capture (`skyfall-surface.exe`) to the endpoint shown before each run.

- **Authenticated local Hub & capture child:** The Qt workspace connects over loopback WebSocket to an embedded `Hub` using mutual owner HMAC (`SKYFALL_OWNER_TOKEN`). When `skyfall-surface.exe` is present, capture and Background UI Automation run in an isolated anonymous-pipe child process with no network listener and no Drive capability.
- **Single-app, Area & Password Masking:** Selecting an app under **Share** uses per-window `Windows.Graphics.Capture` compositing (`skyfall-surface.exe`) and omits/blacks out `IsPassword` UI Automation bounds before JPEG encoding (verified on Windows 11 against `skyfall-fixture.exe`; other frameworks such as custom-drawn or Chromium web content should be checked separately before relying on field masking alone). Using **Select area** crops full-display frames (after client masking when `skyfall-surface.exe` is active) before sending them to the brain.
- **Local OCR, Visual Landmarks & Safety Guards:** Opt-in **Local OCR (`local_ocr`)** is untrusted in repository-local `skyfall.toml` (`CWD_CONFIG_UNTRUSTED`), validates language tags (`validate_language`), clears `OcrReader` caches on `frames_held`, `stop()`, and `close()`, fails closed on zero or multiple matches, and still runs resolved `click`/`type` actions through `SafetyGate` and `Guide` mode restrictions. **Visual landmarks (`use_landmarks`)** annotate only unheld frames after client masking, **Save check (`goal_check`)** holds `done` on visible unsaved markers, and `_replan_watch` aborts streams if foreground app, display, or frame dimensions drift mid-turn.
- **Client-side Privacy Firewall:** The **Privacy** tab configures `SKYFALL_NEVER_SHARE` (refuses capture when an excluded executable is visible), `SKYFALL_REDACT_RECTS` (blacks out pinned screen rectangles and drops overlapping UIA subtrees), and `SKYFALL_SCAN_TEXT` (masks UIA elements containing `sk-`, `ghp_`, `AIza`, `bearer `, or 13+ digit card patterns). If privacy filters are set and `skyfall-surface.exe` is unavailable, sharing stops fail-closed. Pattern scanning inspects UIA element fields only (not raw bitmap OCR), so non-UIA windows still rely on pinned regions or never-share rules.
- **Confirmation, pacing & kill switch:** Drive mode enforces a 1,000-character limit per `type` line, paces `SendInput` at 15 ms/char while checking modifiers, user input, and foreground window before every character, restores the exact `(HWND, PID)` via `WindowsFrontApp` after `Cancel / Now` pill approval, and releases held keys on `Esc` twice within 1 second. Windows UIPI withholds injected keys and hook notifications while an elevated window is focused; avoid running Skyfall as administrator.
- **Credentials & encrypted storage:** Provider keys saved in Controls are stored in Windows Credential Manager (keyed by vendor and endpoint SHA-256) and never written to plaintext files or logs. Opt-in task history, recorded routines (control descriptors only, never typed field values), and privacy firewall rules are encrypted with Windows DPAPI (`CryptProtectData`) in `~/.skyfall/workspace.sqlite`.
- **Voice:** Local speech models (`whisper:small`, `whisper:turbo`, `parakeet:v3`, `canary:180m-flash`) download SHA-256-verified ONNX files from Hugging Face and transcribe audio locally. Dictation puts text in an editable draft without posting input. **Voice Drive** asks once per session to act after pauses; nearby voices can trigger commands while the indicator shows Listening, and saying `"stop"` or pressing `Esc` twice ends the grant (also capped at 60 s of silence or 10 minutes total).

## Mac app and command line

- **Disclosure first.** The app streams the whole screen to the model you pick by default and says so on one screen, accepted once, before any frame is sent; the menu bar shows what is sent and to whom while it runs. Private mode sends one app only. The command line injects nothing unless you pass `--live` and confirm at the prompt.
- **Kill switch.** Esc twice within 1 s stops the run and releases held keys. Real mouse or keyboard input pauses the agent. `--live` refuses to start if the listen-only input tap cannot be installed.
- **Confirmation for irreversible actions.** Sending a message or email, deleting, purchases and payments, and entering credentials ask first (the user can turn confirmations off). See the Safety section of the README.
- **Mac password masking.** On macOS the app also blacks out password fields in every frame before it is encoded. The focused password field is always covered, wherever it is: on the whole screen the system-wide focus is checked (so a prompt in another app's panel counts), in Private mode the shared app's. When the app cannot tell whether the focused element is a password field, cannot read its bounds, or does not have Accessibility access, it sends no frame. Other password fields of the front app (or the shared app) are hidden on a best-effort basis, from a scan refreshed at most every half second. Chrome reports the focused field as the page, so for now a Chrome password field relies on that scan (web content is scanned first): a field that appears between scans can show briefly. While frames are held for more than about 2 s, the app says why and the agent pauses instead of acting on an old screenshot; if the hold lasts, the run stops and names the cause. Fields an app does not report to Accessibility, custom controls, and the Python-only capture of `skyfall run` are not covered.
- **No remote telemetry.** Timing logs are local JSONL files under `runs/`. The update checker, model catalog and speech downloads may contact their respective hosts.
- **Provider keys.** The Mac app can use the login Keychain. CLI keys are read from environment variables at call time. Config files only name the variable. Logs record variable names, never values. Provider error messages are reduced to the error text.
- **Pinned dependencies.** Exact versions in `pyproject.toml`.

## What you should know

- Screenshots of your screen are sent to the model provider you choose, and to the decision provider for risk and verification checks. Use a local server (`ollama:`, `lmstudio:`) if that is not acceptable.
- `runs/*.jsonl` contains the prompts, typed text and model output. Keep it private.
- On macOS, exclude apps from capture with `--exclude-app <bundle id>` (for example a password manager).
- Grant Screen Recording, Accessibility and Input Monitoring only to the terminal you run it from.
