"""Arm B_docs: generic documentation padded/trimmed to the skill package's token length.

Corpus, in order (nothing in it is distilled from traces):
  1. skillforge/envs/<env>/b_docs_corpus/*.md: an environment README and generic textbook
     notes (coordination, planning, agent architectures) written for this repo. It lives in
     the env package so it is hashed with that env's preregistration;
  2. the source of the env's policy API module (its docstrings);
  3. docstrings of the allowed import modules (stdlib first, numpy last).

The text is cut at a paragraph boundary: the longest prefix whose token count (student-model
tokenizer, via count_tokens) is <= the target. B_docs therefore matches the skill's length
to within one paragraph, never exceeding it.
"""

from __future__ import annotations

import importlib
import inspect
import json
from pathlib import Path

from skillforge.arms.context import CONTEXTS_DIR, b_docs_dir
from skillforge.config import Config
from skillforge.llm.client import CallContext, LLMClient

ENVS_DIR = Path(__file__).resolve().parent.parent / "envs"


def corpus_dir(env: str) -> Path:
    return ENVS_DIR / env / "b_docs_corpus"
# Members documented per allowed module (stable, model-relevant API; numpy is large, so last).
MEMBERS = {
    "collections": ["deque", "defaultdict", "Counter", "namedtuple", "OrderedDict"],
    "heapq": ["heappush", "heappop", "heapify", "heappushpop", "heapreplace", "nlargest", "nsmallest", "merge"],
    "itertools": ["product", "permutations", "combinations", "chain", "count", "cycle", "islice", "groupby", "accumulate"],
    "math": ["inf", "isqrt", "hypot", "dist", "ceil", "floor", "gcd", "comb"],
    "functools": ["lru_cache", "cache", "partial", "reduce", "total_ordering"],
    "bisect": ["bisect_left", "bisect_right", "insort"],
    "dataclasses": ["dataclass", "field", "replace", "asdict"],
    "enum": ["Enum", "IntEnum", "auto"],
    "typing": ["NamedTuple", "Optional"],
    "numpy": ["array", "zeros", "full", "argmin", "argmax", "argsort", "where", "unique", "cumsum",
              "abs", "minimum", "maximum", "clip", "mean", "sum", "nonzero", "stack", "concatenate"],
}


class CorpusTooShort(RuntimeError):
    pass


def _doc(obj) -> str | None:
    d = inspect.getdoc(obj)
    return d.strip() if d else None


def corpus_paragraphs(env: str, cfg: Config, api_module: str | None) -> list[str]:
    paras: list[str] = []
    for f in sorted(corpus_dir(env).glob("*.md")):
        paras += [p.strip() for p in f.read_text().split("\n\n") if p.strip()]
    if api_module:
        src = inspect.getsource(importlib.import_module(api_module))
        paras.append(f"## Source of `{api_module}`")
        paras += [f"```python\n{p.strip()}\n```" for p in src.split("\n\n\n") if p.strip()]
    mods = [m for m in cfg.experiment.sandbox.allowed_imports if m != "numpy"]
    if "numpy" in cfg.experiment.sandbox.allowed_imports:
        mods.append("numpy")
    for m in mods:
        mod = importlib.import_module(m)
        paras.append(f"## Python module `{m}`")
        if d := _doc(mod):
            paras += [p for p in d.split("\n\n") if p.strip()]
        for name in MEMBERS.get(m, []):
            obj = getattr(mod, name, None)
            if obj is None or isinstance(obj, (int, float)):
                continue
            d = _doc(obj)
            if d:
                paras.append(f"### `{m}.{name}`")
                paras += [p for p in d.split("\n\n") if p.strip()]
    return paras


async def build_b_docs(client: LLMClient, cfg: Config, env: str, target_tokens: int,
                       api_module: str | None, *, phase: str) -> tuple[str, int]:
    """Longest paragraph-prefix of the corpus with token count <= target_tokens."""
    paras = corpus_paragraphs(env, cfg, api_module)
    model = cfg.experiment.student_model
    ctx = CallContext(role="util", arm="B_docs", phase=phase, run_id=client.run_id)
    cache: dict[int, int] = {}

    async def tokens(n: int) -> int:
        if n not in cache:
            cache[n] = await client.count_text_tokens(ctx, model, "\n\n".join(paras[:n]))
        return cache[n]

    if await tokens(len(paras)) < target_tokens:
        raise CorpusTooShort(f"B_docs corpus has {cache[len(paras)]} tokens < target {target_tokens}")
    lo, hi = 1, len(paras)  # invariant: tokens(lo) <= target < tokens(hi) unless lo is the answer
    if await tokens(lo) > target_tokens:
        raise CorpusTooShort(f"first paragraph alone exceeds the target {target_tokens}")
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if await tokens(mid) <= target_tokens:
            lo = mid
        else:
            hi = mid
    n = hi if await tokens(hi) <= target_tokens else lo
    return "\n\n".join(paras[:n]), cache[n]


def write_b_docs(env: str, text: str, tokens: int, target_tokens: int, source: str,
                 root: Path = CONTEXTS_DIR) -> Path:
    d = b_docs_dir(env, root)
    d.mkdir(parents=True, exist_ok=True)
    (d / "context.md").write_text(text)
    (d / "manifest.json").write_text(json.dumps(
        {"tokens": tokens, "target_tokens": target_tokens, "matched_to": source}, indent=2) + "\n")
    return d
