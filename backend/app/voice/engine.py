import asyncio
import json
import re
from collections.abc import AsyncIterator
from contextlib import aclosing
from dataclasses import dataclass
from time import monotonic
from typing import Literal
from uuid import UUID

from anyio import CancelScope
from fastapi import WebSocket
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError
from sqlalchemy.exc import SQLAlchemyError
from starlette.websockets import WebSocketDisconnect

from app.knowledge.retrieval import ABSTAIN
from app.providers import AudioFormat, Language, Message, ProviderUsage, Transcript
from app.voice.adapters import MAX_OUTPUT_TOKENS, VoiceProviders
from app.voice.audio import ActivityDetector, FRAME_MS
from app.voice.config import VoiceSettings
from app.voice.dialogue import Dialogue, FOLLOW_UPS, PLAN_ACTIONS, redact
from app.voice.errors import ProviderFailure
from app.voice.normalization import for_synthesis
from app.voice.usage import BudgetReached, Usage


class Start(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: Literal["start"]
    language: Language | Literal["auto"]
    voice: str = Field(min_length=1, max_length=32)
    live_consent: bool = False
    agent_id: UUID | None = None


class Control(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: Literal["ping", "end", "mute", "unmute", "played", "mock_turn", "stop_playback"]
    generation: int | None = Field(default=None, ge=0, le=128)
    text: str | None = Field(default=None, min_length=1, max_length=600)
    language: Language | None = None


START = TypeAdapter(Start)
CONTROL = TypeAdapter(Control)

COFORGE_NOTICES = {
    "coforge_auth": "Coforge rejected the configured credentials. Ask an administrator to check the API key and model access.",
    "coforge_request": "Coforge rejected the configured endpoint, model or request. Ask an administrator to compare the settings with Model Garden.",
    "coforge_schema": "The Coforge response did not match the configured JSON fields. Ask an administrator to check the response mapping.",
    "coforge_streaming": "The Coforge endpoint returned an event stream. Ask an administrator for the JSON response endpoint.",
}
SARVAM_NOTICES = {
    "sarvam_auth": "Sarvam rejected a provider key. Ask the workspace administrator to check access.",
    "sarvam_quota": "The Sarvam credit balance is exhausted. The session was closed.",
    "sarvam_rate": "Sarvam is temporarily rate limited. The voice pilot will pause before accepting another session.",
    "sarvam_rejected": "Sarvam rejected the speech connection. Check its key, account credits and limits.",
    "sarvam_settings": "Sarvam rejected the model or speech configuration. Ask the administrator to check it.",
    "sarvam_protocol": "Sarvam returned an unexpected stream. Try the turn again or check the provider configuration.",
    "sarvam_unavailable": "Sarvam did not complete the stream. Try speaking again.",
}
PROVIDER_PAUSES = {"sarvam_auth": 300, "sarvam_quota": 300, "sarvam_rate": 60,
                   "sarvam_settings": 300, "sarvam_rejected": 60}


class SessionExit(Exception):
    def __init__(self, reason: str, code: int = 1000):
        super().__init__(reason)
        self.reason, self.code = reason, code


@dataclass
class Utterance:
    generation: int
    frames: asyncio.Queue[bytes | None]
    task: asyncio.Task


class VoiceSession:
    def __init__(self, ws: WebSocket, config: VoiceSettings, providers: VoiceProviders, start: Start, knowledge=None,
                 telephone_handler=None, greeting_text=None, input_queue_wait=0.0, agent_profile=None):
        self.knowledge = knowledge
        self.telephone_handler, self.greeting_text = telephone_handler, greeting_text
        self.input_queue_wait = input_queue_wait
        self.knowledge_project = None
        self.ws, self.config, self.providers = ws, config, providers
        self.voice = config.voices[start.voice]
        self.dialogue = Dialogue(None if start.language == "auto" else start.language, config.languages, agent_profile)
        self.detector = ActivityDetector()
        self.usage = Usage(config)
        self.input_format = AudioFormat("pcm_s16le", config.input_rate)
        self.output_format = AudioFormat("pcm_s16le", config.output_rate)
        self.incoming: asyncio.Queue[bytes | Control] = asyncio.Queue(maxsize=25)
        self.write_lock = asyncio.Lock()
        self.state = "initializing"
        self.epoch = self.turns = 0
        self.utterance: Utterance | None = None
        self.stt_tasks: set[asyncio.Task] = set()
        self.reply_task: asyncio.Task | None = None
        self.retired_replies: set[asyncio.Task] = set()
        self.playing = self.muted = self.closing_after_playback = False
        self.pending_assistant: Message | None = None
        self.ended_speech: float | None = None
        self.voiced_since: float | None = None
        self.last_voiced: float | None = None
        self.vad_start_ms: int | None = None
        self.vad_end_ms: int | None = None
        self.llm_first_ms: int | None = None
        self.provider_pause = 0
        self.started = self.active_at = self.socket_at = self.frame_clock = monotonic()
        self.finished = asyncio.get_running_loop().create_future()

    async def event(self, event: str, generation: int | None = None, **fields):
        async with self.write_lock:
            if generation is None or generation == self.epoch:
                async with asyncio.timeout(2):
                    await self.ws.send_json({"type": event, **fields,
                                             **({"generation": generation} if generation is not None else {})})

    async def transition(self, state: str, generation: int | None = None):
        if generation is None or generation == self.epoch:
            self.state = state
            await self.event("state", generation, state=state)

    def finish(self, reason: str, code: int = 1000):
        if not self.finished.done():
            self.finished.set_result(SessionExit(reason, code))

    def usage_snapshot(self):
        return self.usage.snapshot(monotonic() - self.started)

    async def provider_failure(self, generation, error, fallback):
        reason = error.reason if isinstance(error, ProviderFailure) else "timeout"
        if self.config.mode == "live" and reason in PROVIDER_PAUSES:
            self.provider_pause = PROVIDER_PAUSES[reason]
            self.finish(SARVAM_NOTICES[reason], 1008)
        elif generation == self.epoch:
            await self.recover(generation, SARVAM_NOTICES.get(reason, COFORGE_NOTICES.get(reason, fallback)))

    async def run(self):
        await self.event("ready", mode=self.config.mode, language=self.dialogue.language,
                         input_rate=self.config.input_rate, output_rate=self.config.output_rate,
                         usage=self.usage_snapshot())
        self.reply_task = asyncio.create_task(self.respond(self.epoch, "greet", True, direct_text=self.greeting_text))
        tasks = [asyncio.create_task(function()) for function in (self.receive, self.process_audio, self.watch)]
        try:
            completed, _ = await asyncio.wait([self.finished, *tasks], return_when=asyncio.FIRST_COMPLETED)
            if self.finished in completed:
                raise self.finished.result()
            for task in completed:
                task.result()
        finally:
            background = tasks + list(self.stt_tasks) + list(self.retired_replies)
            if self.reply_task:
                background.append(self.reply_task)
            for task in background:
                task.cancel()
            with CancelScope(shield=True):
                await asyncio.gather(*background, return_exceptions=True)

    async def receive(self):
        expected = self.config.input_rate * FRAME_MS // 500
        while True:
            message = await self.ws.receive()
            if message["type"] == "websocket.disconnect":
                raise WebSocketDisconnect(message.get("code", 1000))
            self.socket_at = now = monotonic()
            if (frame := message.get("bytes")) is not None:
                if len(frame) != expected:
                    raise SessionExit("Audio must be mono PCM in 20 ms frames.", 1003)
                self.frame_clock = max(self.frame_clock, now - 0.45) + FRAME_MS / 1000
                if self.frame_clock > now + 0.45:
                    raise SessionExit("Audio is arriving faster than real time. Start a new session.", 1008)
                item = frame
            else:
                raw = message.get("text") or ""
                if len(raw) > 2048:
                    raise SessionExit("Voice control message is too large.", 1009)
                try:
                    item = CONTROL.validate_json(raw)
                except ValidationError:
                    raise SessionExit("Invalid voice control message.", 1003) from None
                if item.type == "ping":
                    await self.event("pong")
                    continue
                if item.type == "end":
                    raise SessionExit("Conversation ended.")
            if self.incoming.full():
                try:
                    async with asyncio.timeout(self.input_queue_wait):
                        await self.incoming.put(item)
                except TimeoutError:
                    raise SessionExit("Voice audio backed up. Start a new session when the connection is stable.", 1013) from None
            else:
                self.incoming.put_nowait(item)

    async def watch(self):
        while True:
            await asyncio.sleep(.25)
            now = monotonic()
            if now - self.started >= self.config.duration_seconds:
                raise SessionExit("Conversation time limit reached.")
            if now - self.socket_at > 24:
                raise SessionExit("The browser connection stopped responding.", 1011)
            if now - self.active_at >= self.config.idle_seconds:
                raise SessionExit("Conversation ended after inactivity.")

    async def next_turn(self):
        if self.turns >= self.config.turns:
            raise SessionExit("Conversation turn limit reached.")
        self.turns += 1
        self.active_at = monotonic()
        interrupted = self.playing or self.state in {"speaking", "processing"}
        self.epoch += 1
        self.ended_speech = None
        self.playing = self.closing_after_playback = False
        self.pending_assistant = None
        previous = self.cancel_reply()
        if self.config.mode == "live":
            for task in self.stt_tasks:
                task.cancel()
        if interrupted:
            await self.event("interrupt", self.epoch)
            await self.transition("interrupted", self.epoch)
        if previous and self.config.mode == "mock":
            await asyncio.gather(previous, return_exceptions=True)
        await self.transition("listening", self.epoch)

    def cancel_reply(self):
        previous, self.reply_task = self.reply_task, None
        if previous and not previous.done():
            previous.cancel()
            self.retired_replies.add(previous)
            previous.add_done_callback(self.retired_replies.discard)
        return previous

    async def process_audio(self):
        while True:
            item = await self.incoming.get()
            if isinstance(item, Control):
                await self.control(item)
                continue
            if self.muted:
                continue
            signal, frames = self.detector.push(item, self.playing)
            observed = monotonic()
            if self.detector.voiced:
                if self.voiced_since is None:
                    self.voiced_since = observed
                self.last_voiced = observed
            elif not self.detector.active:
                self.voiced_since = None
            if signal == "start":
                await self.next_turn()
                self.vad_start_ms = round((observed - self.voiced_since) * 1000)
                if len(self.stt_tasks) >= 3:
                    raise SessionExit("Speech recognition backed up. Start a new session.", 1013)
                queue: asyncio.Queue[bytes | None] = asyncio.Queue(maxsize=128 if self.config.mode == "live" else 64)
                task = asyncio.create_task(self.recognize(self.epoch, queue))
                self.stt_tasks.add(task)
                task.add_done_callback(self.stt_done)
                self.utterance = Utterance(self.epoch, queue, task)
                await self.event("speech_start", self.epoch)
            if self.utterance:
                self.active_at = monotonic()
                for frame in frames:
                    if not await self.queue_audio(frame):
                        break
                if self.utterance and signal == "end":
                    await self.end_utterance()

    async def queue_audio(self, frame):
        if self.utterance.frames.full():
            if self.config.mode == "mock":
                raise SessionExit("Speech recognition could not keep up. Start a new session.", 1013)
            self.utterance.task.cancel()
            self.utterance, self.detector = None, ActivityDetector()
            self.voiced_since = self.last_voiced = None
            await self.recover(self.epoch, "Speech recognition backed up. Please repeat your sentence.")
            return False
        self.utterance.frames.put_nowait(frame)
        return True

    async def end_utterance(self):
        if self.utterance:
            generation = self.utterance.generation
            if not await self.queue_audio(None):
                return
            self.utterance = None
            self.ended_speech = monotonic()
            self.vad_end_ms = round((self.ended_speech - self.last_voiced) * 1000) if self.last_voiced is not None else None
            await self.event("speech_end", generation, vad_end_ms=self.vad_end_ms)
            await self.transition("processing", generation)

    def stt_done(self, task):
        self.stt_tasks.discard(task)
        if not task.cancelled() and task.exception():
            self.finish("Speech recognition was disconnected. Start a new session.", 1011)

    async def control(self, item: Control):
        if item.type in {"mute", "unmute"}:
            self.muted = item.type == "mute"
            if self.muted:
                self.detector = ActivityDetector()
                self.voiced_since = self.last_voiced = None
                await self.end_utterance()
        elif item.type == "stop_playback" and item.generation == self.epoch and self.playing:
            self.cancel_reply()
            self.epoch += 1
            self.playing = False
            self.pending_assistant = None
            await self.event("clear", self.epoch)
            if self.closing_after_playback:
                self.finish("Conversation complete.")
            else:
                await self.transition("waiting", self.epoch)
        elif item.type == "played" and item.generation == self.epoch and self.playing:
            self.playing = False
            if self.pending_assistant:
                self.dialogue.history.append(self.pending_assistant)
                self.pending_assistant = None
            if self.closing_after_playback:
                self.finish("Conversation complete.")
            else:
                await self.transition("waiting", self.epoch)
        elif item.type == "mock_turn":
            if self.config.mode != "mock" or not item.text or self.utterance:
                raise SessionExit("Scripted turns are available only in idle mock sessions.", 1008)
            if item.language and item.language not in self.config.languages:
                raise SessionExit("Unsupported test language.", 1008)
            await self.next_turn()
            self.ended_speech = monotonic()
            self.vad_start_ms = self.vad_end_ms = None
            await self.event("speech_end", self.epoch, scripted=True)
            await self.accept_transcript(self.epoch, Transcript(
                item.text, item.language or self.dialogue.language, True, 0.98))

    async def recognize(self, generation: int, queue: asyncio.Queue):
        live = self.config.mode == "live"
        sent_ms, covered_ms = 0, 1000 if live else 0

        async def frames() -> AsyncIterator[bytes]:
            nonlocal sent_ms, covered_ms
            while (frame := await queue.get()) is not None:
                if live:
                    sent_ms += FRAME_MS
                    rounded_ms = (sent_ms + 999) // 1000 * 1000
                    self.usage.reserve("stt", milliseconds=FRAME_MS, charge_ms=max(0, rounded_ms - covered_ms))
                    covered_ms = rounded_ms
                else:
                    self.usage.reserve("stt", milliseconds=FRAME_MS)
                yield frame

        final = False
        try:
            if live:
                self.usage.reserve("stt", charge_ms=1000)
            self.usage.requests["stt"] += 1
            async with asyncio.timeout(16 + self.config.provider_timeout_seconds):
                async with aclosing(self.providers.stt.recognize(frames(), self.input_format,
                                                                  self.dialogue.language)) as events:
                    async for item in events:
                        if isinstance(item, ProviderUsage):
                            self.usage.provider_stt_seconds += item.audio_seconds
                            self.usage.stt_reports += 1
                        elif generation == self.epoch and item.final and not final:
                            final = True
                            await self.accept_transcript(generation, item)
                        elif generation == self.epoch and not item.final and not final:
                            await self.event("partial", generation, text=redact(item.text))
            if not final and generation == self.epoch:
                self.reply_task = asyncio.create_task(self.respond(generation, "clarify"))
        except BudgetReached:
            self.finish("The configured voice spending limit was reached.", 1008)
        except asyncio.CancelledError:
            self.usage.cancelled["stt"] += 1
            raise
        except (ProviderFailure, TimeoutError) as error:
            self.usage.failed += 1
            if generation == self.epoch:
                if self.utterance and self.utterance.generation == generation:
                    self.detector, self.utterance = ActivityDetector(), None
                if final and getattr(error, "reason", None) not in PROVIDER_PAUSES:
                    # A missing usage trailer cannot invalidate an already accepted transcript.
                    await self.event("notice", generation, message="Sarvam did not report final STT usage for this turn.")
                else:
                    await self.provider_failure(generation, error, "Speech recognition disconnected. Try that sentence again.")

    async def accept_transcript(self, generation: int, transcript: Transcript):
        action = self.dialogue.ingest(transcript)
        await self.event("transcript", generation, role="user", text=redact(transcript.text),
                         language=self.dialogue.language)
        await self.transition("processing", generation)
        query = redact(transcript.text)
        override = await self.telephone_handler(query, self.dialogue.language) if self.telephone_handler else None
        if override:
            direct, close = override
            self.reply_task = asyncio.create_task(self.respond(generation, "stop" if close else "verify", direct_text=direct))
        else:
            self.reply_task = asyncio.create_task(self.respond(generation, action, query=query))

    async def recover(self, generation: int, message: str):
        self.playing = False
        self.pending_assistant = None
        await self.event("clear", generation)
        await self.transition("recovering", generation)
        await self.event("notice", generation, message=message)
        await self.transition("waiting", generation)
        await self.event("usage", usage=self.usage_snapshot())

    async def stream_with_retry(self, service, factory, reserve):
        # Coforge applies its own deadline so an ambiguous POST timeout cannot trigger a duplicate inference.
        timeout = self.config.provider_timeout_seconds
        if service == "llm" and self.config.selected_llm == "coforge":
            timeout = None
        elif service == "tts" and self.config.mode == "live":
            timeout = 32 + timeout
        for attempt in range(self.config.retries + 1):
            reserve()
            self.usage.requests[service] += 1
            emitted = False
            try:
                async with asyncio.timeout(timeout), aclosing(factory()) as stream:
                    async for item in stream:
                        emitted = True
                        yield item
                return
            except (asyncio.CancelledError, GeneratorExit):
                self.usage.cancelled[service] += 1
                raise
            except (ProviderFailure, TimeoutError) as error:
                self.usage.failed += 1
                if (emitted or attempt == self.config.retries or
                    (self.config.mode == "live" and isinstance(error, TimeoutError)) or (
                    isinstance(error, ProviderFailure) and not error.retryable
                )):
                    raise
                self.usage.retried += 1
                retry_after = error.retry_after if isinstance(error, ProviderFailure) else None
                await asyncio.sleep(max(.15 * (2 ** attempt), retry_after or 0))

    async def plan(self, language):
        variants = self.config.mode == "live" and self.config.selected_llm == "sarvam"
        messages = self.dialogue.messages(variants=variants)
        token_bound = sum(len(item.text.encode()) + 24 for item in messages) + 128
        output_bound = MAX_OUTPUT_TOKENS
        if self.config.selected_llm == "coforge":
            # The user-only profile wraps history and instructions in escaped JSON text.
            token_bound = len(json.dumps([item.text for item in messages], ensure_ascii=False).encode()) + 32 * len(messages) + 128
            output_bound = self.config.coforge_max_tokens
        action = ""
        started = monotonic()
        self.llm_first_ms = None
        async with aclosing(self.stream_with_retry(
            "llm", lambda: self.providers.llm.generate(messages, language),
            lambda: self.usage.reserve("llm", input_bound=token_bound, output_bound=output_bound),
        )) as stream:
            async for item in stream:
                if isinstance(item, ProviderUsage):
                    self.usage.input_tokens += item.input_tokens
                    self.usage.output_tokens += item.output_tokens
                    self.usage.llm_reports += 1
                elif len(action) <= 80:
                    if self.llm_first_ms is None and item.strip():
                        self.llm_first_ms = round((monotonic() - started) * 1000)
                    action += item
        choice = action.strip().lower()
        if variants and choice.endswith("/alternate") and choice.removesuffix("/alternate") in FOLLOW_UPS:
            return choice
        return choice if choice in PLAN_ACTIONS else "verify"

    async def respond(self, generation: int, action: str | None, greeting: bool = False, query: str | None = None,
                      direct_text: str | None = None):
        try:
            language = self.dialogue.language
            stt_ms = round((monotonic() - self.ended_speech) * 1000) if self.ended_speech is not None else None
            plan_ms = None
            rag_ms = None
            self.llm_first_ms = None
            grounded = direct_text
            if self.knowledge and query and action not in {"stop", "opt_out", "switch", "callback", "thanks", "offer_help"}:
                rag_started = monotonic()
                try:
                    result = await self.knowledge(query, language, self.knowledge_project)
                except (TimeoutError, SQLAlchemyError, ValueError):
                    result = {"outcome": "abstain", "answer": ABSTAIN[language], "citations": [], "context_project_id": None}
                if generation != self.epoch:
                    return
                rag_ms = round((monotonic() - rag_started) * 1000)
                if result["outcome"] != "no_match":
                    grounded = result["answer"]
                    if result["context_project_id"]:
                        self.knowledge_project = result["context_project_id"]
                    await self.event("knowledge", generation, outcome=result["outcome"],
                                     citations=jsonable_encoder(result["citations"]))
            if self.config.mode == "live" and action is None and grounded is None and self.config.selected_llm != "coforge":
                local = self.dialogue.local_action(query or "")
                if local != "clarify" or self.config.selected_llm == "mock":
                    action = local
            if self.config.mode == "mock" and action is None and grounded is None and self.dialogue.profile:
                action = self.dialogue.local_action(query or "")
            if action is None and grounded is None:
                start_plan = monotonic()
                try:
                    action = await self.plan(language)
                except ProviderFailure as error:
                    if not error.local_fallback:
                        raise
                    await self.event("notice", generation, message="Coforge is temporarily unavailable. Using a local follow-up response.")
                    action = "verify"
                plan_ms = round((monotonic() - start_plan) * 1000)
            text = grounded if grounded is not None else self.dialogue.render(action)
            if action in {"verify", "callback"}:
                await self.transition("escalation", generation)
            self.closing_after_playback = action in {"stop", "opt_out"}
            await self.event("transcript", generation, role="assistant", text=text, language=language,
                             greeting=greeting)
            started = False
            sent = 0
            synthesis_started = monotonic()
            first_audio = None
            # Keep short naturally punctuated replies together. Split longer reviewed responses at sentence boundaries.
            live = self.config.mode == "live"
            phrases = [for_synthesis(text, language)] if live else (
                [text] if greeting or len(text) < 130 else re.split(r"(?<=[.!?।])\s+", text)
            )
            for phrase in phrases:
                async with aclosing(self.stream_with_retry(
                    "tts", lambda: self.providers.tts.synthesize(phrase, language, self.output_format,
                                                                 voice=self.voice, pace=self.config.pace),
                    lambda: self.usage.reserve("tts", characters=len(phrase)),
                )) as stream:
                    async for audio in stream:
                        if not started:
                            started = self.playing = True
                            first_audio = monotonic()
                            await self.transition("speaking", generation)
                            await self.event("timings", generation, stt_ms=stt_ms, llm_ms=plan_ms,
                                             llm_first_ms=self.llm_first_ms, rag_ms=rag_ms,
                                             vad_start_ms=self.vad_start_ms, vad_end_ms=self.vad_end_ms,
                                             server_first_audio_ms=round((first_audio - self.ended_speech) * 1000)
                                             if self.ended_speech is not None else None,
                                             tts_ms=round((first_audio - synthesis_started) * 1000))
                        if live:
                            lead = sent / (self.config.output_rate * 2) - (monotonic() - first_audio)
                            if lead > 1.5:
                                await asyncio.sleep(lead - 1.5)
                        sent += len(audio)
                        if sent > self.config.output_rate * 2 * (32 if live else 12):
                            raise ProviderFailure()
                        async with self.write_lock:
                            if generation != self.epoch:
                                return
                            async with asyncio.timeout(2):
                                await self.ws.send_bytes(generation.to_bytes(4, "little") + audio)
            if not started:
                raise ProviderFailure()
            if not greeting:
                self.pending_assistant = Message("assistant", text)
            await self.event("reply_end", generation)
            await self.event("usage", usage=self.usage_snapshot())
        except BudgetReached:
            self.finish("The configured voice spending limit was reached.", 1008)
        except (ProviderFailure, TimeoutError) as error:
            await self.provider_failure(generation, error, "The response provider was unavailable. Try speaking again.")
        except WebSocketDisconnect:
            self.finish("Voice connection closed.", 1001)
        except Exception:
            self.finish("The voice engine encountered an error. Start a new session.", 1011)
