"""Where each arm's context lives and how it is rendered into the system prompt.

Each arm has its own directory (isolation by layout, spec §4.4):

    contexts/<env>/C0/v1/            skill package (fixed copy of the teacher's v1)
    contexts/<env>/C1/v<k>/          mentored lineage v1..v5
    contexts/<env>/B_docs/context.md generic docs, padded/trimmed to the skill's token length
    contexts/<env>/B_docs/manifest.json
    contexts/<env>/U/context.md      skill produced by an external tool (HKUDS UpSkill), imported
    contexts/<env>/U/manifest.json   as is by scripts/upskill_kit.py; SkillForge never edits it

Skill package layout (written and validated by forge/, Phase 4):
    SKILL.md, validators.py (optional), snippets/*.py (optional, short fragments), manifest.json
"""

from __future__ import annotations

import json
from pathlib import Path

from skillforge import REPO_ROOT
from skillforge.arms import ARMS, ArmSpec
from skillforge.config import Config

CONTEXTS_DIR = REPO_ROOT / "contexts"
DRY_RUN_SKILL = (
    "DRY-RUN PLACEHOLDER SKILL v{k}. This text stands in for a skill package that does not "
    "exist yet; it carries no strategy."
)


class ContextMissing(RuntimeError):
    pass


def skill_dir(env: str, arm: str, version: int, root: Path = CONTEXTS_DIR) -> Path:
    return root / env / arm / f"v{version}"


def b_docs_dir(env: str, root: Path = CONTEXTS_DIR) -> Path:
    return root / env / "B_docs"


def upskill_dir(env: str, root: Path = CONTEXTS_DIR) -> Path:
    return root / env / "U"


DRY_RUN_UPSKILL = "DRY-RUN PLACEHOLDER for an externally generated skill; it carries no strategy."


def render_skill(d: Path) -> str:
    """Render a skill package directory into one text block (deterministic order)."""
    skill_md = d / "SKILL.md"
    if not skill_md.exists():
        raise ContextMissing(f"{skill_md} not found")
    parts = [skill_md.read_text().strip()]
    v = d / "validators.py"
    if v.exists():
        parts.append("### validators.py\n```python\n" + v.read_text().strip() + "\n```")
    sn = d / "snippets"
    if sn.is_dir():
        for f in sorted(sn.glob("*.py")):
            parts.append(f"### Snippet: {f.name}\n```python\n" + f.read_text().strip() + "\n```")
    return "\n\n".join(parts)


VALIDATORS_NOTE = (
    "When you call run_dev, the `check` function in validators.py above is also run on your "
    "policy; its messages come back as `validator_messages`. They do not affect your score."
)


def skill_context(d: Path) -> tuple[str, str | None]:
    """(context text, validators source or None) for a skill package directory."""
    text = render_skill(d)
    v = d / "validators.py"
    if v.exists():
        return text + "\n\n" + VALIDATORS_NOTE, v.read_text()
    return text, None


def _manifest_tokens(d: Path) -> int | None:
    m = d / "manifest.json"
    if m.exists():
        return json.loads(m.read_text()).get("token_count")
    return None


def build_arms(cfg: Config, env: str, arms: list[str], *, dry_run: bool,
               snapshots: list[int] | None = None, root: Path = CONTEXTS_DIR) -> list[ArmSpec]:
    """ArmSpecs for a run. C1 expands into one spec per snapshot (default: config skill_snapshots).

    Real runs require every context on disk. Dry runs substitute a placeholder for a missing
    skill and build B_docs on the fly (see harness.runner).
    """
    ex = cfg.experiment
    snaps = snapshots or list(ex.skill_snapshots)
    out: list[ArmSpec] = []
    for a in arms:
        if a not in ARMS:
            raise ValueError(f"unknown arm {a!r}")
        if a == "A":
            out.append(ArmSpec("A", ex.student_model, "student", ex.effort.student, None))
        elif a == "D":
            out.append(ArmSpec("D", ex.teacher_model, "competitor", ex.effort.competitor, None))
        elif a == "B_docs":
            d = b_docs_dir(env, root)
            f = d / "context.md"
            if f.exists():
                man = json.loads((d / "manifest.json").read_text())
                out.append(ArmSpec("B_docs", ex.student_model, "student", ex.effort.student, f.read_text(),
                                   context_tokens=man.get("tokens"), context_source=str(f.relative_to(REPO_ROOT)) if f.is_relative_to(REPO_ROOT) else str(f)))
            elif dry_run:
                out.append(ArmSpec("B_docs", ex.student_model, "student", ex.effort.student, None,
                                   context_source="pending"))  # runner builds it
            else:
                raise ContextMissing(f"{f} not found: build B_docs after the forge (harness.run_test --build-b-docs)")
        elif a == "U":
            # Same student, same loop; the context is the external tool's skill, verbatim.
            f = upskill_dir(env, root) / "context.md"
            if f.exists():
                out.append(ArmSpec("U", ex.student_model, "student", ex.effort.student, f.read_text(),
                                   context_source=str(f)))  # tokens are counted by the runner
            elif dry_run:
                out.append(ArmSpec("U", ex.student_model, "student", ex.effort.student, DRY_RUN_UPSKILL,
                                   context_source="dry-run placeholder"))
            else:
                raise ContextMissing(f"{f} not found: build it with UpSkill, then "
                                     "`scripts/upskill_kit.py import` (before freezing)")
        else:  # C0, C1
            versions = [1] if a == "C0" else snaps
            for k in versions:
                d = skill_dir(env, a, k, root)
                if (d / "SKILL.md").exists():
                    text, validators = skill_context(d)
                    out.append(ArmSpec(a, ex.student_model, "student", ex.effort.student, text, snapshot=k,
                                       context_tokens=_manifest_tokens(d), context_source=str(d),
                                       validators=validators))
                elif dry_run:
                    out.append(ArmSpec(a, ex.student_model, "student", ex.effort.student,
                                       DRY_RUN_SKILL.format(k=k), snapshot=k, context_source="dry-run placeholder"))
                else:
                    raise ContextMissing(f"{d}/SKILL.md not found (the forge writes it in Phase 4)")
    return out
