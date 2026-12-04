"""Shared loop for writing a skill package (teacher v1, mentor v_k+1).

The package is teaching material for the student, never a solution: see PACKAGE_FORMAT and
forge.skill.validate() for the rules that enforce that.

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

The package is a course for a smaller, cheaper student model, not a solution. The student reads
it, then writes its OWN policy, alone, for maps it has never seen. Write it as tagged files:

<file path="SKILL.md">
Teaching material in compact Markdown, with these sections (as `##` headings, in this order):
- ## Mental model: what the task really is and what drives the score.
- ## Key concepts: the ideas a good policy is built on (for Overcooked, e.g. task allocation
  between the two players, handoffs over counters, avoiding deadlocks in corridors, pot timing,
  when to deliver versus cook).
- ## Decision principles: priorities and rules of thumb, stated generally enough to apply to
  unseen layouts.
- ## Common mistakes: failure modes, how to detect each one, and how to avoid it.
- ## Self-check: what the student should verify with run_dev before submitting.
- ## Tips (from v2 on): corrective tips written by the mentor from the student's practice.
</file>
<file path="validators.py">
Optional. Python defining a top-level `check(Policy, layout) -> list[str]`. It is run on the
student's policy every time the student calls run_dev: it may instantiate `Policy(layout)`,
build synthetic states with the API types and call the policy, and returns short messages
pointing out likely bugs (an empty list when nothing is wrong). It must never raise. It is
checked against working policies before the package is accepted. Same import rules as policies.
</file>
<file path="snippets/<name>.py">
Optional, 0 to {max_snippets} files. Each is a SHORT fragment (one helper function, one check),
at most {snippet_max_lines} non-blank lines. Snippets are shown to the student, never run.
</file>

Hard rules (a package that breaks any of them is rejected and you will be told why):
- No complete policy anywhere in the package: no `class Policy`, and nothing that defines
  {methods}, the method the environment calls. This applies to snippets, validators.py and
  every code block in SKILL.md. Do not paste, reconstruct or outline a full policy in code.
- Snippets are at most {snippet_max_lines} non-blank lines each, and the whole package holds at
  most {max_code_lines} non-blank lines of code (snippets + validators.py + SKILL.md code blocks).
- Snippets and validators.py must parse and use only the allowed imports.
- The whole rendered package must stay under {max_tokens} tokens.
- Teach what generalizes: everything must be read from the Layout; no hard-coded coordinates
  or map-specific tricks.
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
    new_tips: list[str] | None = None


ValidateFn = Callable[[dict[str, str], int], Awaitable[tuple[bool, str | None, dict[str, Any]]]]

_CHANGE_LOG = re.compile(r"<change_log>(.*?)</change_log>", re.S)
_NEW_TIPS = re.compile(r"<new_tips>(.*?)</new_tips>", re.S)


def parse_new_tips(text: str) -> list[str] | None:
    """Lines of the <new_tips> block (one tip per line, leading '-' or '*' stripped); None if absent."""
    m = _NEW_TIPS.search(text)
    if m is None:
        return None
    return [ln.strip().lstrip("-*").strip() for ln in m.group(1).splitlines() if ln.strip().lstrip("-*").strip()]


async def author(client: LLMClient, ctx: CallContext, *, model: str, effort: str, system: str,
                 first_user: str, validate_fn: ValidateFn, max_attempts: int,
                 max_new_tips: int | None = None, require_new_tips: bool = False) -> AuthorResult:
    """`require_new_tips` (mentor): the answer must hold a <new_tips> block with at most
    `max_new_tips` lines, checked before validation so a rejected answer costs no practice runs."""
    messages: list[dict[str, Any]] = [{"role": "user", "content": first_user}]
    attempts: list[Attempt] = []
    for n in range(1, max_attempts + 1):
        msg = await client.create(ctx, model=model, max_tokens=client.cfg.experiment.max_tokens,
                                  system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
                                  messages=messages, output_config={"effort": effort},
                                  # Incremental cache: the breakpoint moves to the newest block, so a
                                  # retry re-reads the earlier attempts from cache instead of paying full input.
                                  cache_control={"type": "ephemeral"})
        messages.append({"role": "assistant", "content": msg.content})
        if msg.stop_reason == "refusal":
            attempts.append(Attempt(n, False, "refusal"))
            return AuthorResult(None, None, attempts, refused=True)
        text = "".join(b.text for b in msg.content if b.type == "text")
        cl = _CHANGE_LOG.search(text)
        change_log = cl.group(1).strip() if cl else None
        new_tips = parse_new_tips(text)
        try:
            if msg.stop_reason == "max_tokens":
                raise SkillFormatError("your answer was cut off at the output limit; write a more compact package")
            files = parse_files(text)
            if require_new_tips and new_tips is None:
                raise SkillFormatError("no <new_tips> block; list each new or changed tip on its own line "
                                       "(write <new_tips></new_tips> if you changed none)")
            if require_new_tips and max_new_tips is not None and len(new_tips or []) > max_new_tips:
                raise SkillFormatError(f"<new_tips> lists {len(new_tips or [])} new or changed tips; the limit "
                                       f"is {max_new_tips} per version, so their effect can be measured. Keep "
                                       "the ones the traces support best")
        except SkillFormatError as e:
            fb = f"Your answer could not be used: {e}. Write the complete package again."
            attempts.append(Attempt(n, False, fb))
            messages.append({"role": "user", "content": fb})
            continue
        ok, fb, info = await validate_fn(files, n)
        if new_tips is not None:
            info = {**info, "new_tips": new_tips}
        attempts.append(Attempt(n, ok, fb, info))
        if ok:
            return AuthorResult(files, change_log, attempts, new_tips=new_tips)
        messages.append({"role": "user", "content": (fb or "Rejected.") + "\n\nWrite the complete package again."})
    return AuthorResult(None, None, attempts)
