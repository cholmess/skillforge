"use client";

import { useState } from "react";
import { CIPlot, LearningCurve } from "@/components/charts";
import { ARM_NAMES, DryRunBanner, EnvTabs, Loading, NotRunYet, armColor, armName } from "@/components/common";
import type { Contrast, EnvName, EnvResult, Results } from "@/lib/types";
import { CONTRAST_TITLES, ENV_NAMES, ENV_TITLES, SCORE_UNITS } from "@/lib/types";
import { GOAL, ciText, envNames, fmt, headline, isDryRun, pctText, useResults } from "@/lib/useResults";

const ARM_ROWS = [
  ["A", "Haiku 5.5", "None"],
  ["B_docs", "Haiku 5.5", "Generic docs and textbook notes, cut to the skill's token length"],
  ["C0", "Haiku 5.5", "Skill v1 written by the teacher, never rewritten"],
  ["C1", "Haiku 5.5", "Skill rewritten by the mentor after each practice round (v1 → v5)"],
  ["D", "Fable 5.2", "None: the frontier model, cold"],
];

export default function Overview() {
  const { data, error } = useResults();
  const [env, setEnv] = useState<EnvName | null>(null);
  if (!data) return <Loading error={error} />;
  const current = env ?? envNames(data)[0] ?? ENV_NAMES[0];
  const r = data.envs[current];

  return (
    <>
      <h1>Can a frontier model teach a cheap model a skill?</h1>
      <p>{data.hypothesis}</p>
      <DryRunBanner data={data} />

      <h2>Headline</h2>
      <HeadlineTable data={data} />

      <h2>Arms</h2>
      <div className="card table-wrap">
        <table>
          <thead>
            <tr><th>Arm</th><th>Model</th><th>Context</th></tr>
          </thead>
          <tbody>
            {ARM_ROWS.map(([a, model, ctx]) => (
              <tr key={a}>
                <td><span style={{ color: armColor(a), fontWeight: 600 }}>{a}</span> <span className="muted small">{ARM_NAMES[a]}</span></td>
                <td>{model}</td>
                <td>{ctx}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className="muted small">
          Every arm uses the same solve loop and tools; only the context differs. Policies are tested on hidden
          test instances that no arm, teacher or mentor ever saw.
        </p>
      </div>

      <EnvTabs envs={[...ENV_NAMES]} value={current} onChange={setEnv} />
      {r ? <EnvOverview r={r} /> : <NotRunYet env={current} />}
      <p className="muted small">Generated {new Date(data.generated_at).toLocaleString()}.</p>
    </>
  );
}

/** One row per environment: does Haiku with the mentored skill (C1) reach the goal against Fable (D)? */
function HeadlineTable({ data }: { data: Results }) {
  return (
    <div className="card table-wrap">
      <table>
        <thead>
          <tr>
            <th>Environment</th>
            <th className="num">C1 quality, % of D</th>
            <th className="num">C1 cost, % of D</th>
            <th>Break-even</th>
            <th>Goal met</th>
          </tr>
        </thead>
        <tbody>
          {ENV_NAMES.map((e) => {
            const r = data.envs[e];
            if (!r)
              return (
                <tr key={e}>
                  <td>{ENV_TITLES[e]}</td>
                  <td className="num muted">n/a</td>
                  <td className="num muted">n/a</td>
                  <td className="muted">n/a</td>
                  <td className="muted">Not run yet</td>
                </tr>
              );
            const h = headline(r);
            const dry = isDryRun(r);
            return (
              <tr key={e}>
                <td>{ENV_TITLES[e]}</td>
                <td className="num">{pctText(h.quality)}</td>
                <td className="num">{pctText(h.cost)}</td>
                <td title={r.economics.break_even.reason ?? undefined}>{h.breakEven}</td>
                <td>
                  {dry ? (
                    <span className="muted">n/a (dry run)</span>
                  ) : (
                    <span className={h.goal === "Yes" ? "verdict-pos" : h.goal === "No" ? "verdict-neg" : "muted"} style={{ fontWeight: 600 }}>
                      {h.goal}
                    </span>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <p className="muted small">
        Goal: Haiku with the mentored skill (C1, final version) reaches at least {GOAL.quality}% of Fable&apos;s (D)
        mean score at no more than {GOAL.cost}% of its cost per task. Cost is the running cost per task and
        leaves out the one-time cost of teaching, which break-even covers. &quot;n/a&quot; means results.json
        does not have the number.
      </p>
    </div>
  );
}

function EnvOverview({ r }: { r: EnvResult }) {
  const head = ["gap_to_frontier", "uplift"].map((k) => [k, r.contrasts[k]] as const).filter(([, c]) => c);
  const others = Object.entries(r.contrasts).filter(([k]) => !["gap_to_frontier", "uplift"].includes(k));
  const c1 = r.economics.c1_label;
  return (
    <>
      <Prereg r={r} />
      {r.warnings.length > 0 && (
        <div className="banner">
          {r.warnings.map((w) => <div key={w}>{w}</div>)}
        </div>
      )}

      <h2>Key contrasts</h2>
      <div className="grid2">
        {head.map(([k, c]) => <ContrastCard key={k} name={k} c={c!} />)}
      </div>

      <h2>Score by arm</h2>
      <p className="muted small">
        Mean over {r.bootstrap.n_instances} test instance(s), {r.test_run.repeats} repeat(s) each ({SCORE_UNITS[r.env]}).
        Bars are paired bootstrap 95% CIs ({r.bootstrap.resamples.toLocaleString()} resamples of instances).
      </p>
      <div className="card">
        <CIPlot rows={r.arms.map((a) => ({ label: a.label, name: armName(a.label), mean: a.mean, ci: a.ci, color: armColor(a.label) }))} />
      </div>

      <h2>Contrasts</h2>
      <p className="muted small">
        Differences in mean score, {c1 ?? "C1"} minus each comparison arm. A difference is only called higher or
        lower when its 95% CI excludes zero.
      </p>
      <div className="card">
        <CIPlot
          zeroLine
          rows={[...head, ...others].map(([k, c]) => ({
            label: k, name: CONTRAST_TITLES[k] ?? k, mean: c!.diff, ci: c!.ci,
            color: c!.excludes_zero ? (c!.diff! > 0 ? "var(--good)" : "var(--bad)") : "var(--muted)",
          }))}
        />
        <table>
          <tbody>
            {[...head, ...others].map(([k, c]) => (
              <tr key={k}>
                <td>{CONTRAST_TITLES[k] ?? k}<div className="muted small">{c!.a} − {c!.b}</div></td>
                <td className="num">{fmt(c!.diff)}</td>
                <td className="num">{ciText(c!.ci)}</td>
                <td>{c!.verdict}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {r.learning_curve.length > 0 && (
        <>
          <h2>Learning curve</h2>
          <p className="muted small">Haiku with the mentored skill at each frozen snapshot.</p>
          <div className="card">
            <LearningCurve points={r.learning_curve} color="var(--arm-c1)" />
          </div>
        </>
      )}
    </>
  );
}

function ContrastCard({ name, c }: { name: string; c: Contrast }) {
  const cls = c.excludes_zero ? (c.diff! > 0 ? "verdict-pos" : "verdict-neg") : "";
  return (
    <div className="card">
      <div className="muted small">{CONTRAST_TITLES[name] ?? name} · {c.a} − {c.b}</div>
      <div className={`stat ${cls}`}>{c.diff !== null && c.diff > 0 ? "+" : ""}{fmt(c.diff)}</div>
      <div className="small">95% CI {ciText(c.ci)}</div>
      <p className="small">{c.verdict}</p>
    </div>
  );
}

function Prereg({ r }: { r: EnvResult }) {
  const p = r.prereg;
  if (!p.frozen)
    return (
      <div className="banner">
        <strong>Not preregistered.</strong> No freeze exists for this environment, so these results cannot be
        checked against a preregistered design.
      </div>
    );
  return (
    <div className="card small">
      <strong>Preregistered</strong> {p.created_at && new Date(p.created_at).toLocaleDateString()}
      {p.verifies_now ? (
        <span className="verdict-pos"> · code and config still match the freeze</span>
      ) : (
        <span className="verdict-neg"> · does not verify: {p.problems?.join("; ")}</span>
      )}
      <div className="mono">experiment {p.experiment_hash?.slice(0, 16)} · manifest {p.manifest_sha256?.slice(0, 16)} · commit {p.git_head_at_freeze?.slice(0, 10) ?? "n/a"}{p.git_dirty_at_freeze ? " (dirty)" : ""}</div>
    </div>
  );
}
