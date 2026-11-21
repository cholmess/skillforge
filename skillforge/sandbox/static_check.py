"""AST pre-check for untrusted policy code.

This is defense in depth, not the security boundary (the OS-level sandbox in runner.py is).
It rejects code early with a readable error, so a model gets useful feedback from run_dev.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass

BANNED_NAMES = frozenset(
    {
        "eval", "exec", "compile", "open", "input", "breakpoint", "help",
        "__import__", "globals", "locals", "vars", "dir",
        "getattr", "setattr", "delattr", "memoryview", "exit", "quit",
    }
)


@dataclass
class CheckResult:
    ok: bool
    errors: list[str]


def _allowed(module: str, allowed_top: set[str], allowed_prefixes: tuple[str, ...]) -> bool:
    if module.split(".")[0] in allowed_top:
        return True
    return any(module == p or module.startswith(p + ".") for p in allowed_prefixes)


def check_policy_code(
    code: str,
    allowed_imports: list[str],
    extra_allowed_modules: list[str] | None = None,
    required_class: str | None = "Policy",
) -> CheckResult:
    errors: list[str] = []
    try:
        tree = ast.parse(code)
    except SyntaxError as e:
        return CheckResult(False, [f"SyntaxError: {e.msg} (line {e.lineno})"])

    top = set(allowed_imports)
    prefixes = tuple(extra_allowed_modules or ())

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if not _allowed(alias.name, top, prefixes):
                    errors.append(f"line {node.lineno}: import of '{alias.name}' is not allowed")
                elif "." in alias.name and alias.asname is None and alias.name.split(".")[0] not in top:
                    # `import a.b.c` binds `a`, exposing sibling modules by attribute access.
                    errors.append(f"line {node.lineno}: use 'from {alias.name} import ...' "
                                  f"or 'import {alias.name} as name'")
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                errors.append(f"line {node.lineno}: relative imports are not allowed")
            elif not _allowed(node.module or "", top, prefixes):
                errors.append(f"line {node.lineno}: import from '{node.module}' is not allowed")
        elif isinstance(node, ast.Name) and node.id in BANNED_NAMES:
            errors.append(f"line {node.lineno}: use of '{node.id}' is not allowed")
        elif isinstance(node, ast.Attribute) and node.attr.startswith("__"):
            errors.append(f"line {node.lineno}: access to dunder attribute '{node.attr}' is not allowed")
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            pass  # harmless within the policy module

    if required_class and not any(
        isinstance(n, ast.ClassDef) and n.name == required_class for n in tree.body
    ):
        errors.append(f"code must define a top-level class '{required_class}'")

    return CheckResult(not errors, errors)
