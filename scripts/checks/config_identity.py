"""Config identity (plan sections 4 and 6.6): diff the shared `experiment` sections of the configs.

Each config.<env>.yaml must be config.pilot.yaml with only its env block and runtime.max_usd
changed. The shared part is `experiment` minus the per-env entries (`envs` and the per-env
forge dicts), matching ExperimentConfig.env_view. Reads YAML directly, so it works before
every env has a config model. Reports only: always exits 0.

    uv run python scripts/checks/config_identity.py                     # config.pilot.yaml vs config.*.yaml
    uv run python scripts/checks/config_identity.py a.yaml b.yaml ...   # first file is the reference
"""

from __future__ import annotations

import sys
from pathlib import Path

import yaml

from skillforge import REPO_ROOT

PER_ENV = {("envs",), ("forge", "round_instances"), ("forge", "validation_instances")}


def flatten(d, path=()) -> dict[tuple, object]:
    if isinstance(d, dict) and path not in PER_ENV:
        return {k: v for key, sub in d.items() for k, v in flatten(sub, path + (key,)).items()}
    return {} if path in PER_ENV else {path: d}


def shared(path: Path) -> dict[tuple, object]:
    return flatten(yaml.safe_load(path.read_text())["experiment"])


def diff(ref: Path, other: Path) -> list[str]:
    a, b = shared(ref), shared(other)
    return [f"  experiment.{'.'.join(map(str, k))}: {a.get(k, '<missing>')!r} != {b.get(k, '<missing>')!r}"
            for k in sorted(a.keys() | b.keys(), key=str) if a.get(k, "<missing>") != b.get(k, "<missing>")]


if __name__ == "__main__":
    files = [Path(p) for p in sys.argv[1:]] or \
        [REPO_ROOT / "config.pilot.yaml"] + sorted(p for p in REPO_ROOT.glob("config.*.yaml") if p.name != "config.pilot.yaml")
    ref = files[0]
    print(f"reference: {ref.name}")
    for f in files[1:]:
        d = diff(ref, f)
        print(f"{'IDENTICAL' if not d else 'DIFFERS  '} {f.name}")
        if d:
            print("\n".join(d))
