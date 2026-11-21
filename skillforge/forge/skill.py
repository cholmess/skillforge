"""Skill package: format, parsing from model output, writing, and validation.

A skill package is teaching material, not a solution. It never contains a complete policy.

    <dir>/SKILL.md          fundamentals (mental model, key concepts, decision principles,
                            common mistakes, self-check) + mentor tips from v2 on
    <dir>/validators.py     optional: check(Policy, layout) -> list[str]; run on the student's code at run_dev
    <dir>/snippets/*.py     optional: 0-6 SHORT fragments (a helper, a check), never a full policy
    <dir>/manifest.json     version, parent, token count, change log, validation report

Teacher and mentor write packages as tagged files in plain text:

    <file path="SKILL.md">...</file>
    <file path="validators.py">...</file>
    <file path="snippets/bfs.py">...</file>

`validate()` is the gate. A package is rejected unless:
- nothing in it defines a policy: no `class Policy` and nothing defining the method the env
  driver calls (`action` for Overcooked), in snippets, validators.py or SKILL.md code blocks
  (AST for Python; a line check for SKILL.md blocks that do not parse);
- each snippet has at most `forge.snippet_max_lines` non-blank lines, there are at most
  MAX_SNIPPETS of them, and the package holds at most `forge.package_max_code_lines` non-blank
  lines of code in total (snippets + validators.py + SKILL.md code blocks);
- snippets and validators.py parse and pass the sandbox static check (allowed imports);
  snippets are never executed;
- validators.py, if present, defines a top-level `check` and runs without error on the
  teacher's own practice policies. Those policies are passed in memory only; they are never
  written into the package, its manifest or the validation report;
- SKILL.md has the required sections, and the rendered package fits `skill_max_tokens`.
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
_ALLOWED_PATH = re.compile(r"^(SKILL\.md|validators\.py|snippets/[A-Za-z0-9_\-]{1,40}\.py)$")
_FENCE = re.compile(r"^```([^\n`]*)\n(.*?)^```", re.S | re.M)
MAX_SNIPPETS = 6
POLICY_CLASS = "Policy"
DEFAULT_POLICY_METHODS = ("action", "choose")  # Overcooked, job-shop driver entry points

V1_SECTIONS = ("Mental model", "Key concepts", "Decision principles", "Common mistakes", "Self-check")
TIPS_SECTION = "Tips"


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
            raise SkillFormatError(f"file path not allowed: {path!r} "
                                   "(allowed: SKILL.md, validators.py, snippets/<name>.py)")
        if path in files:
            raise SkillFormatError(f"duplicate file {path!r}")
        files[path] = strip_fence(body) if path.endswith(".py") else body.strip() + "\n"
    if "SKILL.md" not in files:
        raise SkillFormatError('missing <file path="SKILL.md">')
    return files


def snippet_paths(files: dict[str, str]) -> list[str]:
    return sorted(p for p in files if p.startswith("snippets/") and p.endswith(".py"))


def read_files(d: Path) -> dict[str, str]:
    out = {"SKILL.md": (d / "SKILL.md").read_text()}
    if (d / "validators.py").exists():
        out["validators.py"] = (d / "validators.py").read_text()
    for f in sorted((d / "snippets").glob("*.py")) if (d / "snippets").is_dir() else []:
        out[f"snippets/{f.name}"] = f.read_text()
    return out


def format_files(files: dict[str, str]) -> str:
    return "\n\n".join(f'<file path="{p}">\n{files[p].rstrip()}\n</file>' for p in
                       ["SKILL.md"] + [p for p in sorted(files) if p != "SKILL.md"])


def write_package(d: Path, files: dict[str, str], manifest: dict[str, Any]) -> Path:
    for p in files:  # only package files, never anything else
        if not _ALLOWED_PATH.match(p):
            raise SkillFormatError(f"refusing to write {p!r} into a skill package")
    if d.exists():
        shutil.rmtree(d)
    d.mkdir(parents=True)
    for p, body in files.items():
        (d / p).parent.mkdir(parents=True, exist_ok=True)
        (d / p).write_text(body)
    (d / "manifest.json").write_text(json.dumps(manifest, indent=2, default=str) + "\n")
    return d


def copy_package(src: Path, dst: Path, manifest_updates: dict[str, Any]) -> Path:
    files = read_files(src)
    man = json.loads((src / "manifest.json").read_text())
    man.update(manifest_updates)
    return write_package(dst, files, man)


# ----------------------------------------------------------------- static rules


def code_lines(code: str) -> int:
    return sum(1 for line in code.splitlines() if line.strip())


def fenced_blocks(md: str) -> list[tuple[str, str]]:
    """(language tag, body) for every fenced code block in Markdown."""
    return [(lang.strip().lower(), body) for lang, body in _FENCE.findall(md)]


def _parses(code: str) -> ast.Module | None:
    try:
        return ast.parse(code)
    except SyntaxError:
        return None


def _is_code_block(lang: str, body: str) -> bool:
    """Python code (counted against the code cap): tagged python, or untagged and parses with
    at least one statement beyond a bare expression (maps and prose do not count)."""
    if lang in ("python", "py", "python3"):
        return True
    if lang:
        return False
    tree = _parses(body)
    return tree is not None and any(not isinstance(n, ast.Expr) for n in tree.body)


def policy_definitions(tree: ast.AST, methods: tuple[str, ...]) -> list[str]:
    """Places where code defines a policy: `class Policy`, a def of an entry-point method, or a
    name/attribute bound to either. Any depth, not only top level."""
    names = {POLICY_CLASS, *methods}
    hits: list[str] = []
    for n in ast.walk(tree):
        if isinstance(n, ast.ClassDef) and n.name == POLICY_CLASS:
            hits.append(f"line {n.lineno}: defines class {POLICY_CLASS}")
        elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name in methods:
            hits.append(f"line {n.lineno}: defines {n.name}(), the method the env driver calls")
        elif isinstance(n, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            # `Policy = ...`, `X.action = ...` and `action = lambda ...` define a policy;
            # `action = p.action(state, 0)` in a validator only uses one.
            targets = n.targets if isinstance(n, ast.Assign) else [n.target]
            for t in targets:
                for x in ast.walk(t):
                    if not isinstance(getattr(x, "ctx", None), ast.Store):
                        continue
                    if isinstance(x, ast.Name) and (x.id == POLICY_CLASS or (
                            x.id in methods and isinstance(n.value, ast.Lambda))):
                        hits.append(f"line {n.lineno}: binds {x.id}")
                    elif isinstance(x, ast.Attribute) and x.attr in names:
                        hits.append(f"line {n.lineno}: binds .{x.attr}")
        elif (isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "type"
              and n.args and isinstance(n.args[0], ast.Constant) and n.args[0].value == POLICY_CLASS):
            hits.append(f"line {n.lineno}: builds class {POLICY_CLASS} with type()")
    return hits


def _line_policy_definitions(text: str, methods: tuple[str, ...]) -> list[str]:
    """Fallback for SKILL.md blocks that are not valid Python: a line-based check."""
    pat = re.compile(rf"^\s*(class\s+{POLICY_CLASS}\b|(async\s+)?def\s+({'|'.join(map(re.escape, methods))})\s*\()")
    return [f"line {i}: {ln.strip()[:60]}" for i, ln in enumerate(text.splitlines(), 1) if pat.match(ln)]


def static_problems(files: dict[str, str], cfg: Config, *, allowed_imports: list[str] | None,
                    extra_allowed_modules: list[str] | None,
                    methods: tuple[str, ...] = DEFAULT_POLICY_METHODS,
                    required_sections: tuple[str, ...] = ()) -> tuple[list[str], int]:
    """Rule violations that need no execution, plus the package's total code lines."""
    fc = cfg.experiment.forge
    problems: list[str] = []
    total = 0
    no_policy = (f"a skill package must not contain a complete policy (no class {POLICY_CLASS}, "
                 f"no {'/'.join(methods)}() method); teach the ideas and give short fragments instead")

    # SKILL.md
    md = files["SKILL.md"]
    for k, (lang, body) in enumerate(fenced_blocks(md), 1):
        tree = _parses(body)
        hits = policy_definitions(tree, methods) if tree is not None else _line_policy_definitions(body, methods)
        if hits:
            problems.append(f"SKILL.md code block {k}: {'; '.join(hits[:3])}. {no_policy}")
        if _is_code_block(lang, body):
            total += code_lines(body)
    headings = [h.strip().lower() for h in re.findall(r"^#{1,6}\s+(.+)$", md, re.M)]
    for sec in required_sections:
        if not any(h.startswith(sec.lower()) for h in headings):
            problems.append(f"SKILL.md is missing the section '## {sec}'")

    # snippets
    snips = snippet_paths(files)
    if len(snips) > MAX_SNIPPETS:
        problems.append(f"{len(snips)} snippets; at most {MAX_SNIPPETS} are allowed")
    for p in snips:
        code = files[p]
        n = code_lines(code)
        total += n
        if n > fc.snippet_max_lines:
            problems.append(f"{p} has {n} non-blank lines; a snippet may have at most {fc.snippet_max_lines}. "
                            "Snippets are short fragments (one helper, one check), not programs")
        tree = _parses(code)
        if tree is None:
            problems.append(f"{p} does not parse as Python")
            continue
        if (hits := policy_definitions(tree, methods)):
            problems.append(f"{p}: {'; '.join(hits[:3])}. {no_policy}")
        if allowed_imports is not None:
            chk = check_policy_code(code, allowed_imports, extra_allowed_modules, required_class=None)
            if not chk.ok:
                problems.append(f"{p}: " + "; ".join(chk.errors))

    # validators.py
    v = files.get("validators.py")
    if v is not None:
        total += code_lines(v)
        tree = _parses(v)
        if tree is None:
            problems.append("validators.py does not parse as Python")
        else:
            if (hits := policy_definitions(tree, methods)):
                problems.append(f"validators.py: {'; '.join(hits[:3])}. {no_policy}")
            if not any(isinstance(n, ast.FunctionDef) and n.name == "check" for n in tree.body):
                problems.append("validators.py must define a top-level function check(Policy, layout) -> list[str]")
            if allowed_imports is not None:
                chk = check_policy_code(v, allowed_imports, extra_allowed_modules, required_class=None)
                if not chk.ok:
                    problems.append("validators.py: " + "; ".join(chk.errors))

    if total > fc.package_max_code_lines:
        problems.append(f"the package holds {total} non-blank lines of code (snippets + validators.py + "
                        f"SKILL.md code blocks); the limit is {fc.package_max_code_lines}")
    return problems, total


# ----------------------------------------------------------------- validation


@dataclass
class ValidationReport:
    ok: bool
    problems: list[str] = field(default_factory=list)
    token_count: int | None = None
    code_lines: int = 0
    # instance ids whose teacher policy validators.py was run on (ids only, never the code)
    validators_checked_on: list[str] = field(default_factory=list)
    note: str | None = None

    def to_json(self) -> dict[str, Any]:
        return asdict(self)

    def feedback(self) -> str:
        return "Your skill package was rejected:\n- " + "\n- ".join(self.problems)


async def validate(files: dict[str, str], env: Environment, cfg: Config, *, token_count: int,
                   eval_sem: asyncio.Semaphore,
                   teacher_policies: list[tuple[Instance, str]] | None = None,
                   required_sections: tuple[str, ...] = ()) -> ValidationReport:
    """`teacher_policies`: (practice instance, teacher's final policy for it), used only to run
    validators.py. Never stored in the report."""
    fc = cfg.experiment.forge
    rep = ValidationReport(ok=True, token_count=token_count)
    limits = env.limits() if hasattr(env, "limits") else None
    methods = tuple(getattr(env, "policy_methods", DEFAULT_POLICY_METHODS))

    if token_count > fc.skill_max_tokens:
        rep.problems.append(f"package is {token_count} tokens; the limit is {fc.skill_max_tokens}. Make it more compact.")

    probs, rep.code_lines = static_problems(
        files, cfg, allowed_imports=limits.allowed_imports if limits else None,
        extra_allowed_modules=limits.extra_allowed_modules if limits else None,
        methods=methods, required_sections=required_sections)
    rep.problems += probs

    validators = files.get("validators.py")
    if validators is not None and not probs and hasattr(env, "run_validators"):
        if not teacher_policies:
            rep.note = "validators.py not executed: no valid teacher practice policy available"
        else:
            async def vrun(inst: Instance, code: str) -> list[str]:
                async with eval_sem:
                    return await asyncio.to_thread(env.run_validators, code, inst, validators)

            results = await asyncio.gather(*(vrun(i, c) for i, c in teacher_policies))
            for (inst, _), msgs in zip(teacher_policies, results):
                rep.validators_checked_on.append(inst.instance_id)
                if any(m.startswith("validators:") for m in msgs):
                    rep.problems.append(f"validators.py failed on a working policy for {inst.instance_id}: "
                                        f"{msgs[0][:600]}")
                    break

    rep.ok = not rep.problems
    return rep


def rendered(files: dict[str, str], tmp: Path) -> str:
    """Render files exactly as an arm will see them (same code path as arms.context)."""
    from skillforge.arms.context import skill_context

    write_package(tmp, files, {})
    text, _ = skill_context(tmp)
    return text


__all__ = ["SkillFormatError", "ValidationReport", "parse_files", "format_files", "read_files",
           "write_package", "copy_package", "validate", "static_problems", "rendered", "render_skill",
           "snippet_paths", "policy_definitions", "fenced_blocks", "V1_SECTIONS", "TIPS_SECTION",
           "MAX_SNIPPETS"]
