"use client";

import { useEffect, useState } from "react";
import type { EnvName, EnvResult, Results } from "./types";
import { ENV_NAMES } from "./types";

/** Loads /results.json. The site reads static JSON only; there is no backend. */
export function useResults(): { data: Results | null; error: string | null } {
  const [data, setData] = useState<Results | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    fetch("/results.json", { cache: "no-store" })
      .then((r) => {
        if (!r.ok) throw new Error(`results.json: HTTP ${r.status}`);
        return r.json();
      })
      .then(setData)
      .catch((e) => setError(String(e)));
  }, []);
  return { data, error };
}

/** Envs that have results. Pages list all of ENV_NAMES and show "Not run yet" for the rest. */
export function envNames(data: Results): EnvName[] {
  return ENV_NAMES.filter((e) => data.envs[e]);
}

/**
 * Dry run = the flag that analysis/build.py records. Fallback for a results.json without the
 * flag: every arm has exactly the same score, which only the mock model produces.
 */
export function isDryRun(r: EnvResult): boolean {
  const means = r.arms.map((a) => a.mean);
  return r.dry_run || (means.length > 1 && means[0] !== null && means.every((m) => m === means[0]));
}

export function anyDryRun(data: Results): boolean {
  return data.dry_run || envNames(data).some((e) => isDryRun(data.envs[e]!));
}

export const GOAL = { quality: 90, cost: 30 }; // C1 reaches >= 90% of D's score at <= 30% of D's cost

export interface Headline {
  quality: number | null; // C1 mean score as % of D
  cost: number | null;    // C1 cost per task as % of D
  breakEven: string;
  goal: "Yes" | "No" | "n/a";
}

export function headline(r: EnvResult): Headline {
  const c1 = r.arms.find((a) => a.label === r.economics.c1_label);
  const d = r.arms.find((a) => a.arm === "D");
  const pct = (x: number | null | undefined, y: number | null | undefined) =>
    x === null || x === undefined || !y ? null : (100 * x) / y;
  const quality = pct(c1?.mean, d?.mean);
  const cost = pct(c1?.cost?.per_task, d?.cost?.per_task);
  const be = r.economics.break_even;
  const breakEven =
    be.status === "break_even" && be.n_star !== null ? `after ${be.n_star.toLocaleString()} ${be.unit || "task"}s`
    : be.status === "no_break_even" ? "Never" : "n/a";
  const goal = quality === null || cost === null ? "n/a" : quality >= GOAL.quality && cost <= GOAL.cost ? "Yes" : "No";
  return { quality, cost, breakEven, goal };
}

export function pctText(x: number | null): string {
  return x === null ? "n/a" : `${x.toFixed(x < 10 ? 1 : 0)}%`;
}

export function fmt(x: number | null | undefined, digits = 2): string {
  return x === null || x === undefined || Number.isNaN(x) ? "n/a" : x.toFixed(digits);
}

export function usd(x: number | null | undefined): string {
  if (x === null || x === undefined) return "n/a";
  if (x === 0) return "$0";
  return x < 0.01 ? `$${x.toFixed(4)}` : `$${x.toFixed(2)}`;
}

export function ciText(ci: [number | null, number | null], digits = 2): string {
  return ci[0] === null ? "n/a" : `[${fmt(ci[0], digits)}, ${fmt(ci[1], digits)}]`;
}
