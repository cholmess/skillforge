"use client";

export interface JsTrajectory {
  n_machines: number;
  jobs: { id: number; release: number; due: number; weight: number; family: number }[];
  schedule: { job: number; op: number; machine: number; start: number; end: number; setup: number }[];
  completions: number[];
  breakdowns: [number, number][][];
  weighted_tardiness: number;
  wt_edd: number;
  wt_ref: number;
}

function jobColor(id: number, n: number): string {
  return `hsl(${Math.round((id * 360) / Math.max(n, 1))} 55% 55%)`;
}

/** Realized schedule as a Gantt chart: one row per machine, breakdowns shaded, setups hatched. */
export function JobshopGantt({ traj, tMax }: { traj: JsTrajectory; tMax: number }) {
  const W = 640;
  const left = 40;
  const rowH = 26;
  const top = 6;
  const H = top + traj.n_machines * rowH + 26;
  const x = (t: number) => left + (t / tMax) * (W - left - 10);
  const late = new Set(traj.jobs.filter((j) => traj.completions[j.id] > j.due).map((j) => j.id));
  return (
    <svg viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-label="Schedule per machine">
      <defs>
        <pattern id="setup" width="4" height="4" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
          <rect width="2" height="4" fill="var(--muted)" opacity="0.5" />
        </pattern>
      </defs>
      {Array.from({ length: traj.n_machines }, (_, m) => (
        <g key={m}>
          <text x={4} y={top + m * rowH + rowH / 2 + 4} className="muted-text">M{m}</text>
          <line x1={left} x2={W - 10} y1={top + (m + 1) * rowH} y2={top + (m + 1) * rowH} className="axis" />
          {(traj.breakdowns[m] ?? []).map(([a, b]) => (
            <rect key={a} x={x(a)} y={top + m * rowH} width={Math.max(1, x(b) - x(a))} height={rowH - 2}
                  fill="var(--bad)" opacity={0.18}>
              <title>breakdown {a}–{b}</title>
            </rect>
          ))}
        </g>
      ))}
      {traj.schedule.map((e) => {
        const y = top + e.machine * rowH + 3;
        const job = traj.jobs[e.job];
        return (
          <g key={`${e.job}-${e.op}`}>
            <rect x={x(e.start)} y={y} width={Math.max(1, x(e.end) - x(e.start))} height={rowH - 8} rx={2}
                  fill={jobColor(e.job, traj.jobs.length)} stroke={late.has(e.job) ? "var(--bad)" : "none"} strokeWidth={1.5}>
              <title>
                job {e.job} op {e.op}: {e.start}–{e.end} (setup {e.setup}); due {job.due}, weight {job.weight}
                {late.has(e.job) ? `, finished ${traj.completions[e.job]} (late)` : ""}
              </title>
            </rect>
            {e.setup > 0 && <rect x={x(e.start)} y={y} width={Math.max(1, x(e.start + e.setup) - x(e.start))} height={rowH - 8} fill="url(#setup)" />}
            {x(e.end) - x(e.start) > 14 && (
              <text x={x(e.start) + 3} y={y + rowH / 2} style={{ fontSize: 10 }}>{e.job}</text>
            )}
          </g>
        );
      })}
      <text x={left} y={H - 6} className="muted-text">0</text>
      <text x={W - 10} y={H - 6} textAnchor="end" className="muted-text">t = {tMax}</text>
    </svg>
  );
}
