"""Environment protocol shared by every env (Overcooked, job-shop).

Models never act step by step: they submit Python policy code, and the env runs it in the
sandbox. `evaluate` uses hidden test seeds (passed in by run_test only); `dev_evaluate` uses a
separate dev seed and is what the run_dev tool returns while a model is solving.
"""

from __future__ import annotations

from typing import Any, Literal, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field

Split = Literal["practice", "test"]


class Instance(BaseModel):
    """One problem instance. `params` is everything the env needs to rebuild it."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    env: str
    instance_id: str
    split: Split
    params: dict[str, Any] = Field(default_factory=dict)


class EvalResult(BaseModel):
    """Outcome of running one policy on one instance.

    Invalid results (crash, timeout, memory, rejected import, illegal action) score 0.
    """

    model_config = ConfigDict(extra="forbid")

    score: float
    valid: bool
    error: str | None = None
    error_kind: str | None = None
    metrics: dict[str, Any] = Field(default_factory=dict)
    trajectory: dict[str, Any] | None = None  # for web replay

    @classmethod
    def invalid(cls, error: str, error_kind: str | None = None, **metrics: Any) -> "EvalResult":
        return cls(score=0.0, valid=False, error=error, error_kind=error_kind, metrics=metrics)


@runtime_checkable
class Environment(Protocol):
    name: str

    def practice_instances(self) -> list[Instance]: ...

    def test_instances(self, test_seeds: list[int]) -> list[Instance]:
        """Built from hidden seeds. Only harness/run_test.py has the seeds to pass in."""
        ...

    def task_spec(self, inst: Instance) -> str:
        """What the solver is told about this instance."""
        ...

    def api_docs(self) -> str:
        """The interface the policy must implement (class Policy ...)."""
        ...

    def evaluate(self, policy_code: str, inst: Instance, seed: int) -> EvalResult: ...

    def dev_evaluate(self, policy_code: str, inst: Instance) -> EvalResult:
        """Evaluation on a dev seed that is never a test seed. Backs the run_dev tool."""
        ...
