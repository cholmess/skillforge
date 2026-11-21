"""Mock transport for --dry-run and tests. Never touches the network."""

from __future__ import annotations

import itertools
from typing import Any, Callable

from anthropic.types import Message

_ids = itertools.count(1)


def make_message(
    *,
    model: str,
    content: list[dict[str, Any]] | None = None,
    stop_reason: str = "end_turn",
    input_tokens: int = 100,
    output_tokens: int = 50,
    cache_creation_input_tokens: int = 0,
    cache_read_input_tokens: int = 0,
) -> Message:
    return Message.model_validate(
        {
            "id": f"msg_mock_{next(_ids)}",
            "type": "message",
            "role": "assistant",
            "model": model,
            "content": content if content is not None else [{"type": "text", "text": "ok"}],
            "stop_reason": stop_reason,
            "stop_sequence": None,
            "usage": {
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "cache_creation_input_tokens": cache_creation_input_tokens,
                "cache_read_input_tokens": cache_read_input_tokens,
            },
        }
    )


class MockTransport:
    """Calls `responder(params)` to build each reply; records every request it saw."""

    def __init__(self, responder: Callable[[dict[str, Any]], Message] | None = None):
        self.requests: list[dict[str, Any]] = []
        self._responder = responder or (lambda p: make_message(model=p["model"]))

    async def __call__(self, params: dict[str, Any]) -> Message:
        # Snapshot: callers keep appending to the same messages list (the real SDK serializes
        # at call time), so store what this request actually contained.
        if "messages" in params:
            params = {**params, "messages": list(params["messages"])}
        self.requests.append(params)
        result = self._responder(params)
        if isinstance(result, BaseException):
            raise result
        return result
