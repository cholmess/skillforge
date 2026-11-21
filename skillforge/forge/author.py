"""Shared loop for writing a skill package (teacher v1, mentor v_k+1).

One conversation per version, append-only: the model writes the package as tagged files; if
parsing, validation or the regression gate rejects it, the reasons go back as the next user
message, up to `forge.max_attempts`. No tools: the model writes text only.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from skillforge.forge.skill import SkillFormatError, parse_files
from skillforge.llm.client import CallContext, LLMClient

PACKAGE_FORMAT = """\
## Skill package format

Write the package as tagged files, and nothing else is required:

<file path="SKILL.md">
Strategies, decision procedures and common failure modes, in compact Markdown.
</file>
<file path="validators.py">
Python defining `check(Policy, layout) -> list[str]`. It is run on the student's policy every
time the student calls run_dev: it may instantiate `Policy(layout)`, build synthetic states
with the API types and call `action`, and returns short messages pointing out likely bugs
(an empty list when nothing is wrong). It must never raise. Same import rules as policies.
</file>
<file path="examples/<name>.py">
A complete, working policy (2 to 5 examples in total), each may have a short
examples/<name>.md note saying what it shows.
</file>

Rules:
- The student is a smaller, cheaper model. It reads this package, then writes its own policy
  for maps it has never seen. Teach what generalizes: read everything from the Layout, never
  hard-code coordinates or map-specific tricks.
- Be compact: the whole rendered package must stay under {max_tokens} tokens. Prefer decision
  procedures and code over prose.
- Every example must run within the policy rules and score well on the practice maps; the
  package is rejected otherwise and you will be told why.
"""


@dataclass
class Attempt:
    n: int
    ok: bool
    feedback: str | None
    info: dict[str, Any] = field(default_factory=dict)


@dataclass
class AuthorResult:
    files: dict[str, str] | None
    change_log: str | None
    attempts: list[Attempt]
    refused: bool = False


ValidateFn = Callable[[dict[str, str], int], Awaitable[tuple[bool, str | None, dict[str, Any]]]]

_CHANGE_LOG = re.compile(r"<change_log>(.*?)</change_log>", re.S)


async def author(client: LLMClient, ctx: CallContext, *, model: str, effort: str, system: str,
                 first_user: str, validate_fn: ValidateFn, max_attempts: int) -> AuthorResult:
    messages: list[dict[str, Any]] = [{"role": "user", "content": first_user}]
    attempts: list[Attempt] = []
    for n in range(1, max_attempts + 1):
        msg = await client.create(ctx, model=model, max_tokens=client.cfg.experiment.max_tokens,
                                  system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
                                  messages=messages, output_config={"effort": effort})
        messages.append({"role": "assistant", "content": msg.content})
        if msg.stop_reason == "refusal":
            attempts.append(Attempt(n, False, "refusal"))
            return AuthorResult(None, None, attempts, refused=True)
        text = "".join(b.text for b in msg.content if b.type == "text")
        cl = _CHANGE_LOG.search(text)
        change_log = cl.group(1).strip() if cl else None
        try:
            if msg.stop_reason == "max_tokens":
                raise SkillFormatError("your answer was cut off at the output limit; write a more compact package")
            files = parse_files(text)
        except SkillFormatError as e:
            fb = f"Your answer could not be used: {e}. Write the complete package again."
            attempts.append(Attempt(n, False, fb))
            messages.append({"role": "user", "content": fb})
            continue
        ok, fb, info = await validate_fn(files, n)
        attempts.append(Attempt(n, ok, fb, info))
        if ok:
            return AuthorResult(files, change_log, attempts)
        messages.append({"role": "user", "content": (fb or "Rejected.") + "\n\nWrite the complete package again."})
    return AuthorResult(None, None, attempts)
