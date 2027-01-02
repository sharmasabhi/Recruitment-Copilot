"""Milestone 4 AI Voice Screening engine: audio transcription, keyword + fluency scoring & final score blend."""

from __future__ import annotations

import importlib.util
import io
import json
import logging
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import threading
from typing import Any
import urllib.error
import urllib.request
import uuid
import wave

import numpy as np

try:
    from matching.normalizer import normalize_skill
except Exception:  # pragma: no cover - safe standalone import fallback
    def normalize_skill(skill: str) -> str:
        return (skill or "").strip()

logger = logging.getLogger(__name__)

_WHISPER_LOCK = threading.Lock()
_WHISPER_MODEL: Any = None
_WHISPER_FAILED = False

SUPPORTED_AUDIO_EXTENSIONS = {".wav", ".webm", ".mp3", ".m4a", ".ogg", ".flac"}
DEFAULT_VOICE_KEYWORDS = [
    "architecture",
    "testing",
    "performance",
    "debugging",
    "deployment",
    "api",
    "database",
    "scalability",
]


def parse_expected_keywords(expected_keywords: list[str] | str | None) -> list[str]:
    """Parse list or comma/newline-delimited keywords while deduplicating case-insensitively."""
    if not expected_keywords:
        return []
    raw_items: list[str] = []
    if isinstance(expected_keywords, str):
        raw_items = [part.strip() for part in re.split(r"[,;\n]+", expected_keywords) if part.strip()]
    elif isinstance(expected_keywords, (list, tuple, set)):
        for item in expected_keywords:
            clean = str(item or "").strip()
            if clean:
                raw_items.append(clean)

    deduped: list[str] = []
    seen: set[str] = set()
    for item in raw_items:
        key = item.lower()
        if key not in seen:
            seen.add(key)
            deduped.append(item)
    return deduped


def _keyword_matches(transcript_lower: str, transcript_tokens: set[str], keyword: str) -> bool:
    kw_lower = keyword.strip().lower()
    if not kw_lower:
        return False
    # Exact substring or word-boundary phrase check
    if " " in kw_lower or "-" in kw_lower or "/" in kw_lower or "." in kw_lower or "+" in kw_lower:
        if kw_lower in transcript_lower:
            return True
    else:
        if kw_lower in transcript_tokens or re.search(rf"\b{re.escape(kw_lower)}\b", transcript_lower):
            return True

    norm = normalize_skill(keyword).strip().lower()
    if norm and norm != kw_lower:
        if norm in transcript_lower or norm in transcript_tokens:
            return True
    return False


def evaluate_voice_answer(
    transcript: str,
    expected_keywords: list[str] | str | None = None,
) -> dict[str, Any]:
    """
    Evaluate transcribed candidate audio response using keyword matching and fluency bonus.

    Scoring rule:
      - Fluency bonus: +10 points when word_count >= 25 (0 otherwise)
      - Keyword component: up to 90 points scaled by matched / expected keywords
      - Total voice_score clamped to [0, 100]
    """
    clean_transcript = (transcript or "").strip()
    keywords = parse_expected_keywords(expected_keywords)

    words = re.findall(r"[A-Za-z0-9_+#.-]+", clean_transcript)
    word_count = len(clean_transcript.split()) if clean_transcript else 0
    transcript_lower = clean_transcript.lower()
    transcript_tokens = {w.lower() for w in words}

    matched_keywords: list[str] = []
    missing_keywords: list[str] = []
    for kw in keywords:
        if _keyword_matches(transcript_lower, transcript_tokens, kw):
            matched_keywords.append(kw)
        else:
            missing_keywords.append(kw)

    fluency_bonus = 10.0 if word_count >= 25 else 0.0

    if not clean_transcript:
        voice_score = 0.0
        keyword_coverage_pct = 0.0
    elif keywords:
        keyword_ratio = len(matched_keywords) / len(keywords)
        keyword_coverage_pct = round(keyword_ratio * 100.0, 1)
        voice_score = round(min(100.0, keyword_ratio * 90.0 + fluency_bonus), 1)
    else:
        keyword_coverage_pct = 0.0
        base_speech_score = min(90.0, word_count * 2.5)
        voice_score = round(min(100.0, base_speech_score + fluency_bonus), 1)

    return {
        "transcript": clean_transcript,
        "matched_keywords": matched_keywords,
        "missing_keywords": missing_keywords,
        "word_count": word_count,
        "fluency_bonus": fluency_bonus,
        "keyword_coverage_pct": keyword_coverage_pct,
        "voice_score": voice_score,
    }


def compute_final_score(resume_score: float, voice_score: float) -> float:
    """Compute weighted candidate score: Final Score = 0.6 * Resume Score + 0.4 * Voice Score."""
    clamped_resume = max(0.0, min(100.0, float(resume_score or 0.0)))
    clamped_voice = max(0.0, min(100.0, float(voice_score or 0.0)))
    return round(0.6 * clamped_resume + 0.4 * clamped_voice, 1)


def _decode_audio_to_16k_mono(audio_bytes: bytes) -> np.ndarray | None:
    """Decode WAV/FLAC/OGG PCM bytes via soundfile or stdlib wave into 16kHz float32 mono ndarray."""
    samples: np.ndarray | None = None
    sample_rate = 16000

    try:
        import soundfile as sf

        data, sr = sf.read(io.BytesIO(audio_bytes), dtype="float32", always_2d=False)
        sample_rate = int(sr)
        samples = np.asarray(data, dtype=np.float32)
    except Exception:
        try:
            with wave.open(io.BytesIO(audio_bytes), "rb") as wf:
                sample_rate = wf.getframerate()
                channels = wf.getnchannels()
                sampwidth = wf.getsampwidth()
                raw_frames = wf.readframes(wf.getnframes())
            if sampwidth == 2:
                pcm = np.frombuffer(raw_frames, dtype=np.int16).astype(np.float32) / 32768.0
            elif sampwidth == 4:
                pcm = np.frombuffer(raw_frames, dtype=np.int32).astype(np.float32) / 2147483648.0
            elif sampwidth == 1:
                pcm = (np.frombuffer(raw_frames, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
            else:
                pcm = None
            if pcm is not None:
                if channels > 1:
                    pcm = pcm.reshape(-1, channels).mean(axis=1)
                samples = pcm
        except Exception:
            return None

    if samples is None or samples.size == 0:
        return None
    if samples.ndim > 1:
        samples = samples.mean(axis=1)
    if sample_rate != 16000 and sample_rate > 0:
        new_len = max(1, int(round(samples.shape[0] * (16000.0 / float(sample_rate)))))
        old_x = np.linspace(0.0, 1.0, num=samples.shape[0], endpoint=False)
        new_x = np.linspace(0.0, 1.0, num=new_len, endpoint=False)
        samples = np.interp(new_x, old_x, samples).astype(np.float32)
    return np.clip(samples, -1.0, 1.0).astype(np.float32)


def _pcm_to_wav_bytes(pcm: np.ndarray, sample_rate: int = 16000) -> bytes:
    int16 = np.clip(np.asarray(pcm, dtype=np.float32) * 32767.0, -32768.0, 32767.0).astype("<i2")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(int16.tobytes())
    return buf.getvalue()


def _convert_audio_bytes_to_16k_mono_wav(
    audio_bytes: bytes,
    ext: str,
) -> tuple[bytes | None, bool, bool]:
    """
    Normalize uploaded .wav/.mp3/.webm/.m4a/.ogg/.flac bytes to 16 kHz mono 16-bit PCM WAV.

    Returns (wav_bytes, ffmpeg_missing, conversion_failed).
    """
    clean_ext = (ext or ".wav").lower()
    if not clean_ext.startswith("."):
        clean_ext = f".{clean_ext}"

    # Fast-path for valid WAV: keep untouched if already 16 kHz mono PCM16, else resample cleanly.
    if clean_ext == ".wav":
        try:
            with wave.open(io.BytesIO(audio_bytes), "rb") as wf:
                if wf.getnchannels() == 1 and wf.getframerate() == 16000 and wf.getsampwidth() == 2:
                    return audio_bytes, False, False
        except Exception:
            pass
        pcm = _decode_audio_to_16k_mono(audio_bytes)
        if pcm is not None:
            return _pcm_to_wav_bytes(pcm, 16000), False, False

    # Try soundfile directly (supports FLAC/OGG/WAV even without ffmpeg)
    if clean_ext in {".wav", ".flac", ".ogg"}:
        pcm = _decode_audio_to_16k_mono(audio_bytes)
        if pcm is not None:
            return _pcm_to_wav_bytes(pcm, 16000), False, False

    # Use ffmpeg to convert .mp3 / .webm / .m4a / non-standard containers to 16 kHz mono PCM16 WAV
    ffmpeg_bin = shutil.which("ffmpeg")
    if ffmpeg_bin:
        in_path = None
        out_path = None
        try:
            with tempfile.NamedTemporaryFile(suffix=clean_ext, delete=False) as f_in:
                f_in.write(audio_bytes)
                in_path = f_in.name
            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f_out:
                out_path = f_out.name
            subprocess.run(
                [
                    ffmpeg_bin,
                    "-y",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-i",
                    in_path,
                    "-ac",
                    "1",
                    "-ar",
                    "16000",
                    "-acodec",
                    "pcm_s16le",
                    out_path,
                ],
                check=True,
                capture_output=True,
                timeout=30,
            )
            wav_bytes = Path(out_path).read_bytes()
            if wav_bytes:
                return wav_bytes, False, False
            return None, False, True
        except Exception as exc:
            logger.warning("ffmpeg conversion to 16kHz WAV failed (%s): %s", clean_ext, exc)
            return None, False, True
        finally:
            for p in (in_path, out_path):
                if p:
                    try:
                        os.unlink(p)
                    except OSError:
                        pass

    # Fallback to pydub if installed
    try:
        from pydub import AudioSegment  # type: ignore

        fmt = clean_ext.lstrip(".")
        seg = AudioSegment.from_file(io.BytesIO(audio_bytes), format=fmt)
        seg = seg.set_channels(1).set_frame_rate(16000).set_sample_width(2)
        out_buf = io.BytesIO()
        seg.export(out_buf, format="wav")
        wav_bytes = out_buf.getvalue()
        if wav_bytes:
            return wav_bytes, False, False
    except Exception as exc:
        logger.info("pydub conversion unavailable/failed (%s): %s", clean_ext, exc)

    return None, clean_ext in {".mp3", ".webm", ".m4a", ".ogg", ".flac"}, False


def _get_whisper_model():
    global _WHISPER_MODEL, _WHISPER_FAILED
    if _WHISPER_FAILED:
        return None
    if _WHISPER_MODEL is not None:
        return _WHISPER_MODEL
    with _WHISPER_LOCK:
        if _WHISPER_MODEL is not None:
            return _WHISPER_MODEL
        if _WHISPER_FAILED:
            return None
        try:
            import whisper

            _WHISPER_MODEL = whisper.load_model("base")
            return _WHISPER_MODEL
        except Exception as exc:
            logger.info("Local OpenAI Whisper unavailable, falling back cleanly: %s", exc)
            _WHISPER_FAILED = True
            return None


def _transcribe_via_openai_api(audio_bytes: bytes, filename: str) -> str | None:
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        return None
    boundary = f"----RCBoundary{uuid.uuid4().hex}"
    safe_name = Path(filename or "audio.wav").name
    ext = Path(safe_name).suffix.lower()
    mime_map = {
        ".mp3": "audio/mpeg",
        ".webm": "audio/webm",
        ".m4a": "audio/mp4",
        ".ogg": "audio/ogg",
        ".flac": "audio/flac",
        ".wav": "audio/wav",
    }
    mime = mime_map.get(ext, "audio/wav")

    parts = [
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"model\"\r\n\r\nwhisper-1\r\n".encode("utf-8"),
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{safe_name}\"\r\nContent-Type: {mime}\r\n\r\n".encode("utf-8"),
        audio_bytes,
        f"\r\n--{boundary}--\r\n".encode("utf-8"),
    ]
    payload = b"".join(parts)
    req = urllib.request.Request(
        "https://api.openai.com/v1/audio/transcriptions",
        data=payload,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": f"multipart/form-data; boundary={boundary}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        return str(data.get("text") or "").strip() or None
    except Exception as exc:
        logger.warning("OpenAI Whisper API fallback failed: %s", exc)
        return None


def _transcribe_via_speech_recognition(audio_bytes: bytes) -> str | None:
    try:
        import speech_recognition as sr
    except Exception:
        return None
    try:
        recognizer = sr.Recognizer()
        with sr.AudioFile(io.BytesIO(audio_bytes)) as source:
            audio = recognizer.record(source)
        text = recognizer.recognize_google(audio)
        return str(text or "").strip() or None
    except Exception:
        return None


def get_speech_service_health(flags: dict[str, Any] | None = None) -> dict[str, Any]:
    """Inspect local/cloud speech-to-text readiness alongside admin feature flags."""
    cfg = flags or {}
    enabled = bool(cfg.get("voice_screening_enabled", True))
    whisper_local_pref = bool(cfg.get("whisper_local_enabled", True))
    whisper_installed = importlib.util.find_spec("whisper") is not None
    sr_installed = importlib.util.find_spec("speech_recognition") is not None
    soundfile_installed = importlib.util.find_spec("soundfile") is not None
    ffmpeg_installed = shutil.which("ffmpeg") is not None
    pydub_installed = importlib.util.find_spec("pydub") is not None
    openai_api_configured = bool(os.getenv("OPENAI_API_KEY", "").strip())

    if not enabled:
        status = "Disabled"
        active_mode = "Disabled by System Admin"
    elif whisper_local_pref and whisper_installed:
        status = "Ready"
        active_mode = "Local OpenAI Whisper (base)"
    elif openai_api_configured:
        status = "Ready"
        active_mode = "OpenAI Cloud Whisper API"
    elif sr_installed and (ffmpeg_installed or soundfile_installed):
        status = "Ready"
        active_mode = "SpeechRecognition + 16kHz WAV Converter" if ffmpeg_installed else "SpeechRecognition + Web Speech Fallback"
    else:
        status = "Degraded"
        active_mode = "Web Speech / Transcript Fallback"

    return {
        "status": status,
        "active_mode": active_mode,
        "whisper_installed": whisper_installed,
        "speech_recognition_installed": sr_installed,
        "soundfile_installed": soundfile_installed,
        "ffmpeg_installed": ffmpeg_installed,
        "pydub_installed": pydub_installed,
        "openai_api_configured": openai_api_configured,
    }


def transcribe_audio_bytes(
    audio_bytes: bytes,
    filename: str = "recording.wav",
    transcript_hint: str | None = None,
    allow_local_whisper: bool = True,
) -> tuple[str, str]:
    """
    Convert uploaded .mp3/.webm/audio to 16 kHz mono WAV when needed, then transcribe via
    local Whisper (base), OpenAI Whisper API, SpeechRecognition, or verified transcript fallback.
    """
    if not audio_bytes:
        if transcript_hint and transcript_hint.strip():
            return transcript_hint.strip(), "transcript-input"
        raise ValueError("Uploaded audio file is empty.")

    ext = Path(filename or "audio.wav").suffix.lower() or ".wav"
    wav_bytes, ffmpeg_missing, conversion_failed = _convert_audio_bytes_to_16k_mono_wav(audio_bytes, ext)
    transcriber_bytes = wav_bytes or audio_bytes
    transcriber_filename = f"{Path(filename or 'audio').stem}.wav" if wav_bytes else filename

    # 1. Local OpenAI Whisper (base)
    model = _get_whisper_model() if allow_local_whisper else None
    if model is not None:
        pcm = _decode_audio_to_16k_mono(transcriber_bytes)
        if pcm is not None:
            try:
                res = model.transcribe(pcm, fp16=False)
                txt = str(res.get("text") or "").strip()
                if txt:
                    return txt, "whisper-base"
            except Exception as exc:
                logger.warning("Whisper PCM transcription failed: %s", exc)
        elif not ffmpeg_missing and not conversion_failed:
            tmp_path = None
            try:
                with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as tmp:
                    tmp.write(audio_bytes)
                    tmp_path = tmp.name
                res = model.transcribe(tmp_path, fp16=False)
                txt = str(res.get("text") or "").strip()
                if txt:
                    return txt, "whisper-base"
            except Exception as exc:
                logger.warning("Whisper file transcription failed (%s): %s", ext, exc)
            finally:
                if tmp_path:
                    try:
                        os.unlink(tmp_path)
                    except OSError:
                        pass

    # 2. Cloud OpenAI Whisper API
    cloud_txt = _transcribe_via_openai_api(transcriber_bytes, transcriber_filename)
    if cloud_txt:
        return cloud_txt, "openai-whisper-api"

    # 3. SpeechRecognition Google Web Speech (expects PCM WAV)
    sr_txt = _transcribe_via_speech_recognition(transcriber_bytes)
    if sr_txt:
        return sr_txt, "speechrecognition"

    # 4. Browser Web Speech API live caption hint
    if transcript_hint and transcript_hint.strip():
        return transcript_hint.strip(), "web-speech-fallback"

    if ffmpeg_missing:
        raise ValueError(
            f"ffmpeg is not installed on this server to convert {ext} audio. Please upload a .wav file instead."
        )
    if conversion_failed:
        raise ValueError(
            f"Could not decode this {ext} audio file into 16 kHz WAV. Please upload a valid .wav, .mp3, or .webm file."
        )

    raise ValueError(
        "Could not transcribe speech from the uploaded audio. Please speak clearly, upload a clearer .wav/.mp3/.webm recording, or provide Live Speech Preview notes."
    )
