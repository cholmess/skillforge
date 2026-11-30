"""Invoice extraction environment: implements the Environment protocol.

An instance is a batch of ~25 invoices (see generator.py). The policy runs in the sandbox and
sees only the texts; the parent scores its predictions against the ground truth known by
construction, relative to the regex baseline on the same texts (see reference.py):
score = (quality - baseline quality) / (1 - baseline quality), clipped to [0, 1].
The evaluation seed drives the OCR noise only, so dev and eval read the same documents with
different noise. Policy() failing, or every invoice failing, => invalid, score 0.
"""

from __future__ import annotations

import inspect
from dataclasses import dataclass
from typing import Any

from skillforge.config import Config
from skillforge.envs.base import EvalResult, Instance
from skillforge.envs.invoices import api, generator, reference
from skillforge.sandbox import SandboxLimits, check_policy_code, run_policy

ENV_NAME = "invoices"
DRIVER = "skillforge.envs.invoices.driver:run_batch"
VALIDATOR_DRIVER = "skillforge.envs.invoices.driver:run_validators"
API_MODULE = "skillforge.envs.invoices.api"
VALIDATOR_TIMEOUT_S = 20
MAX_SAMPLES = 6       # sample texts shown in task_spec (one per vendor in the batch)
REPLAY_DOCS = 6       # documents with mistakes kept in the web replay


@dataclass
class _DefaultInvoicesConfig:
    """Used until the core PR adds InvoicesConfig to skillforge/config.py."""

    n_practice: int = 10
    n_test: int = 10
    batch_size: int = generator.BATCH_SIZE
    correct_threshold: float | None = None


class InvoicesEnv:
    name = ENV_NAME
    api_module = API_MODULE
    policy_methods = ("extract",)

    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.ec = getattr(cfg.experiment.envs, ENV_NAME, None) or _DefaultInvoicesConfig()
        self._practice: list[Instance] | None = None

    # ------------------------------------------------------------------ instances

    def _practice_seeds(self) -> list[int]:
        if hasattr(self.cfg.experiment.envs, ENV_NAME):
            from skillforge.prereg import practice_seeds

            return practice_seeds(self.cfg, ENV_NAME)
        return [self.cfg.experiment.practice_seed_base + i for i in range(self.ec.n_practice)]

    def practice_instances(self) -> list[Instance]:
        if self._practice is None:
            self._practice = [
                self._instance(f"inv-practice-{i:02d}", "practice", generator.generate(s, "practice", self._batch_size()))
                for i, s in enumerate(self._practice_seeds())]
        return list(self._practice)

    def test_instances(self, test_seeds: list[int]) -> list[Instance]:
        # Test batches come from the unseen templates 20-29. Params never contain the seed.
        return [self._instance(f"inv-test-{i:02d}", "test", generator.generate(s, "test", self._batch_size()))
                for i, s in enumerate(test_seeds)]

    def _batch_size(self) -> int:
        return int(getattr(self.ec, "batch_size", generator.BATCH_SIZE))

    def _instance(self, iid: str, split: str, params: dict[str, Any]) -> Instance:
        return Instance(env=self.name, instance_id=iid, split=split, params=params)

    # ------------------------------------------------------------------ text for solvers

    def sample_texts(self, inst: Instance) -> list[str]:
        """One noisy sample per vendor in the batch (inputs only, never the expected output)."""
        p = inst.params
        seen, out = set(), []
        for i, d in enumerate(p["docs"]):
            if d["template"] in seen:
                continue
            seen.add(d["template"])
            out.append(generator.render(d, generator.derive_seed("spec", inst.instance_id, i), p["regime"]))
            if len(out) >= MAX_SAMPLES:
                break
        return out

    def task_spec(self, inst: Instance) -> str:
        p = inst.params
        samples = "\n\n".join(f"### Sample {k + 1}\n```\n{t}```" for k, t in enumerate(self.sample_texts(inst)))
        return (
            "# Task: extract structured data from invoices\n\n"
            f"Write a Python `Policy` whose `extract(text)` turns the text of one invoice into the dict "
            f"described in the API. It is scored on a batch of {len(p['docs'])} invoices from "
            f"{len(p['templates'])} vendors, processed in order by one Policy object.\n\n"
            "The invoices come from vendors in several countries: languages, number formats "
            "(1,234.56 / 1.234,56 / 1 234,56 / 1'234.56), date conventions and layouts differ "
            "between vendors. The text is an OCR dump, so some digits may be misread as letters "
            "(O for 0, l or I for 1, S for 5) and columns may be misaligned. Some documents are "
            "credit notes, some have discounts, several tax rates, reverse charge or a converted "
            "total in another currency, and a few contain errors that must be flagged.\n\n"
            "Below is one sample from each vendor in this batch (the scored batch contains other "
            "documents from the same vendors, with different OCR noise).\n\n"
            + samples + "\n\n"
            "Your policy is also evaluated on invoices from vendors it has not seen, so do not "
            "hard-code vendor names, labels or positions from these samples; read the structure "
            "of each document."
        )

    def api_docs(self) -> str:
        return api.API_DOCS

    def dry_run_policy_code(self) -> str:
        from skillforge.envs.invoices import reference_policy

        return inspect.getsource(reference_policy)

    # ------------------------------------------------------------------ evaluation

    def evaluate(self, policy_code: str, inst: Instance, seed: int, record: bool = True) -> EvalResult:
        return self._run(policy_code, inst, generator.derive_seed("eval", seed), record=record)

    def dev_evaluate(self, policy_code: str, inst: Instance) -> EvalResult:
        return self._run(policy_code, inst, generator.derive_seed("dev", inst.instance_id), record=False)

    def limits(self) -> SandboxLimits:
        sb = self.cfg.experiment.sandbox
        return SandboxLimits(timeout_s=sb.timeout_s, memory_mb=sb.memory_mb,
                             allowed_imports=list(sb.allowed_imports), extra_allowed_modules=[API_MODULE])

    def _run(self, code: str, inst: Instance, noise_seed: int, record: bool) -> EvalResult:
        params = inst.params
        texts = generator.realize(params, noise_seed)
        r = run_policy(code, DRIVER, {"texts": texts}, self.limits())
        diag = {"elapsed_s": r.elapsed_s, "peak_rss_mb": r.peak_rss_mb}
        if not r.ok:
            return EvalResult.invalid(r.error or "sandbox failure", r.error_kind, **diag)
        res = r.result if isinstance(r.result, dict) else {}
        if res.get("invalid"):
            return EvalResult.invalid(str(res["invalid"]), "invalid_policy", **diag)
        preds = res.get("predictions")
        if not isinstance(preds, list) or len(preds) != len(texts):
            return EvalResult.invalid("malformed driver output", "bad_output", **diag)
        errors = [str(e) for e in (res.get("errors") or [])][:3]
        n_failed = sum(p is None for p in preds)
        if n_failed == len(texts):
            return EvalResult.invalid("extract() failed on every invoice:\n" + "\n".join(errors),
                                      "extract_error", **diag)

        truths = [generator.truth(d) for d in params["docs"]]
        q = reference.batch_quality(preds, truths)
        qb = reference.batch_quality(reference.baseline_predictions(texts), truths)
        score = reference.score(q["quality"], qb["quality"])
        traj = self._trajectory(inst, texts, preds, truths) if record else None
        return EvalResult(
            score=score, valid=True, trajectory=traj,
            error=("extract() failed on some invoices:\n" + "\n".join(errors)) if errors else None,
            error_kind="extract_error" if errors else None,
            metrics={"quality": q["quality"], "field_f1": q["field_f1"], "flag_f1": q["flag_f1"],
                     "flag_precision": q["flag_precision"], "flag_recall": q["flag_recall"],
                     "field_accuracy": q["field_accuracy"], "baseline_quality": qb["quality"],
                     "n_docs": len(texts), "n_failed": n_failed, **diag},
        )

    def _trajectory(self, inst: Instance, texts, preds, truths) -> dict[str, Any]:
        """Replay data for the web app / report: a few documents the policy got wrong."""
        docs = []
        for i, (t, p, tr) in enumerate(zip(texts, preds, truths)):
            d = reference.score_document(p, tr)
            if d["tp"] < d["n_true"] or d["flags_pred"] != sorted(d["flags_true"]) or d["n_pred"] > d["n_true"]:
                docs.append({"index": i, "text": t, "prediction": p, "truth": tr, "fields_ok": d["fields_ok"]})
            if len(docs) >= REPLAY_DOCS:
                break
        return {"env": self.name, "instance_id": inst.instance_id, "n_docs": len(texts), "mistakes": docs}

    def run_validators(self, policy_code: str, inst: Instance, validators_code: str) -> list[str]:
        lim = self.limits()
        chk = check_policy_code(validators_code, lim.allowed_imports, lim.extra_allowed_modules, required_class=None)
        if not chk.ok:
            return ["validators: rejected: " + "; ".join(chk.errors)]
        lim.timeout_s = VALIDATOR_TIMEOUT_S
        r = run_policy(policy_code, VALIDATOR_DRIVER,
                       {"validators": validators_code, "texts": self.sample_texts(inst),
                        "allowed_imports": lim.allowed_imports, "extra_allowed_modules": lim.extra_allowed_modules},
                       lim)
        if not r.ok:
            return [f"validators: policy could not be loaded ({r.error_kind}): {(r.error or '')[-500:]}"]
        if "error" in r.result:
            return ["validators: check() failed: " + r.result["error"][-800:]]
        return r.result["messages"]
