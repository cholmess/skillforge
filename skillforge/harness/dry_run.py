"""Mock model for --dry-run: no network, no cost. Exercises the whole loop end to end.

Script per conversation: first turn calls run_dev with the env's dry-run policy, the next turn
submits it. Usage numbers are rough estimates from prompt length so B_docs / skill contexts
show up in the (flagged, zero-cost) ledger.
"""

from __future__ import annotations

import json
from typing import Any

from skillforge.harness import prompts
from skillforge.llm.client import estimate_tokens
from skillforge.llm.mock import MockTransport, make_message


def _prompt_chars(params: dict[str, Any]) -> int:
    return len(json.dumps(params.get("system", ""))) + len(json.dumps(params.get("messages", []), default=str))


def mock_transport(policy_code: str) -> MockTransport:
    def respond(params: dict[str, Any]):
        n_results = sum(
            1 for m in params["messages"] if m["role"] == "user" and isinstance(m["content"], list)
            for b in m["content"] if isinstance(b, dict) and b.get("type") == "tool_result"
        )
        name = prompts.RUN_DEV if n_results == 0 else prompts.SUBMIT
        content = [
            {"type": "text", "text": "Dry run: scripted response."},
            {"type": "tool_use", "id": f"toolu_dry_{n_results}", "name": name, "input": {"code": policy_code}},
        ]
        return make_message(model=params["model"], content=content, stop_reason="tool_use",
                            input_tokens=estimate_tokens("x" * _prompt_chars(params)), output_tokens=200)

    return MockTransport(respond)
