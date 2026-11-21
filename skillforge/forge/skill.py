"""Skill package: format, parsing from model output, writing, and validation.

    <dir>/SKILL.md          strategies, decision procedures, common failure modes
    <dir>/validators.py     check(Policy, layout) -> list[str]; run on the student's code at run_dev
    <dir>/examples/*.py     2-5 complete worked policies (+ optional same-name .md annotation)
    <dir>/manifest.json     version, parent, token count, change log, validation report

Teacher and mentor write packages as tagged files in plain text:

    <file path="SKILL.md">...</file>
    <file path="validators.py">...</file>
    <file path="examples/basic.py">...</file>

`validate()` is the gate that replaces a separate auditor: a package is rejected unless every
example passes the static check, is valid on every validation instance and reaches
`example_min_score[env]` on average there (dev seeds, never test seeds); validators.py, if present,
defines a top-level `check` and runs without error on every example; and the rendered
package fits `skill_max_tokens`.
"""

from __future__ import annotations

import ast
import asyncio
import json
import re
import shutil
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from skillforge.arms.context import render_skill
from skillforge.config import Config
from skillforge.envs.base import Environment, Instance
from skillforge.sandbox import check_policy_code

_FILE = re.compile(r'<file path="([^"]+)">\n?(.*?)</file>', re.S)
_ALLOWED_PATH = re.compile(r"^(SKILL\.md|validators\.py|examples/[A-Za-z0-9_\-]{1,40}\.(py|md))$")
MIN_EXAMPLES, MAX_EXAMPLES = 2, 5


class SkillFormatError(ValueError):
    pass


def strip_fence(text: str) -> str:
    """Models sometimes wrap file bodies in a code fence; remove one outer fence."""
    t = text.strip("\n")
    m = re.fullmatch(r"```[a-zA-Z]*\n(.*?)\n?```\s*", t, re.S)
    return (m.group(1) if m else t).rstrip() + "\n"


def parse_files(text: str) -> dict[str, str]:
    files: dict[str, str] = {}
    for path, body in _FILE.findall(text):
        path = path.strip()
        if not _ALLOWED_PATH.match(path):
            raise SkillFormatError(f"file path not allowed: {path!r} (allowed: SKILL.md, validators.py, examples/<name>.py|.md)")
        if path in files:
            raise SkillFormatError(f"duplicate file {path!r}")
        files[path] = strip_fence(body) if path.endswith(".py") else body.strip() + "\n"
    if "SKILL.md" not in files:
        raise SkillFormatError('missing <file path="SKILL.md">')
    n = len(example_paths(files))
    if not MIN_EXAMPLES <= n <= MAX_EXAMPLES:
        raise SkillFormatError(f"need {MIN_EXAMPLES}-{MAX_EXAMPLES} examples/*.py, got {n}")
    return files


def example_paths(files: dict[str, str]) -> list[str]:
    return sorted(p for p in files if p.startswith("examples/") and p.endswith(".py"))


def read_files(d: Path) -> dict[str, str]:
    out = {"SKILL.md": (d / "SKILL.md").read_text()}
    if (d / "validators.py").exists():
        out["validators.py"] = (d / "validators.py").read_text()
    for f in sorted((d / "examples").glob("*")) if (d / "examples").is_dir() else []:
        out[f"examples/{f.name}"] = f.read_text()
    return out


def format_files(files: dict[str, str]) -> str:
    return "\n\n".join(f'<file path="{p}">\n{files[p].rstrip()}\n</file>' for p in
                       ["SKILL.md"] + [p for p in sorted(files) if p != "SKILL.md"])


def write_package(d: Path, files: dict[str, str], manifest: dict[str, Any]) -> Path:
    if d.exists():
        shutil.rmtree(d)
    (d / "examples").mkdir(parents=True)
    for p, body in files.items():
        (d / p).write_text(body)
    (d / "manifest.json").write_text(json.dumps(manifest, indent=2, default=str) + "\n")
    return d


def copy_package(src: Path, dst: Path, manifest_updates: dict[str, Any]) -> Path:
    files = read_files(src)
    man = json.loads((src / "manifest.json").read_text())
    man.update(manifest_updates)
    return write_package(dst, files, man)


@dataclass
class ValidationReport:
    ok: bool
    problems: list[str] = field(default_factory=list)
    example_scores: dict[str, dict[str, float]] = field(default_factory=dict)  # example -> instance -> score
    token_count: int | None = None

    def to_json(self) -> dict[str, Any]:
        return asdict(self)

    def feedback(self) -> str:
        return "Your skill package was rejected:\n- " + "\n- ".join(self.problems)


def _has_check(code: str) -> bool:
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return False
    return any(isinstance(n, ast.FunctionDef) and n.name == "check" for n in tree.body)


async def validate(files: dict[str, str], env: Environment, instances: list[Instance], cfg: Config,
                   *, token_count: int, eval_sem: asyncio.Semaphore) -> ValidationReport:
    fc = cfg.experiment.forge
    rep = ValidationReport(ok=True, token_count=token_count)
    limits = env.limits() if hasattr(env, "limits") else None

    if token_count > fc.skill_max_tokens:
        rep.problems.append(f"package is {token_count} tokens; the limit is {fc.skill_max_tokens}. Make it more compact.")

    validators = files.get("validators.py")
    if validators is not None:
        if limits is not None:
            chk = check_policy_code(validators, limits.allowed_imports, limits.extra_allowed_modules, required_class=None)
            if not chk.ok:
                rep.problems.append("validators.py: " + "; ".join(chk.errors))
        if not _has_check(validators):
            rep.problems.append("validators.py must define a top-level function check(Policy, layout) -> list[str]")

    async def ev(code: str, inst: Instance):
        async with eval_sem:
            return await asyncio.to_thread(env.dev_evaluate, code, inst)

    async def vrun(code: str, inst: Instance) -> list[str]:
        async with eval_sem:
            return await asyncio.to_thread(env.run_validators, code, inst, validators)

    for p in example_paths(files):
        code = files[p]
        if limits is not None:
            chk = check_policy_code(code, limits.allowed_imports, limits.extra_allowed_modules)
            if not chk.ok:
                rep.problems.append(f"{p}: " + "; ".join(chk.errors))
                continue
        results = await asyncio.gather(*(ev(code, i) for i in instances))
        rep.example_scores[p] = {i.instance_id: r.score for i, r in zip(instances, results)}
        bad = [(i.instance_id, r) for i, r in zip(instances, results) if not r.valid]
        for iid, r in bad:
            rep.problems.append(f"{p} is invalid on {iid} ({r.error_kind}): {(r.error or '')[-400:]}")
        mean = sum(r.score for r in results) / len(results)
        floor = fc.example_min_score[env.name]
        if not bad and mean < floor:
            rep.problems.append(f"{p} scores {mean:.2f} on average on the validation instances; "
                                f"the minimum is {floor}")
        if validators is not None and hasattr(env, "run_validators") and not bad:
            msgs = await vrun(code, instances[0])
            if any(m.startswith("validators:") for m in msgs):
                rep.problems.append(f"validators.py failed on {p}: {msgs[0][:600]}")

    rep.ok = not rep.problems
    return rep


def rendered(files: dict[str, str], tmp: Path) -> str:
    """Render files exactly as an arm will see them (same code path as arms.context)."""
    from skillforge.arms.context import skill_context

    write_package(tmp, files, {})
    text, _ = skill_context(tmp)
    return text


__all__ = ["SkillFormatError", "ValidationReport", "parse_files", "format_files", "read_files",
           "write_package", "copy_package", "validate", "rendered", "render_skill", "example_paths"]
