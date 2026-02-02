import re
from collections import Counter
from typing import Any


_SENTENCE_SPLIT_RE = re.compile(r"[.!?]+")
_WORD_RE = re.compile(r"[A-Za-z']+")

_STOPWORDS = {
    "the",
    "a",
    "an",
    "and",
    "or",
    "but",
    "to",
    "of",
    "in",
    "on",
    "for",
    "with",
    "as",
    "at",
    "by",
    "is",
    "are",
    "was",
    "were",
    "be",
    "been",
    "being",
    "it",
    "this",
    "that",
    "these",
    "those",
    "i",
    "you",
    "we",
    "they",
    "he",
    "she",
    "them",
    "him",
    "her",
    "my",
    "your",
    "our",
    "their",
}


def generate_suggestions(context: dict[str, Any]) -> dict[str, Any]:
    snapshots = context.get("snapshots", [])
    latest = snapshots[-1] if snapshots else None
    latest_text = (latest or {}).get("plain_text") or ""

    suggestions: list[dict[str, Any]] = []
    if not latest_text.strip():
        return {
            "suggestions": [
                {
                    "type": "empty",
                    "severity": "info",
                    "message": "Start writing—snapshots will also capture thinking time.",
                }
            ]
        }

    ast = (latest or {}).get("ast") or {}
    blocks = ast.get("blocks") or []
    has_heading = any(b.get("type") == "heading" for b in blocks)
    if not has_heading:
        suggestions.append(
            {
                "type": "structure",
                "severity": "info",
                "message": "Consider adding a heading (H1/H2) to clarify the current section’s purpose.",
            }
        )

    sentences = [s.strip() for s in _SENTENCE_SPLIT_RE.split(latest_text) if s.strip()]
    if sentences:
        avg_len = sum(len(_WORD_RE.findall(s)) for s in sentences) / max(1, len(sentences))
        if avg_len > 25:
            suggestions.append(
                {
                    "type": "readability",
                    "severity": "info",
                    "message": f"Average sentence length is ~{avg_len:.0f} words; consider shortening for clarity.",
                }
            )

    words = [w.lower() for w in _WORD_RE.findall(latest_text)]
    content_words = [w for w in words if w not in _STOPWORDS and len(w) > 2]
    if content_words:
        top = Counter(content_words).most_common(5)
        repeats = [(w, c) for (w, c) in top if c >= 6]
        if repeats:
            w, c = repeats[0]
            suggestions.append(
                {
                    "type": "style",
                    "severity": "info",
                    "message": f"“{w}” appears {c} times; consider varying wording or tightening repetitions.",
                }
            )

    fillers = {"very", "really", "just", "quite", "basically", "actually"}
    filler_hits = [w for w in words if w in fillers]
    if len(filler_hits) >= 5:
        suggestions.append(
            {
                "type": "style",
                "severity": "info",
                "message": "You’re using several filler words (e.g., very/really/just). Cutting a few can sharpen tone.",
            }
        )

    long_paragraphs = 0
    for b in blocks:
        if b.get("type") != "paragraph":
            continue
        paragraph_text = " ".join((i.get("text") or "") for i in (b.get("inlines") or []))
        if len(_WORD_RE.findall(paragraph_text)) >= 180:
            long_paragraphs += 1
    if long_paragraphs:
        suggestions.append(
            {
                "type": "structure",
                "severity": "info",
                "message": f"{long_paragraphs} paragraph(s) are quite long; consider splitting to improve scanability.",
            }
        )

    if not suggestions:
        suggestions.append({"type": "ok", "severity": "info", "message": "No obvious issues detected; keep going."})

    return {"suggestions": suggestions}

