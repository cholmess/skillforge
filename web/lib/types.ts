// Shape of web/public/results.json (written by skillforge/analysis/build.py).

export type CI = [number | null, number | null];

export interface ArmCost {
  n: number;
  correct: number;
  total: number | null;
  per_task: number | null;
  per_correct: number | null;
  correct_rate: number | null;
}

export interface ArmResult {
  label: string;
  arm: string;
  model: string;
  snapshot: number | null;
  n_results: number;
  valid_rate: number | null;
  context_tokens: number | null;
  mean: number | null;
  ci: CI;
  n_instances: number;
  cost?: ArmCost;
}

export interface Contrast {
  a: string;
  b: string;
  diff: number | null;
  ci: CI;
  excludes_zero: boolean;
  verdict: string;
}

export interface BreakEven {
  C0: number | null;
  C_F: number | null;
  C_H: number | null;
  unit: string;
  n_star: number | null;
  status: "break_even" | "no_break_even" | "undefined" | "unavailable";
  reason: string | null;
  at_tasks?: { n: number; fable_total: number; skill_total: number; skill_cheaper: boolean }[];
}

export interface Prereg {
  frozen: boolean;
  created_at?: string;
  git_head_at_freeze?: string | null;
  git_dirty_at_freeze?: boolean;
  experiment_hash?: string;
  manifest_sha256?: string;
  verifies_now?: boolean;
  problems?: string[];
}

export interface OneTimeCost {
  total: number | null;
  by_role: Record<string, number>;
  unpriced_calls: number;
  n_calls: number;
  forge_run_id: string;
}

export const ENV_NAMES = ["overcooked", "jobshop", "forecast", "invoices", "dedupe"] as const;
export type EnvName = (typeof ENV_NAMES)[number];

export interface EnvResult {
  env: EnvName;
  dry_run: boolean;
  test_run: { run_id: string; git_head: string | null; repeats: number; instances: string[]; experiment_hash?: string };
  prereg: Prereg;
  correct_threshold: number | null;
  correct_threshold_note: string | null;
  bootstrap: { resamples: number; seed: number; unit: string; n_instances: number };
  arms: ArmResult[];
  contrasts: Record<string, Contrast>;
  learning_curve: { snapshot: number; mean: number | null; ci: CI; n_instances: number }[];
  economics: { one_time: OneTimeCost | null; break_even: BreakEven; c1_label: string | null };
  replays: { instance_id: string; files: Record<string, string> }[];
  warnings: string[];
}

export interface Results {
  generated_at: string;
  dry_run: boolean;
  hypothesis: string;
  models: { teacher: string; student: string };
  analysis_plan: Record<string, unknown>;
  envs: Partial<Record<EnvName, EnvResult>>;
}

export const ENV_TITLES: Record<EnvName, string> = {
  overcooked: "Overcooked",
  jobshop: "Job-shop",
  forecast: "Sales forecast",
  invoices: "Invoices",
  dedupe: "Customer dedup",
};

export const SCORE_UNITS: Record<EnvName, string> = {
  overcooked: "soups delivered per episode",
  jobshop: "0 = EDD rule, 1 = hindsight reference",
  forecast: "0 = naive seasonal baseline, 1 = gradient-boosting reference",
  invoices: "0 = simple regex extractor, 1 = ground truth",
  dedupe: "0 = merge only identical emails, 1 = perfect groups and flags",
};

export const CONTRAST_TITLES: Record<string, string> = {
  uplift: "Uplift from the skill",
  mentor_value: "Value of the mentor",
  beyond_context: "Beyond generic context",
  gap_to_frontier: "Gap to the frontier model",
  noise_check_C1v1_vs_C0: "Noise check (same context)",
};
