# Skyfall Architecture

Technical reference for Skyfall's runtime topology, wire protocol, safety subsystems, native OS clients, Rust brain crates, audio pipeline, MCP bridge, and verified self-updater.

## 1. System Topology

Skyfall splits orchestration ("the brain") from OS capture, accessibility inspection, and input injection ("the clients") across a strict local wire contract:

```text
+-----------------------------------------------------------------------------+
| Native Clients (capture, AX, overlay, input, user interrupt monitor)        |
|  - macOS (Swift): app/Sources/{SkyfallCore,SkyfallClient,SkyfallApp,       |
|                                skyfall-client,FixtureApp}                   |
|  - Windows (Rust): clients/windows/ (WGC, UIA, SendInput, WH_KEYBOARD/MOUSE)|
|  - Linux (Rust):   clients/linux/   (X11/Composite/XTest/XI2 + Portals/PW)  |
+-----------------------------------------------------------------------------+
       |  ws://127.0.0.1:8765/v1/session (Text JSON envelopes + Binary >BdI)
       v
+-----------------------------------------------------------------------------+
| Python Brain (`src/skyfall/`)                                               |
|  - server/ (`Hub`, `Session`, `WireGate`, `WireSink`, `SessionBrain`)       |
|  - brain/  (`Brain`, `StreamGuard`, `system_prompt`, `build_context`, `goal_check`) |
|  - capture/ & grounding/ (MSS/WGC, `landmarks`, `OcrReader`)                 |
|  - safety/ (`SafetyGate`, `TypedLine`, `AgentActing`, `KillSwitch`, egress) |
|  - commands.py (`LineParser`), draw.py (`DrawBudget`), instant.py           |
|  - providers/ (OpenAI, Anthropic, Gemini, OpenRouter, DeepSeek, Vercel,     |
|                Codex CLI, Ollama/LM Studio/vLLM), decide/, live/, point/    |
|  - audio/ (`EnergyVAD`, `VoicePipeline`, `STT`, `LocalTranscription`)       |
|  - mcp/ (`FastMCP("skyfall")`, `LocalHTTP`, `Bridge`), update.py            |
+-----------------------------------------------------------------------------+
       ^  IPC control channel (Unix socket or loopback TCP + token)
       |  `~/.skyfall/control-<port>.sock` (POSIX) / `control-<port>.json` (Win)
+-----------------------------------------------------------------------------+
| Incremental Rust Brain Port (`clients/brain/`)                              |
|  - `skyfall-protocol` (`clients/protocol/`)                                 |
|  - `skyfall-pycompat` (`clients/brain/pycompat/`)                           |
|  - `skyfall-gate`     (`clients/brain/gate/`)                               |
|  - `skyfall-lines`    (`clients/brain/lines/`)                              |
+-----------------------------------------------------------------------------+
```

Each client enforces the session mode (`dry-run` by default, `background`, `drive`, `guide`) locally as a second line of defense: `guide` mode refuses all acting commands in client code (`Command.isGuideSafe` in Swift; `Mode::posts_nothing` / `check_mode` in Rust), and `drive` mode requires explicit user consent (`drive_consent`).

---

## 2. Wire Protocol, Binary Media, and Mutual Owner HMAC

The authoritative specification is [`protocol/skyfall-protocol.v1.json`](protocol/skyfall-protocol.v1.json) (`$id: "urn:skyfall:protocol:v1"`), checked in lockstep against Python (`tests/test_protocol_spec.py`), Swift (`SkyfallCore/Protocol.swift`, `ProtocolSpecTests.swift`), and Rust (`clients/protocol/tests/spec.rs`, `clients/core/tests/spec.rs`).

### Text Envelopes
Every JSON text frame is an `Envelope` (`{type, id, session, ts, data}`) with `additionalProperties: false`:
- **Client → Brain (19 types):** `session.create`, `input.text.append`, `input.audio.end`, `computer.command.results`, `computer.input.nack`, `task.activate`, `task.dismiss`, `task.finish`, `confirm.reply`, `client.state`, `media.frame.meta`, `live.start`, `live.stop`, `ax.result`, `ax.elements`, `memory.set`, `answer.insert`, `draw.event`, `routines.set`.
- **Brain → Client (15 types):** `session.created`, `computer.label.updated`, `computer.commands`, `computer.safety.started`, `computer.safety.finished`, `confirm.request`, `ink.draw`, `say`, `task.updated`, `clock.report`, `error`, `live.state`, `live.transcript`, `live.activity`, `ax.query`.

### Binary `>BdI` `x-media` Frames
Media frames bypass JSON overhead using a 13-byte big-endian header (`struct.Struct(">BdI")`, `MediaFrame` in `app/Sources/SkyfallCore/MediaFrame.swift`, `clients/core/src/media.rs`):
1. `kind` (`uint8`, 1 byte):
   - `1` (`screen_frame`, Client → Brain): JPEG screenshot (paired with `media.frame.meta`).
   - `2` (`audio_in`, Client → Brain): PCM16 24 kHz mono little-endian microphone audio.
   - `3` (`voice_out`, Brain → Client): PCM16 24 kHz mono little-endian live agent audio.
2. `ts` (`float64`, 8 bytes big-endian): monotonic session clock timestamp (`>= 0`, finite).
3. `seq` (`uint32`, 4 bytes big-endian): monotonically increasing sequence number.

### Mutual Owner HMAC & Local Control Channel
When the macOS app spawns its own brain process (`BrainLaunch.swift`, `src/skyfall/server/__init__.py`):
1. The app generates a 32-byte random hex token (`BrainLaunch.newOwnerToken()`) and injects it via `SKYFALL_OWNER_TOKEN` in the child environment (`BrainLaunch.childEnvironment`), alongside `SKYFALL_EXIT_WITH_APP=1` and `SKYFALL_APP_KEYS`.
2. At startup, `take_owner_token()` pops `SKYFALL_OWNER_TOKEN` from `os.environ` so downstream processes (such as Codex CLI) never inherit it.
3. On WebSocket connect, the app sends a fresh single-use alphanumeric `owner_nonce` (32–128 chars) and `owner_proof = HMAC-SHA256(token, b"skyfall owner app\n" + nonce)` inside `session.create`.
4. `Hub.owner_proof()` verifies the app's MAC in constant time (`hmac.compare_digest`), records `owner_nonce` in `Hub._nonces` to block replay, strips the owner fields before payload handling, and returns `HMAC-SHA256(token, b"skyfall owner brain\n" + nonce)` in `session.created`.
5. If `Hub.owner_only` is true (brain started with an owner token), non-owner connections are closed with WebSocket code `1008`. On the app side, `BrainLaunch.proofsMatch()` rejects any listener that fails to prove knowledge of the token.
6. Local control (used by MCP): POSIX creates a `0700`-checked Unix socket at `~/.skyfall/control-<port>.sock`; Windows binds `127.0.0.1:0` and writes `{port, token}` to `~/.skyfall/control-<port>.json` (`_start_windows_control`).

---

## 3. Planner Pipeline, SafetyGate, TypedLine, StreamGuard, and DrawBudget

### Incremental Parsing & `StreamGuard`
Models emit one command per line (`click`, `double`, `drag`, `scroll`, `type`, `press`, `hold`, `release`, `wait`, `inspect`, `say`, `done`, `task`, `note`, `point`, `focus`, `open`, `copy`, `ink`, and draw verbs in `src/skyfall/commands.py`). `LineParser` executes each line as soon as its newline arrives.

`StreamGuard` (`src/skyfall/brain/stream_guard.py`) prevents duplicate or corrupted execution across retried/reordered `Delta` streams:
- Tracks contiguous bytes `_got` for the active `attempt` and buffers out-of-order chunks in `_pending` up to `MAX_PENDING = 256`.
- Drops late chunks from older attempts (`chunk.attempt < self.attempt`) and identical repeats.
- On a new attempt (`chunk.attempt > self.attempt`), verifies that the new attempt starts with the prefix `self.text` that already executed; if it disagrees, sets `self.diverged`, clears pending chunks, and halts the turn so no split plan runs.

### `SafetyGate`, `WireGate`, and `TypedLine`
Every action passes through `SafetyGate` (`src/skyfall/safety/gate.py`) and its server subclass `WireGate` (`src/skyfall/server/dispatch.py`), combining deterministic rules, fast-path checks, and decider scoring in `assess()` → `ordered_verdict()` → `finalize()`:

1. **Hard Deny Rules (`text_rules`):**
   - `DENY_TEXT` (after `normalize_for_deny`, which strips `$IFS`, `\` continuations, quote obfuscation, and `$'...'` ANSI-C escapes) and `WINDOWS_DENY_TEXT` (on `platform == "windows"`, including `cmd.exe` `^`-escape stripping in `windows_deny`) block destructive shell/disk commands and curl/wget-to-shell/interpreter pipelines.
   - `starts_skyfall_agent()` (`_SKYFALL_AGENT`) detects typed commands invoking `skyfall` / `python -m skyfall` (`run`, `serve`, `connect`, `mcp`): `deny` if `--yes*`, `--no-c*`, `--confirmations off`, or `--confirm yes` is present, otherwise `confirm`.
2. **Always-Confirm Rules (`rule_check`):**
   - Destructive delete combos (`CONFIRM_COMBOS`, `WINDOWS_CONFIRM_COMBOS`), quit/close combos (`CLOSE_COMBOS`, `WINDOWS_CLOSE_COMBOS`, which remain enforced even when `confirmations=False`), send shortcuts (`SEND_COMBOS`, `WINDOWS_SEND_COMBOS`), Windows system combos (`Win+R`, `Win+L`), and multiline text containing `LINE_BREAKS`.
3. **Fast Path (`fast_allow`):**
   - When `fast_path=True` and no keys/mouse buttons are held, `el_press` (`press #N`) and plain single-line `el_type` (`type #N "..."`) targeting `AXTextField` or `AXSearchField` (excluding `AXTextArea`, `AXComboBox`, dialogs, secure fields, or any field matching `SENSITIVE_FIELD` / mixed Latin+Cyrillic scripts / digits in `fast_name_ok`) skip the decider and execute with `ax_only=True`. If AX focus fails, the client returns `ax_focus_failed` and the brain re-assesses via the normal path.
4. **Decider Risk & Element Floor (`risk`, `floor`):**
   - Mutating actions query the configured `Decider` (`timeout_s = 2.5`, threshold `0.6`) with `q.risk(levels=5)`. Missing/unusable scores or decider failures fall back to `LocalDecider` or fail closed to `confirm`.
   - `SafetyGate.floor()` forces `confirm` whenever target element names or enclosing non-cancel dialog text match `LocalDecider`'s `risky()` stems, or when Space/Return/Tab-then-press lands on an unknown focus.
5. **`TypedLine` (`TYPED_LINE_CAP = 4000`):**
   - One `TypedLine` instance per `Session` accumulates plain typed characters across commands until an `enters_line()` trigger (Return, `LINE_BREAKS`, `Control+M`, `Control+J`) or `backspace`/`delete`.
   - On submission (`line_check`), the full accumulated line is re-evaluated through `text_rules()` so splitting `sudo rm -rf` across multiple `type` commands cannot bypass `SafetyGate`. Overflow past `TYPED_LINE_CAP` escalates to `confirm`.
6. **Ordered Finalization & Execution Guard:**
   - `WireGate.ordered_verdict()` re-checks `rule_check`, `line_check`, and `closes` in serial command order against both `SafetyGate.held` and client-reported `client.state.held` (`reported_held()`).
   - Before dispatch, `WireSink.execute()` checks `stale()` (17×17 pixel neighborhood diff around target coordinates when the frame is >1.5 s old), refuses `scripted` planners outside `dry-run`, enforces `stopping()`, and marks `sent_cmd_id`.

### `DrawBudget`
Screen annotations (`box`, `highlight`, `circle`, `ellipse`, `line`, `arrow`, `stroke`, `step`, `label`, `card`, `text`, `pen`, `marker`, `erase`, `answer`, `clear`) are validated by `src/skyfall/draw.py` (blocking links via `strip_links`, secret-soliciting prompts via `asks_for_secret`, and `apple.logo` icons) and rate-limited before transmission by `DrawBudget`:
- `per_turn = 12` draw lines per model turn
- `per_window = 24` lines per `window_s = 10.0` seconds
- `max_kept = 8` persistent `keep` drawings (`clear`/`erase` and `draw.event` `cleared`/`dismissed` release slots)
- `answers_per_turn = 2` written answer cards per turn

The macOS overlay enforces corresponding client limits (`DrawLimits.maxOnScreen = 24`, `DrawLimits.maxKept = 8`, `draw_secure_field`, `draw_paused` in `SkyfallCore/Draw.swift` & `SkyfallClient/UI/DrawOverlay.swift`).

---

## 4. macOS Swift Client & DMG Pipeline

### Swift Package Targets (`app/Package.swift`)
- **`SkyfallCore`** (pure `Foundation` + `CryptoKit`): wire types (`Protocol.swift`), `MediaFrame`, `BrainLaunch`, `CapturePlan`, `Mapping`, `EventPlan`, `Safety` (`KillSwitch` / `InputArbiter`), `Draw`, `UpdateCheck`, `UpdateInstall`.
- **`SkyfallClient`**: links `ScreenCaptureKit`, `AVFoundation`, `ApplicationServices`, `AppKit`, `Carbon`, `CoreAudio`, `AudioToolbox`, `ServiceManagement`. Implements `ScreenCapturer`, `SecureFieldMask`, `AXNode`, `CGEventPoster`, `UserInputTap`, `KeychainStore`, `BrainProcess`, `Speech`, `DrawingStore`/`DrawMetrics`, and `ClientSession`.
- **`SkyfallApp`**: menu-bar UI (`LSUIElement = true`), onboarding, popover/floating command panel, Carbon global hotkeys, and `UpdateController`.
- **`skyfall-client`**: headless CLI binary (`doctor`, `connect`, `probe`, `update`).
- **`FixtureApp`**: deterministic test target used in offline E2E verification.

### Capture, Secure Field Masking, Input, and Keychain
- **Capture (`Capture.swift`, `SecureFieldMask.swift`):** `ScreenCapturer` uses `SCStream` (`maxFPS = 4`, `maxEdge = 1280`, `jpegQuality = 0.7`, `heartbeat = 1.0`). Before encoding any frame, `SecureFieldMask` probes the focused Accessibility element (system-wide in screen mode; bound PID in Private mode) and **fails closed** (holds the frame without sending) if Accessibility is denied (`noAccess`), the focused element cannot be checked (`focusedUnknown`), or a focused password field has unreadable bounds (`noBounds`). Other password fields are blacked out via a `0.5 s` throttled background scan.
- **Input Posting & Tap (`EventPoster.swift`, `InputTap.swift`):** `CGEventPoster` tags every injected event with `Skyfall.eventTag = 0x05C7_D1FE` in `kCGEventSourceUserData` (`OUR_TAG` in `src/skyfall/act/quartz.py` and `src/skyfall/_win32.py`). Drive mode posts to `.cghidEventTap`; Background mode prefers Accessibility (`AXNode` actions/value insertion) and falls back to `CGEvent.postToPid(pid)` with window ID fields (`91`, `92`). `UserInputTap` installs a listen-only `.cgSessionEventTap` ignoring `Skyfall.eventTag`; Esc twice within 1 s triggers `KillSwitch` (`computer.input.nack` scope `escape`), and physical mouse/key activity interrupts the busy agent.
- **Carbon Hotkeys (`app/Sources/SkyfallApp/main.swift`):** `Hotkey` registers push-to-talk, stop, and open global shortcuts via Carbon `RegisterEventHotKey` with signature `OSType(0x534B_464C)` (`'SKFL'`).
- **Keychain (`KeychainWrite.swift`):** `KeychainStore` stores provider API keys as generic passwords under service `ai.skyfall.app`. Keys are never returned to the UI or written to disk; `BrainProcess` reads only `BrainLaunch.brainKeyAccounts(...)` and injects them into the spawned brain's process environment.

### DMG Build & Verification Pipeline (`scripts/build_dmg.sh`, `scripts/dmg_brain.py`, `scripts/check_dmg.sh`)
1. `app/scripts/bundle.sh` compiles `SkyfallApp`, `FixtureApp`, and `skyfall-client` (`Swift 6`, `-swift-version 5` language mode), strips debug symbols (`strip -S`), and bundles `Skyfall.app` (`app/Resources/Skyfall-Info.plist`, `ai.skyfall.app`).
2. `dmg_brain.py stage` fetches and SHA-256 verifies the pinned `python-build-standalone` CPython runtime, installs exact hash-locked wheels from `scripts/brain-lock.txt` (including `local-stt`: `onnxruntime`, `onnx-asr`, `numpy`), installs `skyfall` offline (`--no-build-isolation --no-index`), removes `direct_url.json` / console scripts / unused stdlib (`tkinter`, `idlelib`, `test`, etc.), byte-compiles with `--invalidation-mode unchecked-hash -s ... -p /`, writes `Contents/Resources/brain/manifest.json`, and runs `smoke()` imports.
3. `dmg_brain.py sign` signs Mach-O libraries deepest-first, signs executables with `app/Resources/Brain.entitlements` (adding `disable-library-validation` only when ad-hoc signed), and signs `Skyfall.app` with `app/Resources/Skyfall.entitlements` (`app-sandbox = false`, `audio-input = true`, `automation.apple-events = true`).
4. `dmg_brain.py leaks` fails the build if the build root (`ROOT`) appears anywhere in the bundle or `$HOME` appears in Skyfall-built files (`own_files`).
5. `build_dmg.sh` builds an APFS `ULMO` DMG (`dist/Skyfall.dmg`), optionally notarizes/staples app and DMG via `xcrun notarytool`, and writes `dist/SHA256SUMS`.
6. `check_dmg.sh` mounts the DMG read-only and executes `Skyfall --self-test` under a minimal `PATH=/bin:/sbin` (no external Python/uv) verifying `fake:demo`, the disclosure gate, `bundled in Skyfall.app`, and dry-run completion.

---

## 5. Windows & Linux Rust Clients and Rust Brain Crates

Managed in [`clients/Cargo.toml`](clients/Cargo.toml) (`edition = "2024"`, `rust-version = "1.85"`, exact `=x.y.z` dependencies + `Cargo.lock` + `clients/deny.toml`):

### Shared Core (`skyfall-protocol`, `skyfall-client-core`)
- `skyfall-protocol` (`clients/protocol/`): defines `CLIENT_TO_BRAIN`, `BRAIN_TO_CLIENT`, `Mode`, `Envelope`, and `brain::ClientEvent` strict deserializers (`#[serde(deny_unknown_fields)]`).
- `skyfall-client-core` (`clients/core/`): provides `WsTransport` (loopback `tungstenite`), `media` (`>BdI` codec), `privacy::TargetBinding` (PID + process start time fail-closed binding), `safety::{KillSwitch, InputArbiter, check_mode, EVENT_TAG}` (`0x05C7_D1FE`), `lines`, `plan`, `session::Client`, `runner`, and OS-independent `fakes`.

### Windows Client (`skyfall-windows`), Qt Workspace (`src/skyfall/desktop/`), & MSI Packaging
- Bins: `skyfall-windows`, `skyfall-surface` (anonymous-pipe capture/UIA/Background child for the Qt workspace; never grants Drive), and `skyfall-fixture` (`clients/windows/`).
- Qt Workspace (`src/skyfall/desktop/`): `window.py` (floating bar + `Controls`, `History`, `Voice setup`, and `Privacy` tabs, `Select area`, and `Local OCR` / `Visual landmarks` / `Save check` toggles), `wire.py` (loopback `Hub` v1 protocol client with `SKYFALL_OWNER_TOKEN` mutual HMAC and `crop_frame_to_area`), `native.py` (`skyfall-surface` bridge + `Launch` + `focused_control` + `parse_firewall`), `overlay.py` (`Pill` non-stealing `Cancel / Now` confirmation + `Overlay` `WindowTransparentForInput` Guide annotations + `AreaPicker` drag selector), `store.py` (Windows Credential Manager + DPAPI-encrypted SQLite), `verify.py` (pre/post-action focus + element + cropped-region hash checkpoints), `teach.py` (single-app routine recorder), and `handsfree.py` (`VoicePipeline` partial-preview VAD + `LocalTranscription`).
- `win` backend (`windows` crate `=0.62.2`): initializes `DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2` and multithreaded COM (`win::init`), captures screens/windows via `Windows.Graphics.Capture` + D3D11 readback (`win::capture`), enforces `clients/core/src/firewall.rs` rules (`SKYFALL_NEVER_SHARE`, `SKYFALL_REDACT_RECTS`, `SKYFALL_SCAN_TEXT`) and omits/masks `IsPassword` UIA controls before JPEG encoding (`win::ax`, `uia`), executes via UIA patterns or window messages in Background mode (`background`) or `SendInput` tagged with `EVENT_TAG` in Drive mode (`win::input`, `keys`), and monitors Esc-twice/takeover via low-level hooks (`win::monitor`, `hooks`).
- Closed-loop post-action verification, grounding & hybrid routines: `DesktopClient` (`wire.py`) + `verify.py` capture pre/post checkpoints (`window`, `focus`, `rect`, `element`, `value` hash, 64x32 grayscale region hash) and halt remaining commands with `postcondition_failed` (`_uncertain_action` in `brain/loop.py` and `dispatch.py`) on no-op or focus drift. `Brain._replan_watch` also aborts stale streams on mid-turn foreground app, display, or resolution drift. Optional `local_ocr` (`grounding/ocr.py`) resolves quoted UI labels via live AX tables first and local OCR (Tesseract sparse+page fusion or Windows WinRT OCR) second with fail-closed zero/ambiguous checks; `use_landmarks` (`capture/landmarks.py`) stamps numbered Set-of-Mark badges onto already-masked frames; `goal_check` (`brain/goal_check.py`) holds `done` when unsaved indicators remain visible. `tasks/routines.py` + `server/routines.py` replay recorded steps at zero planner tokens via UIA/AX resolution, escalating only at a mismatched step (`locate` single-control selection or `routines.handoff` when a vision model key is configured).
- Packaging (`clients/windows/packaging/build-msi.ps1`, `Skyfall.wxs`, `skyfall-brain.cmd`, `scripts/build_windows.ps1`): bundles the pinned PSF-signed python.org embeddable `amd64` runtime (verifying Authenticode signer thumbprints against PSF and Microsoft VC++ runtime certificates), installs hash-locked wheels from `scripts/brain-lock-windows.txt` (including `PySide6-Essentials`, `sounddevice`, `onnx-asr`, `onnxruntime`, `pyreadline3`), and builds `dist/Skyfall-windows-x64.msi` (`make msi-windows`).

### Linux Client (`skyfall-linux`) & AppImage Packaging
- Bin: `skyfall-linux` (`clients/linux/`, optional `pipewire` feature).
- **X11 (`x11.rs` via `x11rb`):** root/Composite window capture (waiting for `Damage` paint events in Private mode), `_NET_WM_PID` + `/proc` start-time binding, XTest input, XInput2 raw event Esc-twice monitor.
- **Wayland (`portal_dbus.rs`, `pw.rs` via `zbus` + `pipewire`):** ScreenCast portal + PipeWire frames, RemoteDesktop portal input, GlobalShortcuts portal stop shortcut.
- **Accessibility (`atspi.rs`, `atspi_dbus.rs`, `ax.rs`):** AT-SPI over D-Bus restricted to the bound PID (`Action`, `EditableText`, `Component.GrabFocus`), skipping password fields. Pure-Rust `jpeg-encoder` encodes frames (`pixels.rs`).
- Packaging (`clients/linux/packaging/build-appimage.sh`, `AppRun`, `skyfall.desktop`): builds `Skyfall-x86_64.AppImage` bundling the Python brain (`sys.argv[0] = "skyfall-brain"`).

### Rust Brain Crates (`clients/brain/`)
Incremental port of Python brain safety and line parsing, tested for exact output parity against Python-generated fixtures:
- `skyfall-pycompat` (`clients/brain/pycompat/`): Python `str`/`re` Unicode class tables (`pyclass.rs`) and regex translator (`pattern.rs`, `re.rs`) targeting `fancy-regex` + `regex`.
- `skyfall-gate` (`clients/brain/gate/`): ports `DENY_TEXT`, `WINDOWS_DENY_TEXT`, `starts_skyfall_agent`, combo rules, and `Rules` evaluation (`clients/brain/gate/tests/parity.rs` + `backtracking.rs` timing guard).
- `skyfall-lines` (`clients/brain/lines/`): ports `LineParser`, command grammar, `draw` lines, element refs, key parsing, and grid mapping (`clients/brain/lines/tests/parity.rs`, `act_parity.rs`).

---

## 6. Audio (STT/TTS), MCP Server, and Self-Updater

### Audio Pipeline (STT & TTS)
- **VAD & Utterance Gating (`src/skyfall/audio/`):** `EnergyVAD` (`vad.py`) tracks an adaptive noise floor (`noise_db`), opens speech after `start_ms = 90`, closes after `hangover_ms = 500` or steady-noise `noise_escape_ms = 750`, and caps at `max_utterance_s = 20.0`. `VoicePipeline` (`voice.py`) triggers early `on_intent` callbacks on partial transcripts once `addressed_to_agent` and `intent_complete` reach `act_threshold = 0.7`. `utterance.py` filters silence below `SILENCE_DBFS = -55.0` (`heard_speech`), strips non-speech tags (`clean_transcript`), and intercepts whole-utterance stop words (`is_stop`).
- **Speech-to-Text (`stt.py`, `local_speech.py`):** supports cloud `openai:<model>` (`gpt-4o-mini-transcribe`), `groq:`, `gemini:`, `deepseek:asr`, `openai-compatible:`, loopback-only `whisper-local` (redirects and proxies refused), and offline ONNX Runtime via `onnx-asr` (`LocalTranscription`) for `parakeet:v3`, `canary:180m-flash`, `whisper:small`, and `whisper:turbo`, each pinned by Hugging Face commit revision, byte size, and SHA-256.
- **Text-to-Speech (`app/Sources/SkyfallClient/Speech.swift`):** off by default (`SpeechSettings.enabled = false`). When enabled, `Speech.make` defaults to on-device `SystemSpeech` (`AVSpeechSynthesizer`) or optionally streams 24 kHz PCM16 via `OpenAISpeech` (`gpt-4o-mini-tts`, `chunkBytes = 4_800`) to `VoicePlayer`, falling back to `SystemSpeech` without an OpenAI key. Live sessions receive audio directly over binary `MediaFrame.Kind.voice` (`0x03`).

### MCP Server (`src/skyfall/mcp/__init__.py`)
`skyfall mcp` runs `FastMCP("skyfall")` over stdio, or `LocalHTTP` on `127.0.0.1` (`--http`) with constant-time Bearer middleware enforcing `SKYFALL_MCP_TOKEN` (`>= 32` printable ASCII chars, no spaces). `Bridge.call()` forwards JSON line commands to a running `Session` over the local control socket (falling back to an isolated `dry-run` `Session` when no app is connected). Exposed tools (9):
- `skyfall_observe`, `skyfall_run_task`, `skyfall_task_status`, `skyfall_tasks`, `skyfall_act`, `skyfall_point`, `skyfall_decide`, `skyfall_stop`, `skyfall_set_mode`.

### Self-Updater (`src/skyfall/update.py`, `UpdateCheck.swift`, `UpdateInstall.swift`, `UpdateController.swift`)
1. **Network & Cryptographic Trust (`update.py`):** queries only `GITHUB_HOSTS` over HTTPS (`User-Agent: Skyfall-update-check`, no cookies/auth, `TIMEOUT = 10.0`, `MAX_REDIRECTS = 5`, plus loopback-only test override via `SKYFALL_UPDATE_TEST_FEED`). Picks the newest non-draft, non-prerelease `vX.Y.Z` tag strictly newer than current (`parse_version`, no downgrades). Fetches `skyfall-update.json` and `skyfall-update.json.sig` and verifies an Ed25519 signature against `src/skyfall/update_keys.json` (`load_keys`; disabled with `status: "no_key"` when `keys` is empty). Streams the platform asset under `MAX_ASSET_BYTES` and `asset.size`, verifying exact SHA-256 before renaming from `.part`.
2. **macOS Staging, Signature Trust, Swap & Rollback (`UpdateInstall.swift`, `UpdateController.swift`):** mounts the DMG read-only (`Hdiutil`), refuses symlinked app bundles (`attributesOfItem`), copies to `.Skyfall-update.app`, checks matching `CFBundleIdentifier` and SemVer, and evaluates `UpdateInstall.trust`: Developer ID builds enforce `SecStaticCodeCheckValidity` against `developerIDRequirement(team:)` matching both running app and manifest `team_id`; ad-hoc builds rely on verified running signature + Ed25519 manifest + SHA-256. Replaces the bundle atomically via `FileManager.replaceItemAt`, keeping `~/Library/Application Support/Skyfall/Skyfall-previous.app` and `update-state.json`. If the updated build's brain fails `UpdateInstall.failuresBeforeRollback` (`2`) consecutive times, `UpdateInstaller` offers one-click rollback to `Skyfall-previous.app`.
