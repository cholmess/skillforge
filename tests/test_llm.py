from __future__ import annotations

import asyncio
import json

import anthropic
import httpx2
import pytest

from skillforge.config import ModelPrice
from skillforge.llm import CallContext, LLMClient, PricingMissing, SpendLimitExceeded, compute_cost
from skillforge.llm.mock import MockTransport, make_message

HAIKU = "claude-haiku-5-5"
FABLE = "claude-fable-5-2"


def ledger(cfg) -> list[dict]:
    p = cfg.runs_dir / "calls.jsonl"
    return [json.loads(l) for l in p.read_text().splitlines() if l.strip()]


async def _nosleep(_s: float) -> None:
    return None


async def test_cost_is_logged_with_all_fields(cfg):
    t = MockTransport(lambda p: make_message(model=p["model"], input_tokens=1000, output_tokens=200,
                                             cache_creation_input_tokens=500, cache_read_input_tokens=2000))
    client = LLMClient(cfg, transport=t, run_id="r1")
    ctx = CallContext(role="student", arm="C1", phase="practice", instance_id="oc-p-3", seed=1003)
    await client.create(ctx, model=HAIKU, max_tokens=10, messages=[{"role": "user", "content": "hi"}])

    [rec] = ledger(cfg)
    expected = (1000 * 0.1 + 200 * 0.5 + 500 * 0.125 + 2000 * 0.01) / 1e6
    assert rec["cost_usd"] == pytest.approx(expected)
    for k, v in dict(model=HAIKU, role="student", arm="C1", phase="practice", instance_id="oc-p-3",
                     seed=1003, input_tokens=1000, output_tokens=200, cache_creation_input_tokens=500,
                     cache_read_input_tokens=2000, run_id="r1", attempts=1, stop_reason="end_turn",
                     error=None).items():
        assert rec[k] == v, k
    assert rec["latency_s"] >= 0
    assert client.total_spent == pytest.approx(expected)


def test_long_context_tier_pricing(cfg):
    price = cfg.pricing[HAIKU]
    short = compute_cost(price, input_tokens=100_000, output_tokens=1000)
    long = compute_cost(price, input_tokens=100_001, output_tokens=1000)
    assert short == pytest.approx((100_000 * 0.1 + 1000 * 0.5) / 1e6)
    assert long == pytest.approx((100_001 * 0.5 + 1000 * 2.5) / 1e6)
    # cache reads count toward the threshold
    assert compute_cost(price, input_tokens=10, output_tokens=0, cache_read_input_tokens=100_000) == \
        pytest.approx((10 * 0.5 + 100_000 * 0.05) / 1e6)


def test_missing_price_raises():
    with pytest.raises(ValueError):
        compute_cost(ModelPrice(input=1.0), input_tokens=1, output_tokens=1)


async def test_spend_guard_aborts_once_exceeded(cfg):
    cfg.runtime.max_usd = 0.01
    # each call: 1000 in + 1000 out on Fable = 0.048 USD
    t = MockTransport(lambda p: make_message(model=p["model"], input_tokens=1000, output_tokens=1000))
    client = LLMClient(cfg, transport=t)
    ctx = CallContext(role="competitor", arm="D")
    await client.create(ctx, model=FABLE, max_tokens=10, messages=[])
    with pytest.raises(SpendLimitExceeded):
        await client.create(ctx, model=FABLE, max_tokens=10, messages=[])
    assert len(t.requests) == 1  # the blocked call never reached the transport


async def test_spend_guard_counts_previous_runs(cfg):
    cfg.runtime.max_usd = 0.05
    t = MockTransport(lambda p: make_message(model=p["model"], input_tokens=1000, output_tokens=1000))
    await LLMClient(cfg, transport=t).create(CallContext(role="teacher"), model=FABLE, max_tokens=1, messages=[])
    second = LLMClient(cfg, transport=t)  # new process/run reading the same ledger
    assert second.spent_before == pytest.approx(0.048)
    await second.create(CallContext(role="teacher"), model=FABLE, max_tokens=1, messages=[])
    with pytest.raises(SpendLimitExceeded):
        await LLMClient(cfg, transport=t).create(CallContext(role="teacher"), model=FABLE, max_tokens=1, messages=[])


async def test_dry_run_with_blank_prices_logs_null_cost(cfg):
    cfg.pricing = {}
    client = LLMClient(cfg, transport=MockTransport(), dry_run=True)
    await client.create(CallContext(role="student", phase="dry_run"), model=HAIKU, max_tokens=1, messages=[])
    [rec] = ledger(cfg)
    assert rec["dry_run"] is True and rec["cost_usd"] is None


def test_real_run_refuses_without_prices(cfg):
    cfg.pricing = {}
    with pytest.raises(PricingMissing):
        LLMClient(cfg)


def _rate_limit() -> anthropic.RateLimitError:
    req = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    return anthropic.RateLimitError("rate limited", response=httpx2.Response(429, request=req), body=None)


async def test_retries_on_rate_limit_then_logs_attempts(cfg):
    calls = {"n": 0}

    def responder(p):
        calls["n"] += 1
        return _rate_limit() if calls["n"] < 3 else make_message(model=p["model"])

    slept: list[float] = []

    async def fake_sleep(s):
        slept.append(s)

    client = LLMClient(cfg, transport=MockTransport(responder), sleep=fake_sleep)
    await client.create(CallContext(role="student"), model=HAIKU, max_tokens=1, messages=[])
    [rec] = ledger(cfg)
    assert rec["attempts"] == 3 and rec["error"] is None
    assert len(slept) == 2 and slept[1] > slept[0] * 0.9  # exponential (with jitter)


async def test_gives_up_after_max_retries_and_logs_error(cfg):
    cfg.runtime.max_retries = 2
    client = LLMClient(cfg, transport=MockTransport(lambda p: _rate_limit()), sleep=_nosleep)
    with pytest.raises(anthropic.RateLimitError):
        await client.create(CallContext(role="student"), model=HAIKU, max_tokens=1, messages=[])
    [rec] = ledger(cfg)
    assert rec["attempts"] == 3 and rec["error"].startswith("RateLimitError")


async def test_non_retryable_error_is_not_retried(cfg):
    client = LLMClient(cfg, transport=MockTransport(lambda p: ValueError("boom")), sleep=_nosleep)
    with pytest.raises(ValueError):
        await client.create(CallContext(role="student"), model=HAIKU, max_tokens=1, messages=[])
    assert ledger(cfg)[0]["attempts"] == 1


async def test_fallbacks_rejected_when_disabled(cfg):
    client = LLMClient(cfg, transport=MockTransport())
    with pytest.raises(ValueError, match="fallbacks"):
        await client.create(CallContext(role="competitor"), model=FABLE, max_tokens=1, messages=[],
                            fallbacks="default")


async def test_concurrency_limit(cfg):
    cfg.runtime.concurrency = 3
    state = {"now": 0, "peak": 0}

    async def transport(p):
        state["now"] += 1
        state["peak"] = max(state["peak"], state["now"])
        await asyncio.sleep(0.01)
        state["now"] -= 1
        return make_message(model=p["model"])

    client = LLMClient(cfg, transport=transport)
    await asyncio.gather(*[client.create(CallContext(role="student"), model=HAIKU, max_tokens=1, messages=[])
                           for _ in range(12)])
    assert state["peak"] == 3
    assert len(ledger(cfg)) == 12
