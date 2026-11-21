"""The single client wrapper every API call goes through.

Responsibilities:
  - concurrency limit (asyncio.Semaphore)
  - retry with exponential backoff + jitter on 429 / 529 / 5xx / connection errors
  - cost computation from config prices (never hardcoded)
  - one JSON line per call in runs/calls.jsonl (model, role, arm, phase, instance, seed,
    tokens, latency, cost, stop_reason, request id, attempts, error)
  - a global spend guard: the ledger total (all past runs + this one) may not exceed
    runtime.max_usd. Once exceeded, every further call raises SpendLimitExceeded.

The actual HTTP call is a pluggable `transport` so dry runs and tests never touch the network.
"""

from __future__ import annotations

import asyncio
import json
import random
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable

import anthropic
from anthropic.types import Message

from skillforge.config import Config
from skillforge.llm.pricing import compute_cost

Transport = Callable[[dict[str, Any]], Awaitable[Message]]
TokenCounter = Callable[[dict[str, Any]], Awaitable[int]]  # count_tokens params -> input_tokens

RETRYABLE = (
    anthropic.RateLimitError,
    anthropic.InternalServerError,  # includes 529 overloaded
    anthropic.APIConnectionError,  # includes timeouts
)


class SpendLimitExceeded(RuntimeError):
    pass


class PricingMissing(RuntimeError):
    pass


@dataclass(frozen=True)
class CallContext:
    role: str  # teacher | mentor | student | competitor
    arm: str | None = None  # A | B_docs | C0 | C1 | D | None (forge roles)
    phase: str = "dev"  # practice | test | forge | dry_run | dev
    instance_id: str | None = None
    seed: int | None = None
    run_id: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)  # e.g. {"snapshot": 3, "repeat": 0}


@dataclass
class CallRecord:
    ts: str
    run_id: str
    call_id: str
    model: str
    role: str
    arm: str | None
    phase: str
    instance_id: str | None
    seed: int | None
    input_tokens: int = 0
    output_tokens: int = 0
    cache_creation_input_tokens: int = 0
    cache_read_input_tokens: int = 0
    latency_s: float = 0.0
    cost_usd: float | None = 0.0
    stop_reason: str | None = None
    request_id: str | None = None
    attempts: int = 0
    dry_run: bool = False
    error: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)


def estimate_tokens(text: str) -> int:
    """Rough offline estimate (about 3.5 characters per token). Dry runs and tests only."""
    return max(1, round(len(text) / 3.5))


def _sdk_counter(client: anthropic.AsyncAnthropic) -> TokenCounter:
    async def count(params: dict[str, Any]) -> int:
        r = await client.messages.count_tokens(**params)
        return r.input_tokens

    return count


def _sdk_transport(client: anthropic.AsyncAnthropic) -> Transport:
    async def send(params: dict[str, Any]) -> Message:
        # Streaming avoids HTTP timeouts on long Fable turns; we only need the final message.
        async with client.messages.stream(**params) as stream:
            return await stream.get_final_message()

    return send


class LLMClient:
    def __init__(
        self,
        cfg: Config,
        *,
        transport: Transport | None = None,
        dry_run: bool = False,
        ledger_path: Path | None = None,
        run_id: str | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        token_counter: TokenCounter | None = None,
    ):
        self.cfg = cfg
        self.dry_run = dry_run
        self.run_id = run_id or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:6]
        self.ledger_path = ledger_path or cfg.runs_dir / "calls.jsonl"
        self.ledger_path.parent.mkdir(parents=True, exist_ok=True)
        self._sem = asyncio.Semaphore(cfg.runtime.concurrency)
        self._lock = asyncio.Lock()
        self._sleep = sleep
        self.spent_before = self._ledger_total()
        self.spent_this_run = 0.0

        if transport is None:
            if dry_run:
                raise ValueError("dry_run requires an explicit (mock) transport")
            models = [cfg.experiment.teacher_model, cfg.experiment.student_model]
            missing = cfg.missing_prices(models)
            if missing:
                raise PricingMissing(
                    f"Fill in pricing in config.yaml before a real run. Missing: {missing}"
                )
            sdk = anthropic.AsyncAnthropic(
                max_retries=0,  # retries are ours, so every attempt is counted and logged
                timeout=cfg.runtime.request_timeout_s,
            )
            transport = _sdk_transport(sdk)
            token_counter = token_counter or _sdk_counter(sdk)
        self._transport = transport
        # Without the real API (dry runs, tests) tokens are estimated; the estimate is flagged
        # in the ledger so it can never be mistaken for a measured count.
        self._counter = token_counter

    # ---- spend accounting -------------------------------------------------

    def _ledger_total(self) -> float:
        if not self.ledger_path.exists():
            return 0.0
        total = 0.0
        with open(self.ledger_path) as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                rec = json.loads(line)
                if not rec.get("dry_run") and rec.get("cost_usd"):
                    total += rec["cost_usd"]
        return total

    @property
    def total_spent(self) -> float:
        return self.spent_before + self.spent_this_run

    def _check_budget(self) -> None:
        if self.dry_run:
            return
        if self.total_spent >= self.cfg.runtime.max_usd:
            raise SpendLimitExceeded(
                f"spent ${self.total_spent:.4f} >= max_usd ${self.cfg.runtime.max_usd:.2f}"
            )

    def _cost(self, model: str, usage: Any) -> float | None:
        price = self.cfg.pricing.get(model)
        try:
            if price is None:
                raise ValueError(f"no pricing entry for {model}")
            return compute_cost(
                price,
                input_tokens=usage.input_tokens or 0,
                output_tokens=usage.output_tokens or 0,
                cache_creation_input_tokens=usage.cache_creation_input_tokens or 0,
                cache_read_input_tokens=usage.cache_read_input_tokens or 0,
            )
        except ValueError:
            if self.dry_run:
                return None  # dry runs may run with blank prices
            raise

    def cost_of(self, model: str, usage: Any) -> float | None:
        """Cost of one response's usage at config prices (None in a dry run without prices)."""
        return self._cost(model, usage)

    async def _append(self, rec: CallRecord) -> None:
        async with self._lock:
            with open(self.ledger_path, "a") as f:
                f.write(json.dumps(asdict(rec), sort_keys=True) + "\n")

    # ---- the call ---------------------------------------------------------

    async def create(self, ctx: CallContext, **params: Any) -> Message:
        """Send one Messages API request. `params` go to messages.create unchanged."""
        if "model" not in params:
            raise ValueError("model is required")
        if self.cfg.experiment.refusal_fallbacks is False and "fallbacks" in params:
            raise ValueError("refusal fallbacks are disabled by config (they would contaminate arm D)")
        self._check_budget()

        rec = CallRecord(
            ts=datetime.now(timezone.utc).isoformat(),
            run_id=ctx.run_id or self.run_id,
            call_id=uuid.uuid4().hex,
            model=params["model"],
            role=ctx.role,
            arm=ctx.arm,
            phase=ctx.phase,
            instance_id=ctx.instance_id,
            seed=ctx.seed,
            dry_run=self.dry_run,
            extra=dict(ctx.extra),
        )

        rt = self.cfg.runtime
        async with self._sem:
            t0 = time.monotonic()
            msg: Message | None = None
            last_exc: BaseException | None = None
            for attempt in range(1, rt.max_retries + 2):
                rec.attempts = attempt
                try:
                    msg = await self._transport(params)
                    break
                except RETRYABLE as e:
                    last_exc = e
                    if attempt > rt.max_retries:
                        break
                    delay = min(rt.backoff_base_s * 2 ** (attempt - 1), rt.backoff_max_s)
                    retry_after = _retry_after(e)
                    if retry_after is not None:
                        delay = max(delay, retry_after)
                    await self._sleep(delay * (0.5 + random.random() / 2))
                except Exception as e:  # non-retryable: log and re-raise
                    last_exc = e
                    break
            rec.latency_s = round(time.monotonic() - t0, 3)

        if msg is None:
            assert last_exc is not None
            rec.error = f"{type(last_exc).__name__}: {last_exc}"
            rec.cost_usd = 0.0
            await self._append(rec)
            raise last_exc

        u = msg.usage
        rec.input_tokens = u.input_tokens or 0
        rec.output_tokens = u.output_tokens or 0
        rec.cache_creation_input_tokens = u.cache_creation_input_tokens or 0
        rec.cache_read_input_tokens = u.cache_read_input_tokens or 0
        rec.stop_reason = msg.stop_reason
        rec.request_id = getattr(msg, "_request_id", None) or msg.id
        rec.cost_usd = self._cost(msg.model or params["model"], u)
        if rec.cost_usd is not None and not self.dry_run:
            self.spent_this_run += rec.cost_usd
        await self._append(rec)
        return msg


    async def count_text_tokens(self, ctx: CallContext, model: str, text: str) -> int:
        """Tokens `text` adds to a prompt for `model`: count(system=text) - count(no system).

        Uses the free count_tokens endpoint (logged with cost 0). Without a real counter
        (dry runs, tests) it falls back to `estimate_tokens` and marks the record estimated.
        """
        probe = [{"role": "user", "content": "."}]
        rec = CallRecord(
            ts=datetime.now(timezone.utc).isoformat(), run_id=ctx.run_id or self.run_id,
            call_id=uuid.uuid4().hex, model=model, role=ctx.role, arm=ctx.arm, phase=ctx.phase,
            instance_id=ctx.instance_id, seed=ctx.seed, dry_run=self.dry_run, cost_usd=0.0,
            extra={**ctx.extra, "kind": "count_tokens"},
        )
        t0 = time.monotonic()
        if self._counter is None:
            n = estimate_tokens(text)
            rec.extra["estimated"] = True
        else:
            async with self._sem:
                with_text = await self._counter({"model": model, "system": text, "messages": probe})
                without = await self._counter({"model": model, "messages": probe})
            n = with_text - without
            rec.input_tokens = with_text + without
        rec.latency_s = round(time.monotonic() - t0, 3)
        rec.extra["text_tokens"] = n
        await self._append(rec)
        return n


def _retry_after(e: BaseException) -> float | None:
    resp = getattr(e, "response", None)
    if resp is None:
        return None
    try:
        v = resp.headers.get("retry-after")
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None
