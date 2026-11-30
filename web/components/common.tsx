"use client";

import type { EnvName, Results } from "@/lib/types";
import { ENV_TITLES } from "@/lib/types";
import { anyDryRun } from "@/lib/useResults";

export const ARM_COLORS: Record<string, string> = {
  A: "var(--arm-a)",
  B_docs: "var(--arm-b)",
  C0: "var(--arm-c0)",
  C1: "var(--arm-c1)",
  D: "var(--arm-d)",
};

export function armColor(label: string): string {
  return ARM_COLORS[label.split("@")[0]] ?? "var(--muted)";
}

export const ARM_NAMES: Record<string, string> = {
  A: "Haiku, no context",
  B_docs: "Haiku + generic docs",
  C0: "Haiku + fixed skill v1",
  C1: "Haiku + mentored skill",
  D: "Fable, no context",
};

export function armName(label: string): string {
  const [arm, v] = label.split("@");
  return ARM_NAMES[arm] ? `${ARM_NAMES[arm]}${v && arm === "C1" ? ` (${v})` : ""}` : label;
}

export function Loading({ error }: { error: string | null }) {
  if (error)
    return (
      <div className="banner">
        Could not load results: {error}. Build them with <code>uv run python -m skillforge.analysis.build</code>.
      </div>
    );
  return <p className="muted">Loading results…</p>;
}

export function DryRunBanner({ data }: { data: Results }) {
  if (!anyDryRun(data)) return null;
  return (
    <div className="banner" role="status">
      <strong>Dry run: mock model, not real results.</strong> The mock model submits the same hand-written
      policy in every arm. These numbers test the pipeline, not the hypothesis.
    </div>
  );
}

export function NotRunYet({ env }: { env: EnvName }) {
  return (
    <div className="card">
      <strong>Not run yet.</strong> <span className="muted">There are no results for {ENV_TITLES[env]}.</span>
    </div>
  );
}

export function EnvTabs({ envs, value, onChange }: { envs: EnvName[]; value: EnvName; onChange: (e: EnvName) => void }) {
  return (
    <div className="tabs" role="group" aria-label="Environment">
      {envs.map((e) => (
        <button key={e} aria-pressed={e === value} onClick={() => onChange(e)}>
          {ENV_TITLES[e]}
        </button>
      ))}
    </div>
  );
}
