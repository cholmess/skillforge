"use client";

import { useEffect, useState } from "react";
import type { EnvName, Results } from "./types";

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

export function envNames(data: Results): EnvName[] {
  return (["overcooked", "jobshop"] as EnvName[]).filter((e) => data.envs[e]);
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
