"""Opt-in resident local inference; no model downloads or network fallback."""

import asyncio
import importlib.util
import io
import os
import queue
import re
import threading
import wave
from pathlib import Path

from ..controller import SAMPLE_RATE
from ..relationships import relationship_prompt
from ..routing import ROSTER
from .contracts import ProcessingPolicy, SpeechClause


def take_sentence(buffer: str) -> tuple[str, str]:
    """Only release a sentence after a following whitespace boundary."""
    match = re.search(r"[.!?।]+\s+", buffer)
    if match:
        return buffer[:match.end()].strip(), buffer[match.end():]
    return "", buffer


class LocalPipeline:
    def __init__(self):
        ProcessingPolicy().authorize("local_pipeline")
        for module in ("faster_whisper", "llama_cpp", "piper", "numpy"):
            if importlib.util.find_spec(module) is None:
                raise ValueError("missing_local_inference_dependency")
        self.whisper_path = self._path("NAKAYOSHI_WHISPER_DIR", directory=True)
        self.llm_path = self._path("NAKAYOSHI_LLM_GGUF")
        self.voice_paths = {
            p.id: self._path("NAKAYOSHI_VOICE_" + p.name.upper()) for p in ROSTER
        }
        for path in self.voice_paths.values():
            if not Path(str(path) + ".json").is_file():
                raise ValueError("missing_voice_config")
        self.lock = asyncio.Lock()
        self.models = None

    @staticmethod
    def _path(key, directory=False):
        value = os.environ.get(key)
        if not value:
            raise ValueError("missing_local_model_path")
        path = Path(value).expanduser().resolve()
        if not (path.is_dir() if directory else path.is_file()):
            raise ValueError("missing_local_model_path")
        return path

    def _load(self):
        if self.models is None:
            from faster_whisper import WhisperModel
            from llama_cpp import Llama
            from piper import PiperVoice

            stt = WhisperModel(str(self.whisper_path), device="cpu",
                               compute_type="int8", local_files_only=True)
            llm = Llama(model_path=str(self.llm_path), n_ctx=2048, verbose=False)
            voices = {key: PiperVoice.load(str(path)) for key, path in self.voice_paths.items()}
            self.models = (stt, llm, voices)
        return self.models

    async def _run(self, operation, *args):
        # A cancelled await cannot stop native inference. Hold the single slot
        # until the actual worker finishes; never queue abandoned native jobs.
        await self.lock.acquire()
        task = asyncio.create_task(asyncio.to_thread(operation, *args))

        def release(done):
            self.lock.release()
            if not done.cancelled():
                done.exception()

        task.add_done_callback(release)
        return await asyncio.shield(task)

    async def warm(self):
        await self._run(self._load)

    async def recognize(self, pcm):
        return await self._run(self._recognize, pcm)

    def _recognize(self, pcm):
        import numpy as np

        stt, _, _ = self._load()
        raw = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768
        if not len(raw):
            return ""
        x = np.arange(0, len(raw), SAMPLE_RATE / 16000)
        audio = np.interp(x, np.arange(len(raw)), raw).astype(np.float32)
        segments, _ = stt.transcribe(audio, beam_size=1, condition_on_previous_text=False)
        return " ".join(s.text.strip() for s in segments).strip()[:2000]

    async def reply(self, context, speaker):
        return tuple([clause async for clause in self.stream_reply(context, speaker)])

    async def stream_reply(self, context, speaker):
        """One bounded native producer; cancellation never releases its slot early."""
        await self.lock.acquire()
        stop = threading.Event()
        output = queue.Queue(maxsize=1)
        task = asyncio.create_task(
            asyncio.to_thread(self._stream_worker, context, speaker, stop, output)
        )

        def release(done):
            self.lock.release()
            if not done.cancelled():
                done.exception()

        task.add_done_callback(release)
        try:
            while True:
                try:
                    clause = output.get_nowait()
                except queue.Empty:
                    if task.done():
                        await task
                        # A producer can publish between get_nowait and task.done().
                        if output.empty():
                            break
                        continue
                    await asyncio.sleep(0.01)
                else:
                    yield clause
        finally:
            stop.set()

    def _stream_worker(self, context, speaker, stop, output):
        if stop.is_set():
            return
        _, llm, voices = self._load()
        if stop.is_set():
            return
        persona = next(p for p in ROSTER if p.id == speaker)
        messages = [{"role": "system", "content":
                     f"You are {persona.name}, an AI friend. {persona.description} "
                     "Speak naturally in one or two short sentences. Match the user's language. "
                     "Do not impersonate a human or claim to have heard unprovided audio."}]
        messages[0]["content"] += relationship_prompt(speaker)
        topic = next((item for item in reversed(context) if item.role == "human"), None)
        if topic and topic.evidence in {"social_topic", "spectator_topic"}:
            messages[0]["content"] += (
                " This is a short group conversation among AI friends. Respond to the "
                "latest speaker or the chosen topic, with your own opinion. Do not repeat "
                "the previous reply or take over another character's voice."
            )
            if topic.evidence == "spectator_topic":
                messages[0]["content"] += (
                    " The human is listening; talk to the other friends, not at the human."
                )
        for item in context[-10:]:
            name = next((p.name for p in ROSTER if p.id == item.speaker), item.speaker)
            # Keep other friends' statements labelled, not attributed to this persona.
            messages.append({"role": "user", "content": f"{name}: {item.text[:500]}"})
        stream = llm.create_chat_completion(
            messages=messages, max_tokens=96, temperature=0.7, stream=True
        )
        pending = ""
        count = 0

        def publish(text):
            if not text or stop.is_set():
                return False
            clause = self._synthesize(text, voices[speaker], persona.name)
            while not stop.is_set():
                try:
                    output.put(clause, timeout=0.05)
                    return True
                except queue.Full:
                    continue
            return False

        try:
            for chunk in stream:
                if stop.is_set():
                    return
                pending += chunk["choices"][0]["delta"].get("content") or ""
                # Token cap bounds generation; character cap bounds synthesis.
                if len(pending) > 500:
                    raise ValueError("dialogue_sentence_too_long")
                while True:
                    sentence, pending = take_sentence(pending)
                    if not sentence:
                        break
                    if not publish(sentence):
                        return
                    count += 1
            if pending.strip() and publish(pending.strip()):
                count += 1
            if not count and not stop.is_set():
                raise ValueError("empty_dialogue")
        finally:
            stream.close()

    @staticmethod
    def _synthesize(text, voice, name):
        import numpy as np

        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as wav:
            voice.synthesize_wav(text, wav)
        buffer.seek(0)
        with wave.open(buffer, "rb") as wav:
            if wav.getnchannels() != 1 or wav.getsampwidth() != 2:
                raise ValueError("unsupported_voice_format")
            rate = wav.getframerate()
            raw = np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2")
        if not len(raw) or len(raw) / rate > 30:
            raise ValueError("invalid_voice_duration")
        if rate != SAMPLE_RATE:
            x = np.arange(0, len(raw), rate / SAMPLE_RATE)
            raw = np.interp(x, np.arange(len(raw)), raw).astype("<i2")
        # Each independently synthesized sentence is one alignment unit.
        return SpeechClause(text, raw.tobytes(), SAMPLE_RATE, name)
