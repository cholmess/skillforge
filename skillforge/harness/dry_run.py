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


DRY_VALIDATORS = """\
def check(Policy, layout):
    Policy(layout)  # constructing the policy must not fail
    return []
"""


DRY_SNIPPET = """\
def manhattan(a, b):
    return abs(a[0] - b[0]) + abs(a[1] - b[1])
"""

DRY_SKILL_MD = """\
# Dry-run skill

Placeholder written by the mock model; carries no strategy.

## Mental model
(placeholder)

## Key concepts
(placeholder)

## Decision principles
(placeholder)

## Common mistakes
(placeholder)

## Self-check
(placeholder)

## Tips
(placeholder)"""


def _package_text(policy_code: str) -> str:
    """What the mock teacher/mentor writes: a minimal package that passes validation. It is
    teaching material only: `policy_code` (the mock's own practice policy) is NOT included."""
    files = {
        "SKILL.md": DRY_SKILL_MD,
        "validators.py": DRY_VALIDATORS,
        "snippets/distance.py": DRY_SNIPPET,
    }
    body = "\n".join(f'<file path="{p}">\n{t}\n</file>' for p, t in files.items())
    return body + "\n<change_log>dry run: no change</change_log>\n<new_tips></new_tips>"


def mock_transport(policy_code: str) -> MockTransport:
    def respond(params: dict[str, Any]):
        if "tools" not in params:  # teacher / mentor writing a skill package
            return make_message(model=params["model"], content=[{"type": "text", "text": _package_text(policy_code)}],
                                stop_reason="end_turn",
                                input_tokens=estimate_tokens("x" * _prompt_chars(params)), output_tokens=3000)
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
