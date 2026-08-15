"""
Clip selection: find the segments of a long video worth cutting into shorts.

Two strategies, chosen automatically:
  LLM       — Anthropic or OpenAI reads the timestamped transcript and picks
              moments, with reasons, captions, and hashtags.
  Heuristic — a scorer built on hook phrases, question/number density, sentence
              completeness, and speech pacing. No API key, no network, no cost.

The heuristic is the default fallback rather than an error path: the app stays
fully usable without any provider configured.
"""
import json
import logging
import re
from typing import Optional

from app.core.config import settings
from app.services.transcriber import (
    build_timestamped_transcript,
    snap_to_word_boundary,
)

logger = logging.getLogger(__name__)

CLIP_SELECTION_PROMPT = """\
You are an expert short-form video editor. Below is a timestamped transcript of \
a long-form video.

Identify the {n} best standalone segments for TikTok / Reels / YouTube Shorts. \
Each must be between {min_s} and {max_s} seconds long.
{topic_instruction}
Prioritise segments that:
- Open with a hook in the first 3 seconds (a question, a bold claim, a surprise)
- Are emotionally engaging: surprising, funny, contrarian, or densely informative
- Form a COMPLETE thought — never start or end mid-sentence
- Stand alone without needing the rest of the video for context
- Contain clear speech rather than crosstalk or long pauses

Return ONLY a JSON array of exactly {n} objects with these fields:
- "start_time": number (seconds from the start of the video)
- "end_time": number (seconds; must be {min_s}-{max_s}s after start_time)
- "virality_score": integer 0-100 reflecting short-form potential
- "reason": one sentence on why this segment works
- "suggested_caption": an engaging caption under 150 characters, no hashtags
- "hashtags": array of exactly 3 relevant hashtags, each starting with #
- "hook_text": a punchy 3-6 word on-screen title for the opening

No markdown fences, no commentary — JSON only.

Transcript:
{transcript}
"""

TOPIC_INSTRUCTION = (
    'Focus on segments about: "{topic}". If there are too few on-topic moments, '
    "fill the remaining slots with the strongest general segments.\n"
)


def select_clips(
    transcript: dict,
    n: int = 5,
    min_duration: int = 20,
    max_duration: int = 90,
    topic: Optional[str] = None,
) -> list[dict]:
    """
    Pick the top N clips from a transcript.

    Never raises for provider problems — falls back to the heuristic scorer so a
    missing key or a flaky API doesn't fail the whole job.

    Returns a list of dicts: start_time, end_time, virality_score, reason,
    suggested_caption, hashtags, hook_text, transcript_segment.
    """
    segments = transcript.get("segments") or []
    if not segments:
        logger.warning("Transcript has no segments — cannot select clips.")
        return []

    n = max(1, min(n, settings.MAX_CLIPS_PER_PROJECT))
    provider = settings.active_llm_provider
    clips: list[dict] = []

    if provider != "heuristic":
        try:
            clips = _select_with_llm(
                transcript, n, min_duration, max_duration, topic, provider
            )
            if clips:
                logger.info("Selected %d clips via %s.", len(clips), provider)
        except Exception as exc:
            logger.warning(
                "LLM clip selection failed (%s) — using the heuristic scorer.", exc
            )

    if not clips:
        clips = score_segments_heuristically(
            transcript, n, min_duration, max_duration, topic
        )
        logger.info("Selected %d clips heuristically.", len(clips))

    clips = _postprocess(clips, transcript, n, min_duration, max_duration)
    return clips


# ── Post-processing ───────────────────────────────────────────────────────────

def _video_end(transcript: dict) -> float:
    """Last timestamp present in the transcript."""
    end = 0.0
    for seg in transcript.get("segments", []):
        try:
            end = max(end, float(seg.get("end", 0.0)))
        except (TypeError, ValueError):
            continue
    return end


def _postprocess(
    clips: list[dict],
    transcript: dict,
    n: int,
    min_duration: int,
    max_duration: int,
) -> list[dict]:
    """
    Clean up raw selections: clamp to the media, snap to word edges, enforce the
    duration window, drop heavy overlaps, and attach transcript text.
    """
    video_end = _video_end(transcript)
    cleaned: list[dict] = []

    for clip in clips:
        try:
            start = max(0.0, float(clip["start_time"]))
            end = float(clip["end_time"])
        except (KeyError, TypeError, ValueError):
            continue

        if video_end > 0:
            end = min(end, video_end)
        if end - start < 1.0:
            continue

        # Snap to real word boundaries so speech isn't clipped mid-word.
        start = snap_to_word_boundary(transcript, start, prefer="start")
        end = snap_to_word_boundary(transcript, end, prefer="end")

        # Enforce the requested duration window.
        duration = end - start
        if duration < min_duration * 0.5:
            continue  # too far under to be salvageable
        if duration > max_duration:
            end = start + max_duration
            duration = max_duration

        # A tiny lead-in/out stops captions feeling clipped.
        start = max(0.0, start - 0.15)
        if video_end > 0:
            end = min(video_end, end + 0.2)

        cleaned.append({
            "start_time": round(start, 3),
            "end_time": round(end, 3),
            "virality_score": _clamp_score(clip.get("virality_score", 50)),
            "reason": str(clip.get("reason") or "").strip()[:500],
            "suggested_caption": str(clip.get("suggested_caption") or "").strip()[:300],
            "hashtags": _clean_hashtags(clip.get("hashtags")),
            "hook_text": str(clip.get("hook_text") or "").strip()[:80],
            "transcript_segment": extract_text(transcript, start, end),
        })

    cleaned.sort(key=lambda c: c["virality_score"], reverse=True)
    deduped = _drop_overlaps(cleaned)
    return deduped[:n]


def _clamp_score(value) -> int:
    try:
        return max(0, min(100, int(round(float(value)))))
    except (TypeError, ValueError):
        return 50


def _clean_hashtags(raw) -> list[str]:
    """Normalise to at most 5 unique `#tag` strings."""
    if not raw:
        return []
    if isinstance(raw, str):
        raw = re.split(r"[\s,]+", raw)
    out: list[str] = []
    for tag in raw:
        text = re.sub(r"[^0-9A-Za-z_]", "", str(tag))
        if not text:
            continue
        formatted = f"#{text}"
        if formatted.lower() not in {t.lower() for t in out}:
            out.append(formatted)
    return out[:5]


def _drop_overlaps(clips: list[dict], max_overlap: float = 0.5) -> list[dict]:
    """
    Remove clips overlapping a higher-scoring pick by more than `max_overlap`
    of their own length. Input must already be sorted best-first.
    """
    kept: list[dict] = []
    for clip in clips:
        span = clip["end_time"] - clip["start_time"]
        if span <= 0:
            continue
        overlaps = False
        for existing in kept:
            shared = min(clip["end_time"], existing["end_time"]) - max(
                clip["start_time"], existing["start_time"]
            )
            if shared > 0 and shared / span > max_overlap:
                overlaps = True
                break
        if not overlaps:
            kept.append(clip)
    return kept


def extract_text(transcript: dict, start: float, end: float) -> str:
    """Concatenate transcript text overlapping [start, end]."""
    parts = []
    for seg in transcript.get("segments", []):
        try:
            seg_start = float(seg.get("start", 0.0))
            seg_end = float(seg.get("end", 0.0))
        except (TypeError, ValueError):
            continue
        if seg_end <= start or seg_start >= end:
            continue
        text = str(seg.get("text", "")).strip()
        if text:
            parts.append(text)
    return " ".join(parts).strip()[:5000]


# ── LLM selection ─────────────────────────────────────────────────────────────

def _select_with_llm(
    transcript: dict,
    n: int,
    min_duration: int,
    max_duration: int,
    topic: Optional[str],
    provider: str,
) -> list[dict]:
    """Ask a provider to pick clips. Raises on any provider/parse failure."""
    timestamped = build_timestamped_transcript(transcript)
    if not timestamped.strip():
        raise ValueError("Transcript produced no timestamped lines.")

    prompt = CLIP_SELECTION_PROMPT.format(
        n=n,
        min_s=min_duration,
        max_s=max_duration,
        topic_instruction=TOPIC_INSTRUCTION.format(topic=topic) if topic else "",
        transcript=timestamped,
    )

    if provider == "anthropic":
        raw = _call_anthropic(prompt)
    else:
        raw = _call_openai(prompt)

    return _parse_llm_response(raw)


def _call_anthropic(prompt: str) -> str:
    import anthropic

    client = anthropic.Anthropic(api_key=settings.ANTHROPIC_API_KEY, timeout=180.0)
    response = client.messages.create(
        model=settings.ANTHROPIC_MODEL,
        max_tokens=4096,
        system="You are an expert short-form video editor. Reply with JSON only.",
        messages=[{"role": "user", "content": prompt}],
    )
    return "".join(
        block.text for block in response.content if getattr(block, "type", "") == "text"
    )


def _call_openai(prompt: str) -> str:
    import openai

    client = openai.OpenAI(
        api_key=settings.OPENAI_API_KEY,
        base_url=settings.OPENAI_BASE_URL or None,
        timeout=180.0,
    )
    response = client.chat.completions.create(
        model=settings.OPENAI_MODEL,
        messages=[
            {
                "role": "system",
                "content": "You are an expert short-form video editor. Reply with JSON only.",
            },
            {"role": "user", "content": prompt},
        ],
        temperature=0.7,
    )
    return response.choices[0].message.content or ""


def _parse_llm_response(raw: str) -> list[dict]:
    """
    Extract a JSON array of clips from a model response.

    Models wrap JSON in prose or ```json fences despite instructions, and
    sometimes return {"clips": [...]} instead of a bare array — handle all three.
    """
    text = (raw or "").strip()
    if not text:
        raise ValueError("Provider returned an empty response.")

    # Strip markdown fences.
    fenced = re.search(r"```(?:json)?\s*(.+?)```", text, re.DOTALL)
    if fenced:
        text = fenced.group(1).strip()

    data = None
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        # Fall back to the outermost array or object in the response.
        for pattern in (r"\[.*\]", r"\{.*\}"):
            match = re.search(pattern, text, re.DOTALL)
            if not match:
                continue
            try:
                data = json.loads(match.group(0))
                break
            except json.JSONDecodeError:
                continue

    if data is None:
        raise ValueError("Could not parse JSON from the provider response.")

    if isinstance(data, dict):
        for key in ("clips", "segments", "results", "data"):
            if isinstance(data.get(key), list):
                data = data[key]
                break
        else:
            data = [data]  # single clip object

    if not isinstance(data, list):
        raise ValueError("Provider response was not a list of clips.")

    clips = [item for item in data if isinstance(item, dict)]
    if not clips:
        raise ValueError("Provider response contained no clip objects.")
    return clips


# ── Heuristic selection ───────────────────────────────────────────────────────
#
# Scores every candidate window on signals that correlate with short-form
# performance, then keeps the best non-overlapping set. Deterministic, instant,
# and good enough that the app is genuinely useful with no API key.

# Phrases that tend to open a strong hook.
_HOOK_PATTERNS = [
    r"\bhere'?s (?:the|why|how|what)\b",
    r"\bthe (?:secret|truth|problem|reason|trick|mistake)\b",
    r"\bmost people\b",
    r"\bnobody (?:tells|talks about)\b",
    r"\bwhat (?:if|most|nobody)\b",
    r"\bthe biggest\b",
    r"\bi (?:was|used to) (?:wrong|think)\b",
    r"\blet me (?:tell|show)\b",
    r"\byou (?:need to|have to|should) (?:know|understand|hear)\b",
    r"\bthis (?:changed|is why|is how)\b",
    r"\bthe (?:one|only) thing\b",
    r"\bnever\b.{0,20}\bagain\b",
    r"\bturns out\b",
    r"\bcrazy (?:thing|part)\b",
    r"\bmy (?:advice|rule)\b",
]

# Words signalling a strong claim, contrast, or emotional beat.
_PUNCH_WORDS = {
    "actually", "literally", "insane", "crazy", "shocking", "surprising",
    "massive", "huge", "terrible", "brilliant", "incredible", "wrong",
    "mistake", "failed", "secret", "hack", "proof", "exactly", "guarantee",
    "million", "billion", "percent", "never", "always", "everyone", "nobody",
    "but", "however", "because", "instead", "versus",
}

_FILLER_WORDS = {"um", "uh", "erm", "mm", "hmm", "like", "you know", "i mean", "sort of"}

_SENTENCE_END = (".", "!", "?", "…")


def score_segments_heuristically(
    transcript: dict,
    n: int = 5,
    min_duration: int = 20,
    max_duration: int = 90,
    topic: Optional[str] = None,
) -> list[dict]:
    """
    Build and score candidate windows over the transcript.

    Candidates always start at a segment boundary and grow by whole segments
    until they fall inside the duration window, so cuts land on natural pauses.
    """
    segments = _usable_segments(transcript)
    if not segments:
        return []

    topic_terms = _topic_terms(topic)
    candidates: list[dict] = []

    for i in range(len(segments)):
        end_idx = i
        while end_idx < len(segments):
            start = segments[i]["start"]
            end = segments[end_idx]["end"]
            duration = end - start

            if duration < min_duration:
                end_idx += 1
                continue
            if duration > max_duration:
                break

            window = segments[i:end_idx + 1]
            candidates.append(_score_window(window, start, end, topic_terms))
            end_idx += 1

    if not candidates:
        # Video shorter than min_duration, or one long segment — take what exists.
        start = segments[0]["start"]
        end = min(segments[-1]["end"], start + max_duration)
        candidates.append(_score_window(segments, start, end, topic_terms))

    candidates.sort(key=lambda c: c["virality_score"], reverse=True)

    # Keep a spread across the video: allow only light overlap between picks.
    return _drop_overlaps(candidates, max_overlap=0.25)[:n]


def _usable_segments(transcript: dict) -> list[dict]:
    """Segments with valid timings and non-empty text, in order."""
    out: list[dict] = []
    for seg in transcript.get("segments", []):
        try:
            start = float(seg.get("start", 0.0))
            end = float(seg.get("end", 0.0))
        except (TypeError, ValueError):
            continue
        text = str(seg.get("text", "")).strip()
        if end <= start or not text:
            continue
        out.append({"start": start, "end": end, "text": text})
    out.sort(key=lambda s: s["start"])
    return out


def _topic_terms(topic: Optional[str]) -> set[str]:
    if not topic:
        return set()
    return {w for w in re.findall(r"[a-z0-9']+", topic.lower()) if len(w) > 2}


def _score_window(
    window: list[dict], start: float, end: float, topic_terms: set[str]
) -> dict:
    """Score one candidate window and build its clip metadata."""
    text = " ".join(s["text"] for s in window).strip()
    lowered = text.lower()
    words = re.findall(r"[a-z0-9']+", lowered)
    word_count = len(words) or 1
    duration = max(1.0, end - start)

    score = 40.0  # neutral baseline

    # Hook strength — weighted toward the opening line, which is what viewers hear
    # in the first seconds and what decides whether they keep watching.
    opening = window[0]["text"].lower()
    if any(re.search(p, opening) for p in _HOOK_PATTERNS):
        score += 16
    elif any(re.search(p, lowered) for p in _HOOK_PATTERNS):
        score += 7

    if opening.rstrip().endswith("?"):
        score += 8  # a question opener
    elif re.match(r"^(how|why|what|when|the|this|you|i|we|if|most|never)\b", opening):
        score += 4

    # Complete thought: starts a sentence, ends one.
    if text[:1].isupper():
        score += 3
    if text.rstrip().endswith(_SENTENCE_END):
        score += 7
    else:
        score -= 10  # trails off mid-sentence

    # Density of punchy language, capped so a rant doesn't dominate.
    punch = sum(1 for w in words if w in _PUNCH_WORDS)
    score += min(12.0, punch / word_count * 260)

    # Concrete numbers read as specific and credible.
    numbers = len(re.findall(r"\b\d[\d,.]*\s*(?:%|percent|k|x|million|billion)?\b", lowered))
    score += min(8.0, numbers * 2.0)

    # Questions inside the body keep the viewer leaning in.
    score += min(6.0, text.count("?") * 3.0)

    # Speech pacing: ~2.2-3.2 words/sec is natural, engaged delivery. Too slow
    # means pauses and dead air; too fast is usually a transcription artefact.
    wps = word_count / duration
    if 2.2 <= wps <= 3.2:
        score += 9
    elif 1.7 <= wps < 2.2 or 3.2 < wps <= 3.8:
        score += 4
    elif wps < 1.1:
        score -= 12  # long silences

    # Filler penalty.
    filler = sum(1 for w in words if w in _FILLER_WORDS)
    score -= min(10.0, filler / word_count * 180)

    # Dead air between segments inside the window.
    gaps = sum(
        max(0.0, window[i + 1]["start"] - window[i]["end"])
        for i in range(len(window) - 1)
    )
    if gaps > duration * 0.2:
        score -= 8

    # Duration sweet spot for short-form retention.
    if 25 <= duration <= 60:
        score += 6
    elif duration > 80:
        score -= 4

    # Topic relevance, when the user asked for one.
    if topic_terms:
        hits = sum(1 for w in set(words) if w in topic_terms)
        score += min(18.0, hits * 6.0) if hits else -14.0

    return {
        "start_time": start,
        "end_time": end,
        "virality_score": _clamp_score(_compress(score)),
        "reason": _build_reason(score, wps, punch, text),
        "suggested_caption": _build_caption(text),
        "hashtags": _suggest_hashtags(words, topic_terms),
        "hook_text": _build_hook(window[0]["text"]),
    }


def _compress(score: float) -> float:
    """
    Soften the top of the range.

    Raw scores can exceed 100, which would clamp every strong clip to the same
    value and destroy the ranking. Compressing above 75 keeps good clips
    distinguishable from great ones.
    """
    return score if score <= 75 else 75 + (score - 75) * 0.55



def _build_reason(score: float, wps: float, punch: int, text: str) -> str:
    bits = []
    if score >= 70:
        bits.append("Strong standalone moment")
    elif score >= 55:
        bits.append("Solid self-contained segment")
    else:
        bits.append("Usable segment")

    if text.rstrip().endswith(_SENTENCE_END):
        bits.append("ends on a complete thought")
    if punch >= 3:
        bits.append("punchy, opinionated language")
    if 2.2 <= wps <= 3.2:
        bits.append("steady delivery with little dead air")
    if "?" in text[:120]:
        bits.append("opens with a question")

    return f"{bits[0]} — {', '.join(bits[1:])}." if len(bits) > 1 else f"{bits[0]}."


def _build_caption(text: str) -> str:
    """First sentence, trimmed to caption length."""
    sentences = re.split(r"(?<=[.!?])\s+", text.strip())
    caption = sentences[0].strip() if sentences else text.strip()
    if len(caption) < 25 and len(sentences) > 1:
        caption = f"{caption} {sentences[1].strip()}"
    caption = re.sub(r"\s+", " ", caption)
    if len(caption) > 145:
        caption = caption[:142].rsplit(" ", 1)[0] + "…"
    return caption


def _build_hook(first_line: str) -> str:
    """A short on-screen title from the opening words."""
    cleaned = re.sub(r"^[^A-Za-z0-9]+", "", first_line.strip())
    words = cleaned.split()
    hook = " ".join(words[:6]).rstrip(",;:-")
    return hook[:60]


_STOPWORDS = {
    "the", "and", "that", "this", "with", "you", "your", "for", "are", "was",
    "have", "has", "but", "not", "they", "them", "there", "then", "than",
    "what", "when", "who", "how", "why", "its", "it's", "i'm", "don't",
    "can", "will", "just", "like", "get", "got", "one", "all", "about",
    "from", "were", "been", "being", "would", "could", "should", "very",
    "really", "know", "think", "going", "want", "make", "made", "because",
}


def _suggest_hashtags(words: list[str], topic_terms: set[str]) -> list[str]:
    """Pick the most frequent meaningful terms as tags, padded with defaults."""
    counts: dict[str, int] = {}
    for word in words:
        if len(word) < 4 or word in _STOPWORDS or word.isdigit():
            continue
        counts[word] = counts.get(word, 0) + 1

    ranked = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    tags = [f"#{w}" for w, _ in ranked[:2]]
    tags += [f"#{t}" for t in sorted(topic_terms)[:1]]

    for default in ("#shorts", "#viral", "#fyp"):
        if len(tags) >= 3:
            break
        tags.append(default)

    return _clean_hashtags(tags)[:3]


