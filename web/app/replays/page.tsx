"use client";

import { useEffect, useMemo, useState } from "react";
import { DryRunBanner, EnvTabs, Loading, armColor, armName } from "@/components/common";
import { JobshopGantt, type JsTrajectory } from "@/components/JobshopGantt";
import { OvercookedCanvas, type OcTrajectory } from "@/components/OvercookedReplay";
import type { EnvName, EnvResult } from "@/lib/types";
import { envNames, useResults } from "@/lib/useResults";

export default function Replays() {
  const { data, error } = useResults();
  const [env, setEnv] = useState<EnvName | null>(null);
  if (!data) return <Loading error={error} />;
  const envs = envNames(data).filter((e) => data.envs[e]!.replays.length);
  const current = env ?? envs[0];
  return (
    <>
      <h1>Replays</h1>
      <p className="muted">
        One test instance, first repeat, side by side: Fable cold (D), Haiku with the final mentored skill, and
        Haiku cold (A). Each replay is the scored run, re-simulated from the policy&apos;s recorded actions.
      </p>
      <DryRunBanner data={data} />
      {envs.length === 0 ? (
        <div className="banner">No replays yet.</div>
      ) : (
        <>
          <EnvTabs envs={envs} value={current} onChange={setEnv} />
          <EnvReplays key={current} r={data.envs[current]!} />
        </>
      )}
    </>
  );
}

function EnvReplays({ r }: { r: EnvResult }) {
  const [iid, setIid] = useState(r.replays[0].instance_id);
  const entry = r.replays.find((x) => x.instance_id === iid) ?? r.replays[0];
  const [trajs, setTrajs] = useState<Record<string, unknown> | null>(null);
  useEffect(() => {
    setTrajs(null);
    Promise.all(
      Object.entries(entry.files).map(([label, url]) => fetch(url).then((res) => res.json()).then((t) => [label, t] as const)),
    ).then((pairs) => setTrajs(Object.fromEntries(pairs)));
  }, [entry]);
  return (
    <>
      <div className="controls">
        <label htmlFor="inst">Test instance</label>
        <select id="inst" value={iid} onChange={(e) => setIid(e.target.value)}>
          {r.replays.map((x) => <option key={x.instance_id}>{x.instance_id}</option>)}
        </select>
      </div>
      {!trajs ? (
        <p className="muted">Loading replay…</p>
      ) : r.env === "overcooked" ? (
        <OvercookedView trajs={trajs as Record<string, OcTrajectory>} />
      ) : (
        <JobshopView trajs={trajs as Record<string, JsTrajectory>} />
      )}
    </>
  );
}

function OvercookedView({ trajs }: { trajs: Record<string, OcTrajectory> }) {
  const n = Math.max(...Object.values(trajs).map((t) => t.frames.length));
  const [t, setT] = useState(0);
  const [playing, setPlaying] = useState(false);
  useEffect(() => {
    if (!playing) return;
    const id = setInterval(() => setT((v) => (v + 1 >= n ? (setPlaying(false), v) : v + 1)), 60);
    return () => clearInterval(id);
  }, [playing, n]);
  return (
    <>
      <div className="controls">
        <button onClick={() => setPlaying((p) => !p)}>{playing ? "Pause" : "Play"}</button>
        <button onClick={() => setT((v) => Math.max(0, v - 1))} aria-label="Step back">‹</button>
        <button onClick={() => setT((v) => Math.min(n - 1, v + 1))} aria-label="Step forward">›</button>
        <input type="range" min={0} max={n - 1} value={t} onChange={(e) => setT(Number(e.target.value))} aria-label="Time step" />
        <span className="mono">t = {t}</span>
      </div>
      <div className="replay-grid">
        {Object.entries(trajs).map(([label, tr]) => {
          const f = tr.frames[Math.min(t, tr.frames.length - 1)];
          return (
            <div key={label} className="card">
              <div style={{ color: armColor(label), fontWeight: 600 }}>{armName(label)}</div>
              <div className="small muted">soups delivered: {f.delivered} (final {tr.soups})</div>
              <OvercookedCanvas traj={tr} t={t} />
            </div>
          );
        })}
      </div>
      <p className="muted small">Blue 1 = the policy, grey 2 = the fixed partner. Dots show held items and items on counters; pots show onions or cooking time.</p>
    </>
  );
}

function JobshopView({ trajs }: { trajs: Record<string, JsTrajectory> }) {
  const tMax = useMemo(() => Math.max(...Object.values(trajs).flatMap((t) => t.completions)), [trajs]);
  return (
    <>
      {Object.entries(trajs).map(([label, tr]) => (
        <div key={label} className="card">
          <div style={{ color: armColor(label), fontWeight: 600 }}>{armName(label)}</div>
          <div className="small muted">
            weighted tardiness {tr.weighted_tardiness} · EDD rule {tr.wt_edd} · hindsight reference {tr.wt_ref}
          </div>
          <JobshopGantt traj={tr} tMax={tMax} />
        </div>
      ))}
      <p className="muted small">
        One realized scenario. Colors are jobs; hatching marks setups, red shading marks breakdowns, red outlines mark
        jobs that finished late. Hover a bar for details.
      </p>
    </>
  );
}
