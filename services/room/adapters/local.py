"""Opt-in resident local inference; no model downloads or network fallback."""

import asyncio
import importlib.util
import io
import os
import wave
from pathlib import Path

from ..controller import SAMPLE_RATE
from ..routing import ROSTER
from .contracts import ProcessingPolicy, SpeechClause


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
        return await self._run(self._reply, context, speaker)

    def _reply(self, context, speaker):
        import numpy as np

        _, llm, voices = self._load()
        persona = next(p for p in ROSTER if p.id == speaker)
        messages = [{"role": "system", "content":
                     f"You are {persona.name}, an AI friend. {persona.description} "
                     "Speak naturally in one or two short sentences. Match the user's language. "
                     "Do not impersonate a human or claim to have heard unprovided audio."}]
        for item in context[-10:]:
            name = next((p.name for p in ROSTER if p.id == item.speaker), item.speaker)
            # Keep other friends' statements labelled, not attributed to this persona.
            messages.append({"role": "user", "content": f"{name}: {item.text[:500]}"})
        result = llm.create_chat_completion(messages=messages, max_tokens=96, temperature=0.7)
        text = (result["choices"][0]["message"]["content"] or "").strip()[:500]
        if not text:
            raise ValueError("empty_dialogue")
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as wav:
            voices[speaker].synthesize_wav(text, wav)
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
        # Whole synthesized utterance is one conservative alignment unit.
        return (SpeechClause(text, raw.tobytes(), SAMPLE_RATE, persona.name),)
