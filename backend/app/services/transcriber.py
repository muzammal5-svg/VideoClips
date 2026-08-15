"""
Speech-to-text with word-level timestamps.

Backends:
  faster-whisper (default) — local CPU/GPU, no API key, no per-minute cost.
  OpenAI Whisper API       — hosted, useful when the server has no GPU.

Word-level timings matter: they drive karaoke captions and let clip boundaries
snap to real word edges instead of cutting mid-syllable.
"""
import logging
import os
import tempfile
import threading
from typing import Callable, Optional

from app.core.config import settings

logger = logging.getLogger(__name__)

# The model is expensive to construct, so we hold one per (name, device,
# compute_type) and reuse it across jobs. Guarded because worker threads share it.
_model_cache: dict[tuple, object] = {}
_model_lock = threading.Lock()

# OpenAI's audio endpoint caps uploads at 25 MB.
_OPENAI_AUDIO_LIMIT = 25 * 1024 * 1024


class TranscriptionError(RuntimeError):
    """Raised when audio cannot be transcribed."""


def _resolve_device() -> tuple[str, str]:
    """Pick device and compute type, honouring explicit config."""
    device = settings.WHISPER_DEVICE
    compute = settings.WHISPER_COMPUTE_TYPE

    if device == "auto":
        device = "cpu"
        try:
            import torch  # noqa: PLC0415 — optional dependency

            if torch.cuda.is_available():
                device = "cuda"
        except Exception:
            # torch isn't required; faster-whisper ships its own CTranslate2 runtime.
            pass

    if compute == "auto":
        compute = "float16" if device == "cuda" else "int8"

    return device, compute


def _get_model(model_name: str, device: str, compute_type: str):
    """Load (and optionally cache) a faster-whisper model."""
    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:
        raise TranscriptionError(
            "faster-whisper is not installed. Run: pip install -r requirements.txt"
        ) from exc

    key = (model_name, device, compute_type)

    if settings.WHISPER_CACHE_MODEL:
        with _model_lock:
            cached = _model_cache.get(key)
            if cached is not None:
                return cached

    logger.info("Loading Whisper model '%s' on %s (%s)", model_name, device, compute_type)
    try:
        model = WhisperModel(model_name, device=device, compute_type=compute_type)
    except Exception as exc:
        # Most commonly a CUDA/cuDNN mismatch — fall back to CPU rather than fail.
        if device != "cpu":
            logger.warning("Could not load model on %s (%s) — falling back to CPU.", device, exc)
            return _get_model(model_name, "cpu", "int8")
        raise TranscriptionError(
            f"Could not load Whisper model '{model_name}': {exc}"
        ) from exc

    if settings.WHISPER_CACHE_MODEL:
        with _model_lock:
            _model_cache[key] = model
    return model


def transcribe(
    video_path: str,
    language: Optional[str] = None,
    progress_callback: Optional[Callable[[int], None]] = None,
) -> dict:
    """
    Transcribe a media file.

    Returns:
        {
          "language": "en",
          "full_text": "...",
          "segments": [
            {"id": 0, "start": 0.0, "end": 5.2, "text": "...",
             "words": [{"word": "Hi", "start": 0.0, "end": 0.4, "probability": 0.99}]}
          ]
        }
    """
    if not video_path or not os.path.exists(video_path):
        raise TranscriptionError("Media file not found for transcription.")

    if settings.WHISPER_BACKEND == "openai":
        return _transcribe_openai_api(video_path, language)
    return _transcribe_faster_whisper(video_path, language, progress_callback)


def _prepare_audio(video_path: str) -> tuple[str, bool]:
    """
    Extract a 16kHz mono WAV for the model.

    Returns (path, is_temporary). Falls back to the original file when
    extraction isn't possible — Whisper can decode video directly, just slower.
    """
    from app.services import renderer

    if not renderer.ffmpeg_available():
        return video_path, False

    fd, wav_path = tempfile.mkstemp(suffix=".wav", prefix="vc_audio_")
    os.close(fd)

    extracted = renderer.extract_audio(video_path, wav_path)
    if extracted and os.path.exists(wav_path) and os.path.getsize(wav_path) > 1024:
        return wav_path, True

    # Extraction failed — clean up and let Whisper read the video itself.
    try:
        os.remove(wav_path)
    except OSError:
        pass
    return video_path, False


def _transcribe_faster_whisper(
    video_path: str,
    language: Optional[str],
    progress_callback: Optional[Callable[[int], None]] = None,
) -> dict:
    device, compute_type = _resolve_device()
    model = _get_model(settings.WHISPER_MODEL, device, compute_type)

    audio_path, is_temp = _prepare_audio(video_path)

    try:
        logger.info("Transcribing %s", os.path.basename(audio_path))
        segments_iter, info = model.transcribe(
            audio_path,
            language=language,
            beam_size=settings.WHISPER_BEAM_SIZE,
            word_timestamps=True,
            vad_filter=True,
            vad_parameters={"min_silence_duration_ms": 500},
            condition_on_previous_text=False,  # reduces repetition loops
        )

        total = getattr(info, "duration", 0.0) or 0.0
        segments: list[dict] = []
        full_text_parts: list[str] = []

        # faster-whisper yields lazily — transcription happens as we iterate.
        for seg in segments_iter:
            words = []
            for w in (seg.words or []):
                try:
                    words.append({
                        "word": w.word,
                        "start": round(float(w.start), 3),
                        "end": round(float(w.end), 3),
                        "probability": round(float(w.probability), 3),
                    })
                except (TypeError, ValueError):
                    continue

            text = (seg.text or "").strip()
            segments.append({
                "id": len(segments),
                "start": round(float(seg.start), 3),
                "end": round(float(seg.end), 3),
                "text": text,
                "words": words,
            })
            if text:
                full_text_parts.append(text)

            if progress_callback and total > 0:
                progress_callback(max(0, min(100, int(seg.end / total * 100))))

        if not segments:
            raise TranscriptionError(
                "No speech was detected in this video. It may be silent, "
                "music-only, or too short."
            )

        return {
            "language": getattr(info, "language", None) or language or "en",
            "full_text": " ".join(full_text_parts),
            "segments": segments,
        }
    except TranscriptionError:
        raise
    except Exception as exc:
        raise TranscriptionError(f"Transcription failed: {exc}") from exc
    finally:
        if is_temp:
            try:
                os.remove(audio_path)
            except OSError:
                pass


def _transcribe_openai_api(video_path: str, language: Optional[str]) -> dict:
    if not settings.OPENAI_API_KEY:
        raise TranscriptionError(
            "WHISPER_BACKEND=openai requires OPENAI_API_KEY to be set."
        )
    try:
        import openai
    except ImportError as exc:
        raise TranscriptionError("The openai package is not installed.") from exc

    # Always downmix first — video files blow past the 25 MB API limit fast.
    audio_path, is_temp = _prepare_audio(video_path)

    try:
        size = os.path.getsize(audio_path)
        if size > _OPENAI_AUDIO_LIMIT:
            raise TranscriptionError(
                f"Audio is {size / 1024 / 1024:.0f} MB, above OpenAI's 25 MB limit. "
                "Use WHISPER_BACKEND=faster for long videos."
            )

        client = openai.OpenAI(
            api_key=settings.OPENAI_API_KEY,
            base_url=settings.OPENAI_BASE_URL or None,
        )
        logger.info("Transcribing via OpenAI Whisper API")
        with open(audio_path, "rb") as fh:
            response = client.audio.transcriptions.create(
                model="whisper-1",
                file=fh,
                response_format="verbose_json",
                timestamp_granularities=["word", "segment"],
                language=language,
            )

        # The API returns words in a flat top-level list; map them onto segments.
        all_words = []
        for w in (getattr(response, "words", None) or []):
            try:
                all_words.append({
                    "word": getattr(w, "word", "") or "",
                    "start": round(float(getattr(w, "start", 0.0)), 3),
                    "end": round(float(getattr(w, "end", 0.0)), 3),
                    "probability": 1.0,
                })
            except (TypeError, ValueError):
                continue

        segments = []
        for seg in (getattr(response, "segments", None) or []):
            try:
                seg_start = round(float(seg.start), 3)
                seg_end = round(float(seg.end), 3)
            except (TypeError, AttributeError, ValueError):
                continue
            segments.append({
                "id": len(segments),
                "start": seg_start,
                "end": seg_end,
                "text": (getattr(seg, "text", "") or "").strip(),
                "words": [
                    w for w in all_words
                    if w["start"] >= seg_start - 0.01 and w["end"] <= seg_end + 0.01
                ],
            })

        text = getattr(response, "text", "") or ""
        if not segments and text:
            # Degenerate response — keep the text so clipping can still proceed.
            segments = [{"id": 0, "start": 0.0, "end": 0.0, "text": text.strip(), "words": all_words}]

        if not segments:
            raise TranscriptionError("No speech was detected in this video.")

        return {
            "language": getattr(response, "language", None) or language or "en",
            "full_text": text,
            "segments": segments,
        }
    except TranscriptionError:
        raise
    except Exception as exc:
        raise TranscriptionError(f"OpenAI transcription failed: {exc}") from exc
    finally:
        if is_temp:
            try:
                os.remove(audio_path)
            except OSError:
                pass


# ── Helpers used by clip selection ────────────────────────────────────────────

def build_timestamped_transcript(
    transcript: dict, max_chars: int = 60_000
) -> str:
    """
    Render the transcript as `[MM:SS] text` lines for an LLM prompt.

    Truncates from the middle when very long so the prompt keeps both the opening
    hook and the conclusion, which is where good clips usually live.
    """
    lines = []
    for seg in transcript.get("segments", []):
        try:
            start = _format_time(float(seg["start"]))
            end = _format_time(float(seg["end"]))
        except (KeyError, TypeError, ValueError):
            continue
        text = str(seg.get("text", "")).strip()
        if text:
            lines.append(f"[{start} - {end}] {text}")

    joined = "\n".join(lines)
    if len(joined) <= max_chars:
        return joined

    half = max_chars // 2
    head = joined[:half]
    tail = joined[-half:]
    return f"{head}\n\n[... middle of transcript omitted for length ...]\n\n{tail}"


def _format_time(seconds: float) -> str:
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = int(seconds % 60)
    if h:
        return f"{h:02d}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def snap_to_word_boundary(
    transcript: dict, timestamp: float, prefer: str = "start"
) -> float:
    """
    Move a timestamp to the nearest word edge so cuts don't clip syllables.

    prefer="start" snaps to the beginning of the nearest word (for clip starts);
    prefer="end" snaps to the end of the nearest word (for clip ends).
    """
    best = timestamp
    best_delta = float("inf")

    for seg in transcript.get("segments", []):
        for w in (seg.get("words") or []):
            try:
                candidate = float(w["start"] if prefer == "start" else w["end"])
            except (KeyError, TypeError, ValueError):
                continue
            delta = abs(candidate - timestamp)
            if delta < best_delta:
                best_delta, best = delta, candidate

    # Only trust the snap if a word edge was genuinely close by.
    return best if best_delta <= 1.0 else timestamp


def clear_model_cache() -> None:
    """Release cached Whisper models (frees GPU/host memory)."""
    with _model_lock:
        _model_cache.clear()
