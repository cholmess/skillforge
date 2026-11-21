"""Prompt text shared by every arm. Arms differ ONLY in the optional reference-material block.

Order is chosen for prompt caching: instructions + API docs + arm context form a prefix that
is identical for every instance an arm solves; the per-instance task spec goes in the first
user message.
"""

from __future__ import annotations

from typing import Any

RUN_DEV = "run_dev"
SUBMIT = "submit"

_CODE_SCHEMA = {
    "type": "object",
    "properties": {"code": {"type": "string", "description": "Complete Python source defining class Policy."}},
    "required": ["code"],
    "additionalProperties": False,
}


def tools() -> list[dict[str, Any]]:
    return [
        {
            "name": RUN_DEV,
            "description": (
                "Run your policy on this instance with development seeds and get the score, "
                "per-episode results and any error. Development seeds are never the seeds used "
                "for final scoring. Each call uses one unit of your run_dev budget."
            ),
            "input_schema": _CODE_SCHEMA,
            "strict": True,
        },
        {
            "name": SUBMIT,
            "description": (
                "Submit your final policy. This ends the task; the submitted code is scored on "
                "held-out seeds you cannot see. Call it exactly once."
            ),
            "input_schema": _CODE_SCHEMA,
            "strict": True,
        },
    ]


def system_prompt(api_docs: str, context: str | None, max_tool_calls: int, allowed_imports: list[str]) -> str:
    parts = [
        "You write Python policies for a simulated environment. You never act step by step: "
        "you write a `Policy` class, and the environment runs it.",
        "",
        "## How to work",
        f"- You can call `{RUN_DEV}(code)` at most {max_tool_calls} times to test a policy on this "
        "instance with development seeds. It returns the score and any error.",
        f"- When you are done, call `{SUBMIT}(code)` with your final, complete policy. Only the "
        "submitted code is scored, on held-out seeds.",
        "- The policy runs in a sandbox with no file, network or process access. Allowed imports: "
        + ", ".join(allowed_imports) + ", and the environment API module named in the docs. "
        "A crash, timeout, illegal action or disallowed import scores 0.",
        "",
        "## Environment API",
        api_docs.strip(),
    ]
    if context:
        parts += ["", "## Reference material", context.strip()]
    return "\n".join(parts) + "\n"


def first_user_message(task_spec: str) -> str:
    return task_spec.strip() + f"\n\nTest with `{RUN_DEV}` as needed, then call `{SUBMIT}` with your final policy."


NUDGE = f"You have not submitted. Call `{SUBMIT}` now with your complete final policy."
BUDGET_EXHAUSTED = f"run_dev budget exhausted. Call `{SUBMIT}` with your final policy."
