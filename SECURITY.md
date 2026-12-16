# Security

Skyfall can see your screen and, in `--live` mode, control your mouse and keyboard. Treat it like any tool with those powers.

## Reporting a vulnerability

Please report privately to the maintainers (open a private security advisory on the repository once it is public). Do not open a public issue for vulnerabilities. We aim to reply within 7 days.

## Windows workspace

The Windows offline demo uses a generated frame. Preview and Drive send the task and full frames from the selected display to the endpoint shown before each run. Close private windows first. **The Windows workspace does not mask password fields or exclude applications.** The decision model is local. Dictation downloads its model on request and processes audio locally. The regular microphone button keeps the transcript in an editable draft until you submit it.

Manual Drive requires consent for each task. **Voice Drive** instead asks once per session to send recognized requests and full frames to the displayed provider and to act after each pause. Basic scrolling, zoom and tab switching run locally. Audio stays on the device. Any nearby speaker can issue commands while the indicator shows Listening. Skyfall closes the microphone while working. Stop with the floating control or say "stop" while listening. The session expires after 60 seconds of silence or 10 minutes total.

Skyfall rechecks the selected display before and after each frame and stops if its ID or geometry changes. Drive stops when a protected action needs approval. Press Esc twice within a second to stop a run. Windows can withhold key events while an elevated app is in front. Avoid running Skyfall as administrator.

Workspace history is held in memory for the session. Command-line tasks and logs are stored separately.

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
