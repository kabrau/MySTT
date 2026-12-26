from __future__ import annotations

import io
import math
import sys
import threading
import time
import wave
from dataclasses import dataclass

import numpy as np
import sounddevice as sd

SAMPLE_RATE = 16000
CHANNELS = 1


@dataclass
class RecordingResult:
    wav_bytes: bytes
    duration_seconds: float
    peak_level: float


def list_input_devices() -> list[tuple[int | None, str]]:
    """Lista os microfones disponíveis no host API padrão para evitar duplicatas."""
    devices: list[tuple[int | None, str]] = [(None, "Padrão do sistema")]
    try:
        default_hostapi = sd.default.hostapi
        all_devices = sd.query_devices()
        seen_names: set[str] = set()
        for idx, dev in enumerate(all_devices):
            if dev.get("max_input_channels", 0) <= 0:
                continue
            if default_hostapi is not None and dev.get("hostapi") != default_hostapi:
                continue
            name = str(dev.get("name", f"Microfone {idx}")).strip()
            if sys.platform.startswith("linux") and name not in ("pipewire", "pulse"):
                continue  # o resto são plugins do ALSA ou acesso direto, sem 16 kHz
            if name in seen_names:
                continue
            seen_names.add(name)
            devices.append((idx, name))
    except Exception:
        pass
    return devices


def play_tone(freq: int, duration_ms: int, volume: float = 0.3) -> None:
    """Toca um bipe curto (bloqueante) na saída de áudio padrão."""
    rate = 44100
    duration_ms = max(duration_ms, 140)  # mais curto que isso soa baixo demais
    t = np.arange(int(rate * duration_ms / 1000)) / rate
    wave_data = volume * np.sin(2 * np.pi * freq * t)
    fade = min(len(t) // 4, 400)
    if fade:
        ramp = np.linspace(0.0, 1.0, fade)
        wave_data[:fade] *= ramp
        wave_data[-fade:] *= ramp[::-1]
    # A placa de som ociosa fica suspensa e engole o começo do áudio enquanto acorda;
    # o silêncio no fim evita que o tom seja cortado ao fechar a saída.
    lead = np.zeros(int(rate * 0.25))
    tail = np.zeros(int(rate * 0.1))
    sd.play(np.concatenate((lead, wave_data, tail)).astype(np.float32), rate, blocking=True)


class AudioRecorder:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._frames: list[np.ndarray] = []
        self._stream: sd.InputStream | None = None
        self._recording = False
        self._started_at = 0.0
        self._current_level = 0.0
        self._peak_level = 0.0

    @property
    def is_recording(self) -> bool:
        with self._lock:
            return self._recording

    @property
    def elapsed_seconds(self) -> float:
        with self._lock:
            if not self._recording:
                return 0.0
            return max(0.0, time.monotonic() - self._started_at)

    @property
    def current_level(self) -> float:
        with self._lock:
            return self._current_level

    def _callback(self, indata: np.ndarray, frames: int, time_info, status) -> None:
        if not self._recording:
            return
        chunk = indata.copy()
        rms = float(np.sqrt(np.mean(chunk.astype(np.float32) ** 2))) / 32768.0
        # Escala logarítmica suave para o indicador visual responder bem à voz
        level = min(1.0, math.sqrt(max(0.0, rms) * 14.0))
        with self._lock:
            self._frames.append(chunk)
            self._current_level = level
            if level > self._peak_level:
                self._peak_level = level

    def start(self, device: int | None = None) -> None:
        with self._lock:
            if self._recording:
                return
            self._frames = []
            self._current_level = 0.0
            self._peak_level = 0.0
            self._started_at = time.monotonic()
            self._recording = True

        try:
            stream = sd.InputStream(
                samplerate=SAMPLE_RATE,
                channels=CHANNELS,
                dtype="int16",
                device=device,
                callback=self._callback,
            )
            stream.start()
            with self._lock:
                self._stream = stream
        except Exception as exc:
            with self._lock:
                self._recording = False
                self._stream = None
            raise RuntimeError(
                f"Não foi possível abrir o microfone. Verifique se ele está conectado.\nDetalhe: {exc}"
            ) from exc

    def stop(self) -> RecordingResult:
        with self._lock:
            self._recording = False
            stream = self._stream
            self._stream = None

        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:
                pass

        with self._lock:
            frames = list(self._frames)
            peak_level = self._peak_level
            self._frames = []
            self._current_level = 0.0

        if not frames:
            return RecordingResult(wav_bytes=b"", duration_seconds=0.0, peak_level=0.0)

        audio_data = np.concatenate(frames, axis=0)
        duration_seconds = len(audio_data) / float(SAMPLE_RATE)

        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(CHANNELS)
            wf.setsampwidth(2)  # int16 = 2 bytes
            wf.setframerate(SAMPLE_RATE)
            wf.writeframes(audio_data.tobytes())

        return RecordingResult(
            wav_bytes=buf.getvalue(),
            duration_seconds=duration_seconds,
            peak_level=peak_level,
        )

    def cancel(self) -> None:
        self.stop()
