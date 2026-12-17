"""One explicit Windows voice-control session with local end-of-speech detection."""

from __future__ import annotations

import asyncio
from contextlib import aclosing
import re

from .. import instant
from ..act.interrupt import UserInputMonitor
from ..audio.voice import VoicePipeline
from ..decide.local import LocalDecider
from ..audio import local_speech
from ..audio.sources import mic_chunks
from ..audio.utterance import clean_transcript, is_stop
from ..audio.vad import EnergyVAD
from .session import Session, transcribe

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


async def listen(stop, sources, phase, pipeline=None):
    """Close the microphone before inference. Never turn a cut-off utterance into a task."""
    vad = EnergyVAD(rate=RATE, hangover_ms=750, noise_escape_ms=950, max_utterance_s=MAX_PHRASE)
    phase("Listening")
    loop = asyncio.get_running_loop()
    idle = loop.time() + IDLE_SECONDS
    talking = False
    async with asyncio.TaskGroup() as group, aclosing(sources(RATE)) as chunks:
        pending = None
        preview_at = loop.time() + 1.2

        async def preview(pcm):
            try:
                snippet = await pipeline.preview(pcm, RATE)
                if snippet and not stop.stopped:
                    from ..redact import redact

                    phase(redact(snippet)[:36] + "…")
            except Exception:
                pass  # Partial recognition never controls dispatch.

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
                    if pending:
                        pending.cancel()
                    return event.pcm
            if pipeline and talking and loop.time() >= preview_at and (pending is None or pending.done()):
                preview_at = loop.time() + 1.2
                pending = group.create_task(preview(vad.utterance()))
    return None


def command(text):
    """Filter non-speech tags and common silent-audio transcripts before dispatch."""
    words = clean_transcript(text)
    normalized = re.sub(r"[^\w]+", " ", words.casefold()).strip()
    if normalized in {"thank you", "thanks", "thank you for watching", "thanks for watching", "music", "silence"}:
        return ""
    return words


def stop_command(text):
    return is_stop(text) or text.casefold().strip(" .!?") in {"stop listening", "end voice drive", "stop voice drive"}


async def drive(session: Session, phase, *, sources=None, transcriber=None, monitor_factory=None):
    """Run one task at a time. Only stop can interrupt an active task by voice."""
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
        speech = transcriber or local_speech.LocalTranscription(session.voice_model, session.cfg.stt_language)
        pipeline = VoicePipeline(speech, LocalDecider(), act_threshold=0.5) if transcriber is None else None
        async with limit:
            while not stop.stopped:
                pcm = await listen(stop, sources or mic_chunks, phase, pipeline)
                if not pcm or stop.stopped:
                    break
                phase("Transcribing")
                text = command(await transcribe(speech, pcm, RATE))
                del pcm
                if stop.stopped:
                    break
                if not text:
                    continue
                if stop_command(text):
                    stop.trigger("Voice Drive ended by voice.")
                    break
                session.task = text
                session.result = None
                session("voice request: " + text)
                phase("Working")
                if session.voice_stop:
                    code = await run_with_stop(session, speech, sources or mic_chunks)
                else:
                    code = await session.run()
                if (
                    stop.stopped
                    or code
                    or not session.result
                    or session.result.status not in ("done", "asked", "issued")
                ):
                    stop.trigger("Task interrupted. Check the activity before starting again.")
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


async def run_with_stop(session, speech, sources):
    """Listen locally during execution. No utterance here can start another task."""
    stop = session.stop

    async def watch():
        vad = EnergyVAD(rate=RATE, hangover_ms=300, max_utterance_s=MAX_PHRASE)
        try:
            async with aclosing(sources(RATE)) as chunks:
                while not stop.stopped:
                    async with asyncio.timeout(3):
                        pcm, rate = await anext(chunks)
                    if rate != RATE:
                        raise RuntimeError("Unexpected microphone sample rate.")
                    for event in vad.feed(pcm, emit_speech=False):
                        if event.kind == "end":
                            text = command(await transcribe(speech, event.pcm, RATE))
                            if stop_command(text):
                                stop.trigger("Voice Drive ended by voice.")
                                return
        except Exception:
            stop.trigger("Voice stop unavailable. Check your microphone.")

    listener = asyncio.create_task(watch())
    try:
        return await session.run()
    finally:
        listener.cancel()
        await asyncio.gather(listener, return_exceptions=True)
