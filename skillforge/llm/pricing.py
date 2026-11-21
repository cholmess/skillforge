"""Cost computation from config prices. Prices are never hardcoded."""

from __future__ import annotations

from skillforge.config import ModelPrice


def compute_cost(
    price: ModelPrice,
    *,
    input_tokens: int,
    output_tokens: int,
    cache_creation_input_tokens: int = 0,
    cache_read_input_tokens: int = 0,
) -> float:
    """USD cost of one call. Raises ValueError if a needed rate is missing."""
    prompt_tokens = input_tokens + cache_creation_input_tokens + cache_read_input_tokens
    long = (
        price.long_context_threshold is not None
        and prompt_tokens > price.long_context_threshold
    )
    prefix = "long_" if long else ""
    rates = {}
    for name in ("input", "output", "cache_write", "cache_read"):
        rate = getattr(price, prefix + name)
        if rate is None:
            raise ValueError(f"price field {prefix + name!r} is not set")
        rates[name] = rate
    return (
        input_tokens * rates["input"]
        + output_tokens * rates["output"]
        + cache_creation_input_tokens * rates["cache_write"]
        + cache_read_input_tokens * rates["cache_read"]
    ) / 1_000_000
