"""Request-local conversation context; never persisted as knowledge or session state."""

from __future__ import annotations

import json
from typing import Any, Sequence

MAX_HISTORY_CHARS = 4000
MAX_EXCHANGES = 3


def bounded_history(messages: Sequence[dict[str, str]]) -> list[dict[str, str]]:
    """Keep recent complete user/assistant pairs within a serialized character budget.

    System/tool messages, incomplete exchanges and oversized pairs are excluded.
    No partial command or fabricated role is introduced by truncation.
    """
    pairs = []
    for index in range(0, len(messages) - 1):
        user, assistant = messages[index:index + 2]
        if user.get("role") == "user" and assistant.get("role") == "assistant":
            pair = [{"role": m["role"], "content": str(m.get("content", ""))}
                    for m in (user, assistant)]
            if all(m["content"].strip() for m in pair):
                pairs.append(pair)
    selected: list[dict[str, str]] = []
    for pair in reversed(pairs[-MAX_EXCHANGES:]):
        candidate = pair + selected
        if len(json.dumps(candidate, ensure_ascii=False)) > MAX_HISTORY_CHARS:
            break
        selected = candidate
    return selected


def request_context(value: str | dict[str, Any]) -> dict[str, Any]:
    """Normalize legacy string calls and the gateway's bounded multi-turn payload."""
    if isinstance(value, str):
        return {"question": value, "history": []}
    return {"question": str(value["question"]), "history": bounded_history(value.get("history", []))}


def retrieval_query(request: dict[str, Any]) -> str:
    """Use user turns only for follow-up retrieval; assistant assertions are not evidence."""
    question = request["question"]
    history = request.get("history", [])
    if not history:
        return question
    previous = next((m["content"] for m in reversed(history) if m["role"] == "user"), "")
    return f"{question}\nPrevious user question: {previous[-1000:]}"
