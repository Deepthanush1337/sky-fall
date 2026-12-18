"""Explicitly scoped sessions for the Windows v1 desktop client."""

from __future__ import annotations

import asyncio
import sys
import threading
from collections.abc import Callable
from dataclasses import replace
from urllib.parse import urlsplit

from .. import cli
from ..audio import local_speech
from ..config import Config, split_spec
from ..redact import redact
from ..safety import KillSwitch, egress
from ..types import DisplayGeometry

DEMO = "fake:demo"
VOICE_MODEL = "whisper:small"
MODELS = {
    "Offline demo": DEMO,
    "Ollama": "ollama:gemma3:4b",
    "LM Studio": "lmstudio:local-model",
    "vLLM": "vllm:local-model",
    "DeepSeek": cli.DEFAULT_PING_MODELS["deepseek"],
    "Vercel": "vercel:google/gemini-3.1-flash-lite",
    "OpenAI compatible": "openai-compatible:local-model",
    "Gemini": cli.DEFAULT_PING_MODELS["gemini"],
    "OpenRouter": Config().provider,
    "OpenAI": cli.DEFAULT_PING_MODELS["openai"],
    "Anthropic": cli.DEFAULT_PING_MODELS["anthropic"],
    **({"ChatGPT (Codex)": "chatgpt:"} if sys.platform != "win32" else {}),
}


def model_destination(cfg: Config, spec: str) -> str:
    """Where a desktop job sends data, without any private URL components."""
    vendor, rest = split_spec(spec)
    if vendor == "structured":
        spec = rest
        vendor, _ = split_spec(spec)
    if vendor in egress.OFFLINE_DECIDERS:
        return "on this computer"
    if vendor in {"chatgpt", "codex"}:
        return "OpenAI via the signed-in Codex CLI"
    if vendor == "structured":
        raise ValueError("Choose a provider for the structured safety model.")
    service = cli._key_vendor(spec) or vendor
    url = egress.server_url(cfg, service)
    if not url and service == "typesafe":
        url = "https://api.typesafe.ai/v1"
    endpoint = urlsplit(url)
    if not endpoint.hostname:
        raise ValueError("Missing provider endpoint.")
    return f"{endpoint.scheme}://{endpoint.netloc}"


class SelectedScreen:
    """Discard a frame if its capture rectangle no longer matches the approved display."""

    def __init__(self, backend, index: int, screen: DisplayGeometry, stop: KillSwitch):
        self.backend, self.name = backend, backend.name
        self.index, self.screen, self.stop = index, screen, stop

    def check(self):
        from ..capture.displays import pick_display

        try:
            if pick_display(self.index) != self.screen:
                raise ValueError("The displays changed. Select a display again.")
        except Exception:
            self.stop.trigger("Display changed or disconnected. Select a display again.")
            raise

    def grab(self, display, max_edge):
        self.check()
        frame = self.backend.grab(self.screen, max_edge)
        self.check()
        return frame


class Session:
    def __init__(
        self,
        cfg: Config,
        provider: str,
        task: str,
        display: int,
        live: bool,
        emit: Callable[[str], None],
        *,
        mode=None,
        target=None,
        decider="local",
        prompt=None,
        draw=None,
        typed_line=None,
        privacy=None,
        area=None,
        recipe=None,
        confirmations=None,
    ):
        from ..safety.gate import TypedLine

        self.mode = mode or ("drive" if live else "dry-run")
        if self.mode not in ("drive", "background", "guide", "dry-run") or live != (
            self.mode in ("drive", "background")
        ):
            raise ValueError("Mode needs explicit consent.")
        if self.mode == "background" and not target:
            raise ValueError("Select an app for Background mode.")
        if area is not None:
            if (
                not isinstance(area, (tuple, list))
                or len(area) != 4
                or not all(isinstance(v, int) and not isinstance(v, bool) for v in area)
                or area[2] < 32
                or area[3] < 32
            ):
                raise ValueError("Selected area must be at least 32x32 px.")
            area = tuple(int(v) for v in area)
        self.area = area
        self.target = target
        self.recipe = recipe
        if recipe is not None:
            if not recipe or not target or self.mode not in ("dry-run", "background"):
                raise ValueError("Local replay needs a selected app in Preview or Background.")
            provider, decider = "local:routine", "local"
        self.prompt = prompt
        self.draw = draw
        self.typed_line = typed_line or TypedLine()
        self.privacy = dict(privacy or {})
        self.voice_stop = False
        self.voice_model = VOICE_MODEL
        vendor, model = split_spec(provider)
        self.demo = provider == DEMO
        if self.demo and live:
            raise ValueError("The demo can only run in Preview.")
        if (
            not self.demo
            and not recipe
            and (
                vendor not in {split_spec(s)[0] for s in MODELS.values()} - {"fake"}
                or (not model and vendor not in {"chatgpt", "codex"})
            )
        ):
            raise ValueError("Choose a supported provider and enter a model name.")
        if not self.demo and not task.strip():
            raise ValueError("Enter a task or dictate a draft first.")
        if not recipe and not cli._vendor_has_key(cfg, provider):
            names = cfg.key_envs.get(vendor, [])
            raise ValueError(f"Set {' or '.join(names)} in your environment and restart Skyfall.")
        self.destination = "No screen access"
        if recipe:
            self.destination = "Local routine"
        elif not self.demo:
            self.destination = model_destination(cfg, provider)
        self.cfg = replace(
            cfg,
            provider=provider,
            display=display,
            decider="local" if self.demo else decider,
            review_clicks=False if self.demo else cfg.review_clicks,
            stt="off" if self.demo else cfg.stt,
            log_sessions=False,
            app_notes=False,
            confirmations=True if confirmations is None else bool(confirmations),
            risk_check="mutating",
            dry_run=not live,
        )
        self.task = "Run the sample" if self.demo else task.strip()
        self.stop = KillSwitch()
        self.emit = emit
        self.screen: DisplayGeometry | None = None
        self.result = None
        self.live = live
        self.voice_monitor = None

    def model_disclosure(self) -> str:
        """Additional recipients for the authorization dialog, including Voice Drive."""
        if self.demo or self.recipe:
            return ""
        cfg = self.cfg
        detail = f" Decision model · {cfg.decider} ({model_destination(cfg, cfg.decider)})."
        if cfg.review_clicks:
            reviewer = cfg.review_provider or cfg.provider
            destination = model_destination(cfg, reviewer)
            detail += f" Click review sends the unmarked frame and task to {reviewer} ({destination})."
        return detail

    def capture(self):
        if self.demo:
            from ..capture.backends import SampleScreen

            return SampleScreen.display, SampleScreen()
        from ..capture.backends import make_backend

        if self.cfg.display < 1 or self.screen is None:
            raise ValueError("Choose a display before sharing.")
        backend = make_backend("auto", self.cfg.exclude_bundle_ids)
        source = SelectedScreen(backend, self.cfg.display, self.screen, self.stop)
        source.check()
        return self.screen, source

    def select_screen(self, screen: DisplayGeometry):
        self.screen = screen

    def __call__(self, line: str):
        self.emit(redact(line))

    raw = __call__

    async def confirm(self, cmd, verdict) -> bool:
        # A model driving this desktop must never click its own approval.
        self.stop.trigger(f"Finish this step yourself. {verdict.reason}")
        return False

    async def run(self) -> int:
        if not self.demo and self.voice_monitor is None:
            await asyncio.sleep(0.4)  # Let Windows minimize the workspace before capturing.
        if self.stop.stopped:
            return 1
        from .wire import run_client

        return await run_client(self)


async def dictate(
    finish: threading.Event,
    cancel: threading.Event,
    language: str,
    *,
    sources=None,
    transcriber=None,
    voice_model=VOICE_MODEL,
) -> str:
    """Record one bounded utterance. Nothing is sent or typed on completion."""
    from ..audio.sources import mic_chunks
    from contextlib import aclosing

    rate = 16000
    samples = bytearray()
    loop = asyncio.get_running_loop()
    deadline = loop.time() + 60
    async with aclosing((sources or mic_chunks)(rate)) as chunks:
        while not (cancel.is_set() or finish.is_set()) and loop.time() < deadline:
            try:
                async with asyncio.timeout(3):
                    frame, hz = await anext(chunks)
            except StopAsyncIteration:
                break
            except TimeoutError:
                raise RuntimeError("No microphone input. Check your recording device.") from None
            if hz != rate:
                raise ValueError("Unexpected microphone sample rate.")
            samples.extend(frame)
            if len(samples) >= 60 * rate * 2:
                break
    if cancel.is_set() or not samples:
        return ""
    model = transcriber or local_speech.LocalTranscription(voice_model, language)
    text = await transcribe(model, bytes(samples), rate)
    return "" if cancel.is_set() else text.strip()


async def transcribe(model, pcm, rate):
    try:
        return await model.transcribe(pcm, rate)
    except local_speech.LocalSpeechError as exc:
        raise RuntimeError((redact(str(exc)) or "Speech failed. Check Voice setup.")[:160]) from None
    except (FileNotFoundError, ImportError):
        raise RuntimeError("Reinstall the model in Voice setup.") from None
    except (RuntimeError, OSError, ValueError):
        raise RuntimeError("Speech failed. Check Voice setup.") from None
