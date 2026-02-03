from typing import Any

from .ai_openai import suggestions_from_deltas


def generate_suggestions(context: dict[str, Any], deltas: list[dict[str, Any]]) -> dict[str, Any]:
    return suggestions_from_deltas(context=context, deltas=deltas)
