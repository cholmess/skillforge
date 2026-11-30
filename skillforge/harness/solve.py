"""The shared solve loop: one model solves one instance. Every arm uses this exact loop.

Arms differ only in `ArmSpec` (model, effort, reference-material context). The model may call
`run_dev(code)` up to `max_tool_calls` times (dev seeds only) and ends with `submit(code)`.
Scoring on evaluation seeds happens outside this module (harness.runner), so nothing here can
see an evaluation seed.

Conversation rules (Fable 5.2 / Haiku 5.5):
  - tool_choice is `auto` (forced tool choice returns 400 on Fable 5.2); the prompt says when
    to call which tool, and one nudge is sent if the model stops without submitting;
  - history is append-only and every response's full `content` is sent back unchanged, so
    thinking blocks stay valid (editing earlier turns invalidates them);
  - `stop_reason == "refusal"` ends the solve; the result is invalid (refusal fallbacks are off).

If the model never calls submit, the final code is, in order: the last ```python block in
its last message, else the last code it passed to run_dev, else none (invalid, score 0).
`final_source` records which one was used.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
from dataclasses import asdict, dataclass, field
from typing import Any, Callable

from skillforge.arms import ArmSpec
from skillforge.envs.base import Environment, EvalResult, Instance
from skillforge.harness import prompts
from skillforge.llm.client import CallContext, LLMClient

ERROR_CHARS = 2000  # run_dev error text returned to the model


@dataclass
class DevCall:
    code_sha: str
    score: float
    valid: bool
    error_kind: str | None
    error: str | None
    metrics: dict[str, Any]
    validator_messages: list[str] | None = None


@dataclass
class SolveResult:
    arm: str
    snapshot: int | None
    env: str
    instance_id: str
    split: str
    model: str
    final_code: str | None
    final_source: str  # submit | final_text | last_run_dev | none | refusal | error
    dev_calls: list[DevCall] = field(default_factory=list)
    turns: int = 0
    stop_reasons: list[str | None] = field(default_factory=list)
    refused: bool = False
    nudged: bool = False
    cost_usd: float | None = 0.0
    usage: dict[str, int] = field(default_factory=dict)
    context_tokens: int | None = None
    error: str | None = None
    transcript: list[dict[str, Any]] = field(default_factory=list)

    def to_json(self) -> dict[str, Any]:
        return asdict(self)


def sha(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()[:16]


_PY_BLOCK = re.compile(r"```(?:python|py)?\s*\n(.*?)```", re.S)


def last_code_block(text: str) -> str | None:
    blocks = [b for b in _PY_BLOCK.findall(text) if "class Policy" in b]
    return blocks[-1] if blocks else None


def _dump(content: Any) -> Any:
    if isinstance(content, str):
        return content
    out = []
    for b in content:
        out.append(b.model_dump(mode="json", exclude_none=True) if hasattr(b, "model_dump") else b)
    return out


def dev_feedback(r: EvalResult, remaining: int, validator_messages: list[str] | None = None) -> str:
    """What run_dev returns to the model: score and errors on dev seeds, nothing else."""
    body: dict[str, Any] = {"score": r.score, "valid": r.valid}
    if r.error:
        body["error_kind"] = r.error_kind
        body["error"] = r.error[-ERROR_CHARS:]
    # Per-episode outcome only; no trajectories, no seeds.
    for k in ("soups_per_episode", "weighted_tardiness"):
        if k in r.metrics:
            body[k] = r.metrics[k]
    if validator_messages is not None:
        body["validator_messages"] = validator_messages
    body["run_dev_calls_remaining"] = remaining
    return json.dumps(body)


async def solve(
    client: LLMClient,
    env: Environment,
    inst: Instance,
    arm: ArmSpec,
    *,
    phase: str,
    eval_sem: asyncio.Semaphore,
    extra: dict[str, Any] | None = None,
    evaluate_dev: Callable[[str, Instance], EvalResult] | None = None,
) -> SolveResult:
    cfg = client.cfg
    ex = cfg.experiment
    n_dev = ex.max_tool_calls
    max_turns = n_dev + 3  # each run_dev, the submit, one nudge, one spare
    evaluate_dev = evaluate_dev or env.dev_evaluate

    system = prompts.system_prompt(env.api_docs(), arm.context, n_dev, list(ex.sandbox.allowed_imports))
    messages: list[dict[str, Any]] = [{"role": "user", "content": prompts.first_user_message(env.task_spec(inst))}]
    base = dict(
        model=arm.model,
        max_tokens=ex.max_tokens,
        system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
        tools=prompts.tools(),
        tool_choice={"type": "auto"},
        output_config={"effort": arm.effort},
        # Incremental cache: top-level cache_control puts a breakpoint on the last block of every
        # request, so each turn reads the whole previous conversation from cache and only the new
        # tool results are billed at the full input rate. History is append-only, so the prefix
        # stays byte-identical turn to turn.
        cache_control={"type": "ephemeral"},
    )
    ctx = CallContext(role=arm.role, arm=arm.name, phase=phase, instance_id=inst.instance_id,
                      run_id=client.run_id, extra={"snapshot": arm.snapshot, **(extra or {})})

    res = SolveResult(arm=arm.name, snapshot=arm.snapshot, env=env.name, instance_id=inst.instance_id,
                      split=inst.split, model=arm.model, final_code=None, final_source="none",
                      context_tokens=arm.context_tokens)
    usage = {"input_tokens": 0, "output_tokens": 0, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}
    cost: float | None = 0.0
    last_text = ""
    last_dev_code: str | None = None
    remaining = n_dev

    try:
        for _ in range(max_turns):
            msg = await client.create(ctx, messages=messages, **base)
            res.turns += 1
            res.stop_reasons.append(msg.stop_reason)
            for k in usage:
                usage[k] += getattr(msg.usage, k, 0) or 0
            c = client.cost_of(msg.model or arm.model, msg.usage)
            cost = None if (cost is None or c is None) else cost + c
            messages.append({"role": "assistant", "content": msg.content})

            if msg.stop_reason == "refusal":
                res.refused = True
                res.final_source = "refusal"
                break

            text = "".join(b.text for b in msg.content if b.type == "text")
            if text:
                last_text = text
            tool_uses = [b for b in msg.content if b.type == "tool_use"]
            if not tool_uses:
                if not res.nudged:
                    res.nudged = True
                    messages.append({"role": "user", "content": prompts.NUDGE})
                    continue
                break

            truncated = msg.stop_reason == "max_tokens"
            results: list[dict[str, Any]] = []
            submitted = False
            for tu in tool_uses:
                code = tu.input.get("code") if isinstance(tu.input, dict) else None
                if truncated or not isinstance(code, str):
                    why = "output was cut off at max_tokens" if truncated else "input must be {\"code\": string}"
                    results.append(_tool_result(tu.id, f"error: {why}; send the complete code again", True))
                    continue
                if tu.name == prompts.SUBMIT:
                    res.final_code, res.final_source = code, "submit"
                    submitted = True
                    break
                if tu.name == prompts.RUN_DEV:
                    last_dev_code = code
                    if remaining <= 0:
                        results.append(_tool_result(tu.id, prompts.BUDGET_EXHAUSTED, True))
                        continue
                    remaining -= 1
                    async with eval_sem:
                        r = await asyncio.to_thread(evaluate_dev, code, inst)
                    vmsgs = None
                    if arm.validators is not None and hasattr(env, "run_validators"):
                        async with eval_sem:
                            vmsgs = await asyncio.to_thread(env.run_validators, code, inst, arm.validators)
                    res.dev_calls.append(DevCall(sha(code), r.score, r.valid, r.error_kind,
                                                 (r.error or None) and r.error[-ERROR_CHARS:], r.metrics, vmsgs))
                    results.append(_tool_result(tu.id, dev_feedback(r, remaining, vmsgs), False))
                else:
                    results.append(_tool_result(tu.id, f"error: unknown tool {tu.name!r}", True))
            if submitted:
                break
            messages.append({"role": "user", "content": results})
    except Exception as e:  # spend limit, API error after retries, ...: recorded, then re-raised
        res.error = f"{type(e).__name__}: {e}"
        res.final_source = "error"
        res.usage, res.cost_usd = usage, cost
        res.transcript = [{"role": m["role"], "content": _dump(m["content"])} for m in messages]
        raise SolveError(res) from e

    if res.final_code is None and not res.refused:
        block = last_code_block(last_text)
        if block is not None:
            res.final_code, res.final_source = block, "final_text"
        elif last_dev_code is not None:
            res.final_code, res.final_source = last_dev_code, "last_run_dev"
    res.usage, res.cost_usd = usage, cost
    res.transcript = [{"role": "system", "content": system}] + [
        {"role": m["role"], "content": _dump(m["content"])} for m in messages
    ]
    return res


def _tool_result(tool_use_id: str, text: str, is_error: bool) -> dict[str, Any]:
    out: dict[str, Any] = {"type": "tool_result", "tool_use_id": tool_use_id, "content": text}
    if is_error:
        out["is_error"] = True
    return out


class SolveError(RuntimeError):
    """A solve aborted (e.g. spend limit). Carries the partial result for logging."""

    def __init__(self, partial: SolveResult):
        super().__init__(partial.error)
        self.partial = partial
