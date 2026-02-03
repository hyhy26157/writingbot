import json
import os
from typing import Any

from openai import OpenAI
from pydantic import BaseModel, Field


def _client() -> OpenAI:
    return OpenAI(api_key=os.environ.get("OPENAI_API_KEY"))


def _model() -> str:
    # Structured outputs are supported on GPT-4o and later.
    return os.environ.get("OPENAI_MODEL", "gpt-4o-mini")

class Suggestion(BaseModel):
    type: str
    severity: str = Field(pattern="^(info|warning|critical)$")
    message: str
    rationale: str
    action: str
    evidence: str


class SuggestionsResponse(BaseModel):
    suggestions: list[Suggestion]


def _shrink_deltas(deltas: list[dict[str, Any]], *, max_ops_per_delta: int = 3) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for d in deltas:
        delta = d.get("delta") or {}
        ops = delta.get("ops") or []
        ops_small = []
        for op in ops[: max(0, int(max_ops_per_delta))]:
            ops_small.append(
                {
                    "tag": op.get("tag"),
                    "from_excerpt": op.get("from_excerpt", ""),
                    "to_excerpt": op.get("to_excerpt", ""),
                }
            )
        out.append(
            {
                "snapshot_id": d.get("snapshot_id"),
                "prev_snapshot_id": d.get("prev_snapshot_id"),
                "created_at": d.get("created_at"),
                "changed": bool(d.get("changed")),
                "delta": {"type": delta.get("type"), "ratio": delta.get("ratio"), "ops": ops_small},
            }
        )
    return out


def suggestions_from_deltas(
    *,
    context: dict[str, Any],
    deltas: list[dict[str, Any]],
    max_output_tokens: int = 700,
) -> dict[str, Any]:
    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        raise RuntimeError("OPENAI_API_KEY is not set on the server")

    payload = {
        "summaries": context.get("summaries", []),
        "recent_deltas": _shrink_deltas(deltas),
        "latest_snapshot": (context.get("snapshots", [])[-1] if context.get("snapshots") else None),
    }

    instructions = (
        "You are WRITINGBOT, a writing assistant.\n"
        "You MUST base recommendations on the provided snapshot-to-snapshot deltas and summaries.\n"
        "Avoid generic advice; each suggestion must reference evidence from the deltas (or summary).\n"
        "If the user is mostly thinking (few changes), suggest planning moves (outline, next paragraph goal).\n"
        "Keep each message concise.\n"
    )

    client = _client()
    resp = client.responses.parse(
        model=_model(),
        instructions=instructions,
        input=[
            {
                "role": "user",
                "content": "Generate writing suggestions using ONLY this data (JSON):\n"
                + json.dumps(payload, ensure_ascii=False),
            }
        ],
        text_format=SuggestionsResponse,
        max_output_tokens=max(200, min(int(max_output_tokens), 2000)),
    )

    parsed = getattr(resp, "output_parsed", None)
    if parsed is None:
        try:
            parsed = resp.output[0].content[0].parsed  # type: ignore[attr-defined]
        except Exception:
            parsed = None

    if parsed is not None:
        return parsed.model_dump()

    text = getattr(resp, "output_text", "") or ""
    if not text.strip():
        raise RuntimeError("OpenAI returned no output")
    return SuggestionsResponse.model_validate_json(text).model_dump()
