"""One explicit Windows voice-control session with local end-of-speech detection."""

from __future__ import annotations

import asyncio
from contextlib import aclosing
import re

from .. import instant
from ..act.interrupt import UserInputMonitor
from ..act.mapping import Mapping
from ..audio import local_speech
from ..audio.sources import mic_chunks
from ..audio.utterance import clean_transcript, is_stop
from ..audio.vad import EnergyVAD
from .session import Session, VOICE_MODEL, transcribe

RATE = 16000
IDLE_SECONDS = 60
SESSION_SECONDS = 600
MAX_PHRASE = 30


class Navigation:
    """Emit one local navigation action through the same planner gate as model output."""

    name = "local:navigation"
    supports_images = True

    def __init__(self, intent):
        self.intent = intent
        self.sent = False

    @classmethod
    def match(cls, task):
        intent = instant.match(task, platform="windows")
        if intent and (
            intent.kind == "scroll"
            or (
                intent.kind == "press"
                and intent.keys in {("control", "tab"), ("control", "shift", "tab"), ("control", "="), ("control", "-")}
            )
        ):
            return cls(intent)
        return None

    async def stream(self, messages, *, images, max_tokens):
        if not self.sent:
            from ..capture.displays import cursor_position

            frame = images[-1]
            pointer = Mapping.for_frame(frame).to_shot(*cursor_position())
            self.sent = True
            for line in instant.plan(self.intent, frame.width, frame.height, pointer):
                yield line + "\n"
        yield 'done "Navigation command issued"\n'


async def listen(stop, sources, phase):
    """Close the microphone before inference. Never turn a cut-off utterance into a task."""
    vad = EnergyVAD(rate=RATE, hangover_ms=750, noise_escape_ms=950, max_utterance_s=MAX_PHRASE)
    phase("Listening")
    loop = asyncio.get_running_loop()
    idle = loop.time() + IDLE_SECONDS
    talking = False
    async with aclosing(sources(RATE)) as chunks:
        while not stop.stopped:
            if not talking and loop.time() >= idle:
                stop.trigger("No speech for one minute.")
                return None
            try:
                async with asyncio.timeout(3):
                    frame, hz = await anext(chunks)
            except StopAsyncIteration:
                stop.trigger("Microphone disconnected.")
                return None
            except TimeoutError:
                raise RuntimeError("No microphone input. Check your recording device.") from None
            if hz != RATE:
                raise RuntimeError("Unexpected microphone sample rate.")
            for event in vad.feed(frame, emit_speech=False):
                if event.kind == "start":
                    talking = True
                    phase("Hearing you")
                elif event.kind == "end":
                    if len(event.pcm) >= MAX_PHRASE * RATE * 2:
                        stop.trigger("Request too long. Try a shorter command.")
                        return None
                    return event.pcm
    return None


def command(text):
    """Filter non-speech tags and common silent-audio transcripts before dispatch."""
    words = clean_transcript(text)
    normalized = re.sub(r"[^\w]+", " ", words.casefold()).strip()
    if normalized in {"thank you", "thanks", "thank you for watching", "thanks for watching", "music", "silence"}:
        return ""
    return words


async def drive(session: Session, phase, *, sources=None, transcriber=None, monitor_factory=None):
    """Run sequentially, discarding any audio during actions. Stop ends the entire grant."""
    if not session.live or session.demo or session.screen is None:
        raise ValueError("Voice Drive requires an approved model and display.")
    stop = session.stop
    monitor = (monitor_factory or UserInputMonitor)(stop)
    session.voice_monitor = monitor
    limit = asyncio.timeout(SESSION_SECONDS)
    try:
        monitor.start()
        if monitor.error:
            raise RuntimeError(f"Voice Drive needs the emergency stop. {monitor.error}")
        speech = transcriber or local_speech.LocalTranscription(VOICE_MODEL, session.cfg.stt_language)
        async with limit:
            while not stop.stopped:
                pcm = await listen(stop, sources or mic_chunks, phase)
                if not pcm or stop.stopped:
                    break
                phase("Transcribing")
                text = command(await transcribe(speech, pcm, RATE))
                del pcm
                if stop.stopped:
                    break
                if not text:
                    continue
                if is_stop(text) or text.casefold().strip(" .!?") in {
                    "stop listening",
                    "end voice drive",
                    "stop voice drive",
                }:
                    stop.trigger("Voice Drive ended by voice.")
                    break
                session.task = text
                session.result = None
                session.navigation = Navigation.match(text)
                session("voice request: " + text)
                phase("Working")
                code = await session.run()
                if (
                    stop.stopped
                    or code
                    or not session.result
                    or session.result.status not in ("done", "asked", "unverified")
                ):
                    stop.trigger("Task interrupted. Check the activity before starting again.")
                    break
                if session.result.status == "unverified" and not session.navigation:
                    stop.trigger("Check the last action before starting again.")
                    break
                if session.result.status == "asked":
                    stop.trigger("Skyfall needs your input. See the question below.")
                    break
    except TimeoutError:
        if not limit.expired():
            raise
        stop.trigger("Voice Drive ended after ten minutes.")
    finally:
        monitor.stop()
        session.voice_monitor = None
        session.navigation = None
