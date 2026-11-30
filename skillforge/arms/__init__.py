"""The arms. They share the solve loop and differ only in model, effort and context."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ArmSpec:
    name: str                 # A | B_docs | C0 | C1 | U | D
    model: str
    role: str                 # student | competitor (ledger role)
    effort: str
    context: str | None       # reference material placed in the system prompt; None = no block
    snapshot: int | None = None       # skill version for C0 / C1
    context_tokens: int | None = None  # measured length of `context` (student model tokenizer)
    context_source: str | None = None  # where the context came from (path or "dry-run placeholder")
    validators: str | None = None      # skill's validators.py source, run on every run_dev

    @property
    def label(self) -> str:
        return f"{self.name}@v{self.snapshot}" if self.snapshot is not None else self.name


ARMS = ("A", "B_docs", "C0", "C1", "U", "D")

__all__ = ["ARMS", "ArmSpec"]
