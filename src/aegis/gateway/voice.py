"""Voice input/output bridge (pluggable STT and TTS protocols)."""

from __future__ import annotations

from typing import Protocol


class STTProvider(Protocol):
    """Speech-to-text provider converting inbound voice audio into text."""

    async def transcribe(self, audio_bytes: bytes, *, mime_type: str = "audio/wav") -> str: ...


class TTSProvider(Protocol):
    """Text-to-speech provider rendering outbound replies as audio."""

    async def synthesize(self, text: str, *, voice: str = "default") -> bytes: ...


class VoiceBridge:
    """Connects STT/TTS providers to any text-based AEGIS channel."""

    def __init__(self, stt: STTProvider, tts: TTSProvider) -> None:
        self._stt = stt
        self._tts = tts

    async def handle_voice_input(self, audio_bytes: bytes, *, mime_type: str = "audio/wav") -> str:
        text = (await self._stt.transcribe(audio_bytes, mime_type=mime_type)).strip()
        if not text:
            raise ValueError("Voice transcription returned empty text.")
        return text

    async def render_voice_output(self, text: str, *, voice: str = "default") -> bytes:
        return await self._tts.synthesize(text, voice=voice)
