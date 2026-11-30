"use client";

import { useState } from "react";
import { BreakEvenChart, CIPlot } from "@/components/charts";
import { DryRunBanner, EnvTabs, Loading, armColor, armName } from "@/components/common";
import type { EnvName, EnvResult } from "@/lib/types";
import { SCORE_UNITS } from "@/lib/types";
import { envNames, fmt, useResults, usd } from "@/lib/useResults";

export default function Economics() {
  const { data, error } = useResults();
  const [env, setEnv] = useState<EnvName | null>(null);
  if (!data) return <Loading error={error} />;
  const envs = envNames(data);
  const current = env ?? envs[0];
  return (
    <>
      <h1>Economics</h1>
      <p className="muted">
        Is Haiku with a taught skill cheaper per correct result than Fable, once the one-time cost of teaching is
        paid?
      </p>
      <DryRunBanner data={data} />
      {envs.length === 0 ? (
        <div className="banner">No test results yet.</div>
      ) : (
        <>
          <EnvTabs envs={envs} value={current} onChange={setEnv} />
          <EnvEconomics r={data.envs[current]!} />
        </>
      )}
    </>
  );
}

function EnvEconomics({ r }: { r: EnvResult }) {
  const be = r.economics.break_even;
  const one = r.economics.one_time;
  return (
    <>
      <h2>Score by arm</h2>
      <div className="card">
        <CIPlot rows={r.arms.map((a) => ({ label: a.label, name: armName(a.label), mean: a.mean, ci: a.ci, color: armColor(a.label) }))} />
        <p className="muted small">{SCORE_UNITS[r.env]}; 95% CIs.</p>
      </div>

      <h2>Cost per correct result</h2>
      <p className="muted small">
        A result is correct when its score is at least {fmt(r.correct_threshold)}
        {r.correct_threshold_note ? ` (${r.correct_threshold_note})` : ""}. Costs include every API call of every
        solve, including invalid ones.
      </p>
      <div className="card table-wrap">
        <table>
          <thead>
            <tr>
              <th>Arm</th><th className="num">Results</th><th className="num">Correct</th>
              <th className="num">Total cost</th><th className="num">Per task</th><th className="num">Per correct</th>
            </tr>
          </thead>
          <tbody>
            {r.arms.map((a) => (
              <tr key={a.label}>
                <td><span style={{ color: armColor(a.label), fontWeight: 600 }}>{a.label}</span> <span className="muted small">{armName(a.label)}</span></td>
                <td className="num">{a.cost?.n ?? a.n_results}</td>
                <td className="num">{a.cost ? `${a.cost.correct} (${fmt((a.cost.correct_rate ?? 0) * 100, 0)}%)` : "n/a"}</td>
                <td className="num">{usd(a.cost?.total)}</td>
                <td className="num">{usd(a.cost?.per_task)}</td>
                <td className="num">{usd(a.cost?.per_correct)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <h2>Break-even</h2>
      <div className="grid2">
        <div className="card">
          <div className="muted small">One-time teaching cost C0</div>
          <div className="stat">{usd(one?.total)}</div>
          {one && Object.keys(one.by_role).length > 0 && (
            <div className="small muted">
              {Object.entries(one.by_role).map(([k, v]) => `${k} ${usd(v)}`).join(" · ")}
            </div>
          )}
        </div>
        <div className="card">
          <div className="muted small">Cost per correct: Fable (C_F) vs Haiku + skill (C_H)</div>
          <div className="stat">{usd(be.C_F)} vs {usd(be.C_H)}</div>
        </div>
        <div className="card">
          <div className="muted small">Break-even N* (correct results)</div>
          <div className="stat">{be.n_star !== null ? be.n_star.toLocaleString() : "none"}</div>
          {be.reason && <div className="small">{be.reason}</div>}
        </div>
      </div>
      {be.status === "break_even" && be.C0 !== null && be.C_F !== null && be.C_H !== null ? (
        <div className="card">
          <BreakEvenChart c0={be.C0} cf={be.C_F} ch={be.C_H} nStar={be.n_star} />
          <p className="small">
            <span style={{ color: "var(--arm-d)" }}>■</span> Fable: N × C_F ·{" "}
            <span style={{ color: "var(--arm-c1)" }}>■</span> Haiku + skill: C0 + N × C_H
          </p>
          <table>
            <thead><tr><th className="num">Correct results</th><th className="num">Fable</th><th className="num">Haiku + skill</th><th>Cheaper</th></tr></thead>
            <tbody>
              {be.at_tasks?.map((row) => (
                <tr key={row.n}>
                  <td className="num">{row.n.toLocaleString()}</td>
                  <td className="num">{usd(row.fable_total)}</td>
                  <td className="num">{usd(row.skill_total)}</td>
                  <td>{row.skill_cheaper ? "Haiku + skill" : "Fable"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <p className="muted small">The break-even chart appears once both costs per correct result are known and Haiku + skill is cheaper.</p>
      )}
      <p className="muted small">
        N* = ceil(C0 / (C_F − C_H)). Using cost per correct result builds quality into the comparison: an arm that is
        rarely correct has a high cost per correct result. All costs use the prices filled in by the experimenter.
      </p>
    </>
  );
}
