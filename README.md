<h1 align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/skyfall-logo-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="assets/skyfall-logo-light.png">
    <img src="assets/skyfall-logo-light.png" alt="Skyfall" width="320">
  </picture>
</h1>

<p align="center">
  <a href="https://github.com/rushmanthnalluri/sky-fall/actions/workflows/ci.yml"><img src="https://github.com/rushmanthnalluri/sky-fall/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue" alt="License: MIT"></a>
  <img src="https://img.shields.io/badge/Windows-desktop-2756cf" alt="Windows desktop">
  <img src="https://img.shields.io/badge/macOS-14%2B-black?logo=apple" alt="macOS 14 or later">
  <img src="https://img.shields.io/badge/Linux-X11%20%2F%20Wayland%20preview-4c566a" alt="Linux X11 and Wayland preview">
</p>

<p align="center"><b>Speak a task. See the plan.</b></p>

Skyfall turns spoken or typed requests into desktop actions across **Windows**, **macOS**, and **Linux**. Every OS client stays strictly separated from the Python brain over an authenticated local protocol ([`protocol/skyfall-protocol.v1.json`](protocol/skyfall-protocol.v1.json)), passing every action through a fail-closed safety gate (`Preview` / `Dry-run` by default, `Esc` twice within 1 s to release keys and stop, and explicit approval before sending, deleting, paying, or entering credentials).

Start with [Windows](#windows-desktop), [macOS](#macos), or [Linux](#linux).

<p align="center">
  <img src="docs/assets/command-bar.png" width="542" alt="Skyfall floating command bar on Windows showing Preview mode, Gemini selector, dictation toggle, and submit button.">
  <img src="docs/assets/listening.png" width="130" alt="Skyfall listening status orb with Stop button.">
</p>

## Install

Build from source or build platform installers from this repository (see [Build installers from source](#build-installers-from-source)). No signed releases are published on the Releases page yet.

### Windows desktop

Requires Windows 10/11 and Python 3.12 or 3.13. In PowerShell:

```powershell
git clone https://github.com/rushmanthnalluri/sky-fall
Set-Location sky-fall
py -3.12 -m venv .venv
.\.venv\Scripts\python -m pip install -e ".[desktop,voice,local-stt]"
.\.venv\Scripts\python -m skyfall desktop
```

After setup, double-click **`Skyfall.cmd`** to launch the floating bar (or install `.[desktop]` for text-only mode).

The Windows desktop requires a matching build of `skyfall-surface.exe` to share a real display. Older helpers cannot provide full-screen password masking. The offline demo works without this helper.

- **Floating bar & shortcuts:** Toggle visibility from anywhere with **Ctrl+Space** (fallback **Ctrl+Alt+Space**), or click the tray icon. Click the blue orb or mode chip to open **Controls**, **History**, **Voice setup**, and **Privacy**.
- **Dictation & Voice Drive:** Press **Ctrl+D** or **Ctrl+M** to dictate a local draft (**Esc** discards; dictation never types into another app). Click **Voice Drive** or press **Ctrl+Shift+D** for hands-free spoken tasks with **Listening** / **Stop** controls; Voice Drive ends on `"stop"`, clicking **Stop**, **Ctrl+Space**, **Esc twice**, 1 minute of silence, or 10 minutes total.
  In **Voice setup**, choose a recognition language or **Auto detect**. The desktop defaults to English when no language is configured. It prefers Whisper Turbo when installed. The Windows workspace remembers your model and language selections locally and skips a saved model if it has been removed. Whisper Small uses less memory. Wait for **Listening** before speaking. For unusual names, use the mic to edit the transcript first.
  Windows desktop Drive opens supported apps and websites directly. With the local safety model, a standalone launch uses no screenshot and accepts only one open command. Try “Open YouTube”, “Launch Calculator”, or “Play Here Comes the Sun on YouTube”. For explicit song requests, Windows Drive sends the query to YouTube, checks public video results for a matching official artist channel and opens the watch link through the normal action gate. If no match is available, it opens search results and asks for the song and artist. Reply with a title and artist such as “Hello by Adele” or say “no” to clear the question. Browser autoplay settings can affect playback. An issued URL means playback is unverified.
  During a task say **pause** to discard the current plan. Say **change task to find maps** to replace the request, then **resume** to plan from a fresh screen. If input has already started, Skyfall requires a replacement request before resuming. Recognition takes time, so use **Esc twice** for an immediate stop.
- **Review clicks** in Controls requests a second location from the same vision provider. The request includes the task and masked image without numbered badges or proposed coordinates. Disagreement, invalid output or timeout stops execution. This option adds latency and may cost another model call. It applies to planner pixel clicks, including double clicks. Local label commands and UI Automation actions use their own checks.
- **Save check** is enabled by default. English and Chinese unsaved indicators from accessibility text or optional local OCR block completion. Absence of an indicator does not prove a file was written.
- **Record routine** in History captures clicks in one selected Windows app for up to 60 seconds and 40 steps. Click each named field before typing. Search fields and supported public labels (City, Country, Category, Product, Project, Filter, Keyword, Keywords, Destination, Origin, Department, Subject, Title) become separate prompts at replay. Use only public phrases of up to 96 characters each. The combined request is limited to 512 characters. The template stores placeholders and control metadata. Avoid secrets in labels and routine names.
- Choose **Preview** or **Background**, then **Replay**. Desktop replay uses local UI Automation and the local safety checker, with no model key required. Missing or ambiguous controls stop the run. A changed label on a unique automation ID needs approval before input. Background replay reads typed values back before continuing. A button press alone does not prove the external outcome. The selected app itself may still use the network.
- **Demo & providers:** Pick **Try demo** for an offline sample screen (no mic, no desktop capture). Switch to **Use my own task** under **Controls** to select a provider (`openai:`, `anthropic:`, `gemini:`, `openrouter:`, `deepseek:`, `ollama:`, `lmstudio:`, `vllm:`, `openai-compatible:`), decider, and display or app target. API keys saved in Controls stay in **Windows Credential Manager**.
- **All four modes:**
  - **Preview:** Plans actions on your selected display or app without posting input.
  - **Background:** Acts inside one chosen app via UI Automation (`Invoke`, `Value`, `Toggle`, `SelectionItem`, `SetFocus`) without moving your pointer.
  - **Drive:** Types and clicks like a person (`15 ms/char` paced `SendInput`, 1,000-character limit per line, per-character modifier/takeover/foreground guards, floating `Cancel` / `Now` confirmation pill with exact `(HWND, PID)` focus restoration, and instant `Esc` twice stop). Elevated windows remain protected by Windows UIPI.
  - **Guide:** Draws click-through screen annotations (`box`, `circle`, `ellipse`, `arrow`, `step`, `label`, `point`) and markdown `answer` cards via a transparent overlay without acting.
- **Single-app capture, Privacy Firewall & DPAPI routines:** Under **Share**, pick **Entire display** or a single running app powered by `skyfall-surface.exe` (`Windows.Graphics.Capture` + `IsPassword` UI Automation blackout before JPEG encoding). Use **Select area** to restrict full-screen sharing and clicks to a dragged screen rectangle (`Esc` cancels), and toggle **Local OCR labels**, **Visual landmarks**, or **Save check** in **Controls**. On full-display capture, an incomplete accessibility scan blacks out all visible windows of the affected process. Single-app capture still stops on inspection failure. Under **Privacy**, configure **never-share apps**, **pinned redact regions**, and **local secret-pattern masking** (`sk-`, `ghp_`, `AIza`, `bearer`, card numbers). Under **History**, use **Record routine** to teach deterministic workflows replayed offline via UI Automation (DPAPI-encrypted in `~/.skyfall/workspace.sqlite`).

See [SECURITY.md](SECURITY.md), [clients/windows/README.md](clients/windows/README.md), and [docs/SMOKE_CHECKLIST.md](docs/SMOKE_CHECKLIST.md).

### macOS

Requires Apple silicon on macOS 14 or later, Xcode Command Line Tools (`xcode-select --install`), and Python 3.12 or 3.13 or [uv](https://docs.astral.sh/uv/):

```bash
git clone https://github.com/rushmanthnalluri/sky-fall
cd sky-fall
make app
open app/build/Skyfall.app
```

- **Menu-bar app & floating bar (`app/`):** Click the menu-bar icon to open the command bar, or hold push-to-talk (**⌃Space**, or **⌃⇧Space** with multiple keyboard layouts; **⌘D** inside the bar). Use `make app-stable` to reuse a local self-signed identity across rebuilds (`app/scripts/local-identity.sh`).
- **Four modes & safety:** `Dry-run`, `Background` (Accessibility element actions or `CGEvent.postToPid`), `Drive` (explicit opt-in in Settings, `Cancel / Now` pill), and `Guide` (companion annotations, never acts). **Esc twice** within 1 second stops everything.
- **Secure field masking (`SecureFieldMask`):** Holds frames fail-closed when Accessibility is missing or focus is unknown, and scans/blacks out password fields in native apps and Chromium/Chrome web content before JPEG encoding. Keys stay in the macOS login Keychain; logs write to `~/Library/Logs/Skyfall/brain.log`.
- **Headless CLI & offline tests:**

```bash
app/build/skyfall-client doctor
app/build/skyfall-client connect --brain ws://127.0.0.1:8765 --mode background --target-app FixtureApp
cd app && ./scripts/test.sh
```

> Note: macOS Swift builds, `FixtureApp` runs, and DMG packaging are verified on macOS CI runners. See [AUDIT.md](AUDIT.md).

### Linux

Skyfall includes a native Rust client (`skyfall-linux` in `clients/linux/`) supporting **X11** (`x11rb`: RandR, Composite + Damage paint checks, `_NET_WM_PID` + `/proc` binding, XTest, XInput2 raw `Esc` twice), **Wayland portals** (`ScreenCast`, `RemoteDesktop`, `GlobalShortcuts`, optional `--features pipewire`), and **AT-SPI** (`Background` actions via `Action`, `EditableText`, `Component.GrabFocus`, skipping password fields).

```bash
git clone https://github.com/rushmanthnalluri/sky-fall
cd sky-fall
python3 -m venv .venv
.venv/bin/python -m pip install -e .
.venv/bin/python -m skyfall serve --provider fake:demo --decider local
```

In a second terminal (simulated backend smoke test):

```bash
cargo run --locked --manifest-path clients/Cargo.toml -p skyfall-linux -- --fake --text "show me a dry run"
```

Headless clients support `dry-run` (default), `background`, and `guide` modes and refuse `drive`. Full X11/Wayland backend details and hardware test limits are documented in [clients/README.md#linux-client](clients/README.md#linux-client).

### Build installers from source

- **Windows MSI:** `make msi-windows` (or `.\scripts\build_windows.ps1`) packages the Qt workspace, `skyfall-windows.exe`, `skyfall-surface.exe`, hash-locked wheels (`scripts/brain-lock-windows.txt`), local-stt dependencies, and signed embeddable Python into `dist/Skyfall-windows-x64.msi`.
- **macOS DMG:** `make dmg` (verified via `make dmg-check`) builds `dist/Skyfall.dmg` for Apple silicon.
- **Linux AppImage:** `make appimage-linux` builds `dist/Skyfall-linux-x86_64.AppImage`.

See [docs/SMOKE_CHECKLIST.md](docs/SMOKE_CHECKLIST.md) for pre-release hardware checks.

## How it works

```mermaid
flowchart LR
    S[Screen stream<br/>change-gated, privacy-filtered] --> P
    V[Voice<br/>partial transcripts] --> D
    D{Decision model<br/>for me? done? risky?} --> P
    P[Planner model<br/>one command per line] -->|each line as it is written| G
    D --> G
    G[Safety gate + verifier<br/>rules, risk, checkpoints] --> E[OS client<br/>WGC/UIA, AX/Quartz, X11/Wayland]
    E --> M[Your desktop<br/>Windows / macOS / Linux]
    M -->|fresh frames| S
    U[You: Esc twice,<br/>mouse or keyboard] -.->|stop or pause| E
```

Every action flows from the brain over `ws://127.0.0.1:8765/v1/session` (authenticated with mutual owner HMAC when launched by a desktop workspace). On Windows, **closed-loop post-action verification** compares pre- and post-action focus, element text hashes, and cropped region pixels around mutating commands, stopping remaining streamed commands (`postcondition_failed`) if an action had no effect or focus drifted.

## Features

- **Cross-platform native workspaces & clients.** Rich Qt workspace on **Windows** (`Preview`, `Background`, `Drive`, `Guide`, `Privacy`, `History`, `Voice setup`), native SwiftUI menu-bar app on **macOS**, and Rust X11/Wayland/AT-SPI client on **Linux** over one strict schema ([`protocol/skyfall-protocol.v1.json`](protocol/skyfall-protocol.v1.json)).
- **Client-side Privacy Firewall & password blackout.** Never-share app blocks, pinned redaction rectangles, and local sensitive-pattern masking (`sk-`, `ghp_`, `AIza`, `bearer`, card numbers) filter frames and accessibility trees locally before JPEG encoding—alongside `IsPassword` blackout on Windows (`skyfall-surface.exe`), `SecureFieldMask` (including Chromium web views) on macOS, and AT-SPI password skipping on Linux.
- **Closed-loop verification & self-healing.** Checks target focus, element state, and local pixel changes after `click`, `type`, `press`, `el_press`, and `el_type`, halting remaining queued commands on unexpected drift.
- **Teach-by-demonstration routines (Windows).** The desktop Replay button stops on unresolved steps. Other protocol clients without the local replay capability may still hand off to a configured planner.
- **Any model, any decider.** One `vendor:model` string selects OpenAI, Anthropic, Gemini, OpenRouter, DeepSeek, Ollama, LM Studio, vLLM, any OpenAI-compatible server, or your ChatGPT plan via Codex CLI (macOS/Linux).
- **On-device speech & instant commands.** Built-in ONNX Runtime speech models (`parakeet:v3`, `canary:180m-flash`, `whisper:small`, `whisper:turbo`) plus loopback-only `whisper-local`. Common actions (`scroll`, `next tab`, `zoom in/out`, `open`, `again`) execute locally in ~1 ms without a model call.
- **Live mode (preview) & MCP server.** Realtime multimodal streaming (`gemini-live:`, `openai-realtime:`) and local stdio/bearer-HTTP MCP server (`skyfall mcp`) exposing screen observation, planning, decisions, and gated actuation to external coding agents.
- **Six clocks & deterministic safety parity.** `skyfall replay` and `skyfall bench` break down observation, transport, inference, dispatch, app response, and feedback timing. Shared rule and grammar fixtures keep Python and Rust crates (`clients/brain/{pycompat,gate,lines}`) byte-for-byte aligned.

## Command line

Activate your virtual environment and verify your setup:

**Windows (PowerShell):**

```powershell
.\.venv\Scripts\Activate.ps1
skyfall doctor
skyfall run --dry-run --text "search for Jev in the browser" --provider gemini:gemini-3.1-flash-lite
```

**macOS / Linux (Bash):**

```bash
source .venv/bin/activate
skyfall doctor                        # macOS also checks Screen Recording, Accessibility & Input Monitoring
skyfall run --dry-run --text "search for Jev in the browser" \
  --provider openrouter:anthropic/claude-haiku-5.5 --decider openai:gpt-6-luna
```

Dry-run prints the planned commands without injecting OS input. Pass `--live` to authorize execution (confirm first; **Esc twice** within 1 second releases held keys and stops; touching mouse or keyboard pauses the agent):

```bash
skyfall run --live --text "search for Jev in the browser" \
  --provider openrouter:anthropic/claude-haiku-5.5 --decider openai:gpt-6-luna
skyfall run --voice --provider gemini:gemini-3.1-flash-lite
skyfall run --voice-file hello.wav --provider gemini:gemini-3.1-flash-lite
skyfall replay runs/                  # timing table of the last run
```

To test provider keys with a short text request, run `skyfall doctor --ping` (or `--ping-spec gemini:YOUR_MODEL_ID`).

### Voice that stays on this computer

Two local options keep audio off the network (both block Live mode while active, since Live streams audio to a remote realtime endpoint):

1. **Built-in on-device models (`onnx-asr`):**

   ```bash
   skyfall speech-model install parakeet:v3    # or whisper:small, canary:180m-flash, whisper:turbo
   skyfall serve --stt parakeet:v3
   ```

   Files download from Hugging Face pinned by revision, byte size, and SHA-256. On Windows you can install and select them directly under **Voice setup** in the floating bar.

2. **Loopback `whisper.cpp` server (`--stt whisper-local`):**
   Skyfall sends audio only to literal loopback (`127.0.0.1` or `::1`), rejects redirects, ignores proxies, and sends no API key. Start `whisper-server` (tested with `whisper.cpp` v1.9.5) on port `8178` (or set `SKYFALL_WHISPER_LOCAL_BASE_URL=http://127.0.0.1:PORT/v1`):

   ```bash
   git clone --depth 1 --branch v1.9.5 https://github.com/ggml-org/whisper.cpp
   cmake -S whisper.cpp -B whisper.cpp/build -DCMAKE_BUILD_TYPE=Release -DWHISPER_BUILD_SERVER=ON -DWHISPER_SDL2=OFF -DWHISPER_CURL=OFF
   cmake --build whisper.cpp/build -j 8 --target whisper-server
   curl -L --fail -o whisper.cpp/models/ggml-base.bin \
     https://huggingface.co/ggerganov/whisper.cpp/resolve/5359861c739e955e79d9a303bcbc70fb988958b1/ggml-base.bin
   whisper.cpp/build/bin/whisper-server --host 127.0.0.1 --port 8178 \
     --inference-path /v1/audio/transcriptions -l auto -m whisper.cpp/models/ggml-base.bin
   skyfall doctor --stt whisper-local --stt-language es
   ```

Per-app notes (`~/.skyfall/app-notes.json`) let you attach instructions sent only while a specific target app is active:

```bash
skyfall notes add Mail "Sign emails with 'Best, Sam'"
skyfall notes                           # list notes
skyfall notes remove Mail               # or: skyfall notes clear
```

## Live mode (preview)

The app server supports `skyfall serve --local-ocr --landmarks --goal-check --review-clicks`. Each flag also has a `--no-` form. With `skyfall run`, local OCR checks save status. Quoted-label commands are handled by app sessions. OCR, numbered landmarks and click review are opt-in. With Review clicks enabled, enter a separate vision provider and model in Controls or pass `--review-provider ollama:gemma3:4b` alongside `--review-clicks`. The reviewer receives the task and unmarked frame. Leaving it blank uses the planner again. Disagreement or a failed review blocks the click.

Live mode connects a realtime multimodal model (`gemini-live:<model>` default, `openai-realtime:<model>`, or offline `fake:fixture`; `qwen:<model>` is CLI-only/experimental) that hears audio continuously and watches changed frames (~1/s while speaking):

- **Tools & guardrails:** `act` (bounded line count, cancelled on denial), `find` (AX/UIA tree first, then grounding), `check`, `say`, and `task`, with a bounded 2 s reply timeout on `Stop`.
- **Single-app isolation:** When capturing one app, accessibility lookups read that app only and non-target pixels are masked out; password fields remain excluded/blacked out.

## Use it from other agents (MCP)

`skyfall mcp` serves MCP over stdio, or HTTP on loopback when `SKYFALL_MCP_TOKEN` (`openssl rand -hex 32`) is set (`skyfall mcp --http 127.0.0.1:8766`, Bearer token required).

```bash
claude mcp add skyfall -- skyfall mcp
```

Codex (`~/.codex/config.toml`) and Cursor (`.cursor/mcp.json`):

```toml
[mcp_servers.skyfall]
command = "skyfall"
args = ["mcp"]
```

```json
{ "mcpServers": { "skyfall": { "command": "skyfall", "args": ["mcp"] } } }
```

Exposed tools: `skyfall_observe`, `skyfall_run_task`, `skyfall_task_status`, `skyfall_tasks`, `skyfall_act`, `skyfall_decide`, `skyfall_point`, `skyfall_stop`, `skyfall_set_mode`. Start `skyfall serve` with your desktop client attached so MCP shares the live client session; without a client, `skyfall mcp` runs isolated `dry-run` only.

## Use any model

| Provider string | Backend |
|---|---|
| `openai:<model>` | OpenAI Responses API, streamed |
| `openai-realtime:<model>` | OpenAI Realtime over WebSocket |
| `anthropic:<model>` | Anthropic Messages API, streamed |
| `gemini:<model>` | Google Gemini, streamed |
| `gemini-live:<model>` | Gemini Live API (audio + frames) |
| `gemini-duplex:gemini-live-duplex-1` | Full-duplex Live backend for clients supporting live audio. Windows Voice Drive uses local speech recognition. |
| `gemini-computer-use:<model>` | Gemini Computer Use |
| `openrouter:<model id>` | OpenRouter, e.g. `openrouter:anthropic/claude-haiku-5.5` |
| `deepseek:<model>` | DeepSeek Chat Completions (`deepseek-v4-pro` is text-only) |
| `ollama:<model>`, `lmstudio:<model>`, `vllm:<model>`, `openai-compatible:<model>` | Local or self-hosted endpoints |
| `chatgpt:` / `chatgpt:<model>` | Codex CLI plan integration (macOS/Linux; locked down without shell/web/MCP; disabled on Windows due to POSIX ownership checks) |

**Decision backends (`--decider`):** `openai:gpt-6-luna`, `structured:<provider>`, `jev` / `jev:openrouter:typesafe/jev-1.14`, `nemotron` (local vLLM/SGLang via `SKYFALL_NEMOTRON_BASE_URL`, text-only fallback to offline floor on invalid reply), or `local` (offline heuristic).

**Local speech models (`--stt`):**

| Model | Download | Notes |
|---|---|---|
| `parakeet:v3` | 670 MB | Recommended; 25 European languages |
| `canary:180m-flash` | 580 MB | English, French, German, or Spanish (`stt_language`) |
| `whisper:small` | 250 MB | 99 languages; lighter footprint |
| `whisper:turbo` | 1.1 GB | 99 languages; heavier CPU/GPU load |

Remove downloaded models anytime with `skyfall speech-model remove <model>`. Provider keys are read from environment variables (`.env.example`), Windows Credential Manager, or macOS Keychain and scrubbed from errors/logs.

**Optional pointer lane:** With `SKYFALL_POINTER=dexter` and `SKYFALL_DEXTER_URL=ws://...`, `point "Click \"Apply\""` delegates targeting on scoped app frames to a [Dexter-1](https://github.com/Steelman-Labs/dexter) server (requires `wss://` or SSH tunnel remotely unless `SKYFALL_DEXTER_ALLOW_CLEARTEXT=1`).

## Why it feels fast

- **Continuous screen stream:** Frames flow as pixels change instead of synchronous screenshot-per-turn stalls. On Windows 11 (`skyfall bench capture --display 1 -n 50`), `1280x720` MSS capture measured `47.3 ms` grab median and `2.7 ms` JPEG q70 encode (`72 KB`).
- **Line-by-line streaming dispatch & safety overlap:** Action lines start executing and pass safety checks as soon as each newline streams in.
- **Typed decision models & zero-token fast paths:** Quick yes/no checks use specialized decision backends, common commands run offline via `instant.py`, and recorded Windows routines replay directly via UIA.

See [BENCHMARKS.md](BENCHMARKS.md) for offline reproducible end-of-speech latency measurements (`make bench-speed`).

## Skyfall compared

| | Skyfall | OpenAI Skydive | HeyClicky |
|---|---|---|---|
| Open source | Yes, MIT | No | No (archived snapshot only) |
| Models | Any (OpenAI, Anthropic, Gemini, OpenRouter, DeepSeek, local/self-hosted) | OpenAI only | Vendor-selected |
| Platforms | **Windows desktop**, **macOS**, and **Linux** (X11/Wayland preview) | macOS | macOS and Windows |
| Price | Free; you pay your own model usage | ChatGPT Pro (from $100/mo) | Free tier, $20 and $100 plans |

*Comparison details as of December 2026.*

## Command grammar

```text
move X Y            click X Y [left|right|middle] [xN]     double X Y
drag X1 Y1 X2 Y2    scroll X Y DX DY                        type "text"
press KEY[+KEY]     hold KEY | release KEY                  wait MS
hold mouse [left|right|middle] | release mouse
inspect X Y W H     say "short spoken reply"                done "summary"
task add "..." | task activate ID | task done ID | note "..."
point "Click the \"Apply\" button"                          (pointer lane, optional)
press #N            type #N "text"      focus #N            (accessibility element N)
open "Notepad"      open "Safari"       open "Downloads"    (app or folder)
open "https://example.com"   open "mailto:hello@example.com"
point X Y ["label"] | point #N ["label"]                    (Guide mode: show, never act)
box/highlight/circle/ellipse/arrow/step/label/card/answer   (Guide annotations)
erase [@ID | X Y W H] | clear
```

**Instant local commands (no model call):**

| Say or type | Runs |
|---|---|
| `scroll up / down [N]`, `scroll down a bit` | `scroll` at pointer or screen center |
| `next tab`, `previous tab` | `press control+tab`, `press control+shift+tab` |
| `zoom in`, `zoom out` | `press ctrl+=` / `ctrl+-` (Windows/Linux) or `cmd+=` / `cmd+-` (macOS) |
| `scroll to top`, `scroll to bottom` | Jump to top or bottom (`control+home/end` or `cmd+up/down`) |
| `find`, `reload`, `new tab`, `reopen closed tab`, `undo`, `go back/forward` | Browser/editor shortcuts (`ctrl+...` on Win/Linux, `cmd+...` on macOS) |
| `select all`, `make bold/italic/underline`, `clear marks` | Editor selection/formatting chords or clear screen annotations |
| `click\|circle\|highlight\|mark "<label>"`, `find "<label>" then type "<text>"` | Zero-token AX first, then local OCR (`local_ocr = true`; fails closed on 0 or >1 matches) |
| `press ctrl+t`, `press return` | `press ...` |
| `click`, `double click`, `right click` | Click at pointer |
| `type hello`, `open Notepad`, `open example.com` | Quoted text or verified app / normalized HTTPS URL through `SafetyGate` |
| `Open Notepad and type Hello` (Windows) | Opens Notepad, starts a fresh blank tab, verifies empty editor, then types |
| `again`, `a little more` | Repeats the last scroll (or half of it) within 15 seconds |
| Trailing `never mind`, `scratch that`, `cancel that`, `forget it`, `wait no` | Cancels withdrawn utterances before running any command or calling a model |

## What leaves your computer

First-run disclosure confirms your active endpoint before any frame or audio is shared, and the workspace / menu bar continuously shows where frames go (`Entire display` vs single app, model provider, router).

| Scope | Whole screen | Single-app capture (`Share` / `Private`) |
|---|---|---|
| Screen frames | Selected display minus any Privacy Firewall regions (`REDACT_RECTS`, `IsPassword`, `SecureFieldMask`) | Target app's windows only (others black/excluded) |
| Voice | Dictation stays on-device when using `onnx-asr` or `whisper-local`; push-to-talk / Voice Drive sends only when cloud STT is selected | Same |
| Accessibility text | Foreground/active target metadata; password fields and masked secret text excluded | Bound target process only; passwords excluded |

Everything stays on your machine when using a local vision server (`ollama:`, `lmstudio:`, `vllm:`), local decider (`local` / `nemotron`), and local STT (`parakeet:v3`, `whisper:small`, `whisper-local`).

## Safety

- **Safe defaults:** CLI starts in `--dry-run`; Windows workspace defaults to `Preview`; headless Rust clients enforce `dry-run` and refuse `drive`.
- **Confirmation before irreversible actions:** Sending messages/emails, deleting files, payments, closing/system shortcuts, and entering credentials always prompt (`Cancel` / `Now` floating pill or terminal prompt) with target window focus checks.
- **Immediate kill switch & takeover stop:** Pressing **Esc twice** within 1 second releases held keys/buttons and halts execution; physical mouse or keyboard input interrupts `Drive` / `Dry-run`.
- **Masking limits.** Native clients rely on accessibility data supplied by apps. Custom-drawn fields, images and unsupported controls can hide sensitive text from detection. Use pinned masks or exclude sensitive apps. The standalone Python capture path does not provide the Windows native helper’s guarantees.
- **Local-only telemetry & IPC:** Timing logs write locally to `runs/`; desktop history and routines encrypt via DPAPI (`~/.skyfall/workspace.sqlite`) on Windows; MCP HTTP binds only to `127.0.0.1` with a bearer token.

Report security issues privately; see [SECURITY.md](SECURITY.md).

## FAQ

**Do I need an API key?**
No. **Try demo** / `fake:demo` runs offline on synthetic screens, and local Ollama / LM Studio / vLLM endpoints run without cloud keys.

**Where are my API keys stored?**
In **Windows Credential Manager** (Windows workspace), **login Keychain** (macOS app), or your **process environment variables** (CLI / headless clients). Keys are never logged or saved to plaintext config files.

**Will Skyfall move my mouse unexpectedly?**
Only in **Drive** mode, which requires explicit selection/consent and yields immediately when you touch the mouse/keyboard or press **Esc twice**. `Preview`/`Dry-run` and `Guide` never post input, and `Background` uses UI Automation / Accessibility without moving your pointer.

**Why does `chatgpt:` not appear on Windows?**
Codex CLI provider checks rely on POSIX file ownership verification and are restricted to macOS and Linux (`src/skyfall/providers/chatgpt.py`).

<a id="intel-mac"></a>**Are Intel Macs supported?**
No. The Skyfall macOS installer (`Skyfall-macOS.dmg`) targets Apple silicon. Intel Macs are untested and may require building `cryptography` from source with Rust and OpenSSL 3.

## Contributing

Automated tests run offline with simulated capture/input (`make test` on macOS, `pytest` + `scripts/ci/gate.py` cross-platform, and `cargo test` in `clients/`). Real hardware checks (Windows WGC + UIA, macOS ScreenCaptureKit + SwiftUI, Linux X11/Wayland) are documented in [CONTRIBUTING.md](CONTRIBUTING.md), [docs/SMOKE_CHECKLIST.md](docs/SMOKE_CHECKLIST.md), and [AUDIT.md](AUDIT.md).

## License

MIT. See [LICENSE](LICENSE). The optional pointer lane integrates with Apache-2.0 [Dexter-1](https://github.com/Steelman-Labs/dexter) (not bundled).
