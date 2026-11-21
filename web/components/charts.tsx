"use client";

import type { CI } from "@/lib/types";
import { fmt, usd } from "@/lib/useResults";

interface Row {
  label: string;
  name: string;
  mean: number | null;
  ci: CI;
  color: string;
}

function extent(rows: Row[], zero: boolean): [number, number] {
  const vals = rows.flatMap((r) => [r.ci[0], r.ci[1], r.mean]).filter((v): v is number => v !== null);
  if (zero) vals.push(0);
  if (!vals.length) return [0, 1];
  let lo = Math.min(...vals);
  let hi = Math.max(...vals);
  if (lo === hi) {
    lo -= 0.5;
    hi += 0.5;
  }
  const pad = (hi - lo) * 0.08;
  return [lo - pad, hi + pad];
}

/** Horizontal dot-and-whisker chart: mean with 95% CI per row. */
export function CIPlot({ rows, zeroLine = false, unit }: { rows: Row[]; zeroLine?: boolean; unit?: string }) {
  const W = 640;
  const left = 210;
  const right = 70;
  const rowH = 30;
  const top = 8;
  const H = top + rows.length * rowH + 30;
  const [lo, hi] = extent(rows, zeroLine);
  const x = (v: number) => left + ((v - lo) / (hi - lo)) * (W - left - right);
  const ticks = niceTicks(lo, hi, 5);
  return (
    <svg viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-label="Means with 95% confidence intervals">
      {ticks.map((t) => (
        <g key={t}>
          <line x1={x(t)} x2={x(t)} y1={top} y2={H - 24} className="axis" />
          <text x={x(t)} y={H - 8} textAnchor="middle" className="muted-text">{fmtTick(t)}</text>
        </g>
      ))}
      {zeroLine && lo < 0 && hi > 0 && <line x1={x(0)} x2={x(0)} y1={top} y2={H - 24} stroke="var(--muted)" strokeDasharray="4 3" />}
      {rows.map((r, i) => {
        const y = top + i * rowH + rowH / 2;
        return (
          <g key={r.label}>
            <text x={left - 10} y={y + 4} textAnchor="end">{r.name}</text>
            {r.ci[0] !== null && r.ci[1] !== null && (
              <line x1={x(r.ci[0])} x2={x(r.ci[1])} y1={y} y2={y} stroke={r.color} strokeWidth={2.5} strokeLinecap="round" />
            )}
            {r.mean !== null && <circle cx={x(r.mean)} cy={y} r={5.5} fill={r.color} />}
            <text x={W - right + 8} y={y + 4} className="muted-text">{fmt(r.mean)}</text>
          </g>
        );
      })}
      {unit && <title>{unit}</title>}
    </svg>
  );
}

/** Score at each skill snapshot (C1 learning curve), with 95% CIs. */
export function LearningCurve({ points, color }: { points: { snapshot: number; mean: number | null; ci: CI }[]; color: string }) {
  const W = 640;
  const H = 220;
  const m = { l: 50, r: 20, t: 14, b: 36 };
  const vals = points.flatMap((p) => [p.ci[0], p.ci[1], p.mean]).filter((v): v is number => v !== null);
  let lo = vals.length ? Math.min(...vals) : 0;
  let hi = vals.length ? Math.max(...vals) : 1;
  if (lo === hi) {
    lo -= 0.5;
    hi += 0.5;
  }
  const snaps = points.map((p) => p.snapshot);
  const sx = (s: number) =>
    snaps.length < 2 ? (m.l + W - m.r) / 2 : m.l + ((s - snaps[0]) / (snaps[snaps.length - 1] - snaps[0])) * (W - m.l - m.r);
  const sy = (v: number) => H - m.b - ((v - lo) / (hi - lo)) * (H - m.t - m.b);
  const path = points.filter((p) => p.mean !== null).map((p, i) => `${i ? "L" : "M"}${sx(p.snapshot)},${sy(p.mean!)}`).join("");
  return (
    <svg viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-label="Learning curve across skill versions">
      {niceTicks(lo, hi, 4).map((t) => (
        <g key={t}>
          <line x1={m.l} x2={W - m.r} y1={sy(t)} y2={sy(t)} className="axis" />
          <text x={m.l - 8} y={sy(t) + 4} textAnchor="end" className="muted-text">{fmtTick(t)}</text>
        </g>
      ))}
      <path d={path} fill="none" stroke={color} strokeWidth={2} />
      {points.map((p) => (
        <g key={p.snapshot}>
          {p.ci[0] !== null && p.ci[1] !== null && (
            <line x1={sx(p.snapshot)} x2={sx(p.snapshot)} y1={sy(p.ci[0])} y2={sy(p.ci[1])} stroke={color} strokeWidth={2} />
          )}
          {p.mean !== null && <circle cx={sx(p.snapshot)} cy={sy(p.mean)} r={5} fill={color} />}
          <text x={sx(p.snapshot)} y={H - 12} textAnchor="middle" className="muted-text">skill v{p.snapshot}</text>
        </g>
      ))}
    </svg>
  );
}

/** Cumulative cost vs number of correct results: Fable (N * C_F) vs skill (C0 + N * C_H), log x axis. */
export function BreakEvenChart({ c0, cf, ch, nStar }: { c0: number; cf: number; ch: number; nStar: number | null }) {
  const W = 640;
  const H = 280;
  const m = { l: 64, r: 20, t: 14, b: 40 };
  const nMax = 10000;
  const lx = (n: number) => m.l + (Math.log10(n) / Math.log10(nMax)) * (W - m.l - m.r);
  // Log-log: costs span orders of magnitude, and the crossing at N* must stay visible.
  const yMax = Math.max(nMax * cf, c0 + nMax * ch);
  const yMin = Math.max(1e-6, Math.min(cf, c0 + ch) / 2);
  const ly0 = Math.log10(yMin);
  const ly1 = Math.log10(yMax);
  const sy = (v: number) => H - m.b - ((Math.log10(Math.max(v, yMin)) - ly0) / (ly1 - ly0)) * (H - m.t - m.b);
  const ns = Array.from({ length: 121 }, (_, i) => Math.pow(10, (i / 120) * Math.log10(nMax)));
  const line = (f: (n: number) => number) => ns.map((n, i) => `${i ? "L" : "M"}${lx(n)},${sy(f(n))}`).join("");
  const yTicks = [];
  for (let e = Math.ceil(ly0); e <= Math.floor(ly1); e++) yTicks.push(Math.pow(10, e));
  return (
    <svg viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-label="Cumulative cost against number of correct results">
      {[1, 10, 100, 1000, 10000].map((n) => (
        <g key={n}>
          <line x1={lx(n)} x2={lx(n)} y1={m.t} y2={H - m.b} className="axis" />
          <text x={lx(n)} y={H - m.b + 16} textAnchor="middle" className="muted-text">{n.toLocaleString()}</text>
        </g>
      ))}
      {yTicks.map((t) => (
        <g key={t}>
          <line x1={m.l} x2={W - m.r} y1={sy(t)} y2={sy(t)} className="axis" />
          <text x={m.l - 8} y={sy(t) + 4} textAnchor="end" className="muted-text">{usd(t)}</text>
        </g>
      ))}
      <path d={line((n) => n * cf)} fill="none" stroke="var(--arm-d)" strokeWidth={2.5} />
      <path d={line((n) => c0 + n * ch)} fill="none" stroke="var(--arm-c1)" strokeWidth={2.5} />
      {nStar !== null && nStar <= nMax && (
        <g>
          <line x1={lx(Math.max(1, nStar))} x2={lx(Math.max(1, nStar))} y1={m.t} y2={H - m.b} stroke="var(--muted)" strokeDasharray="4 3" />
          <text x={lx(Math.max(1, nStar)) + 6} y={m.t + 12}>N* = {nStar.toLocaleString()}</text>
        </g>
      )}
      <text x={(m.l + W - m.r) / 2} y={H - 4} textAnchor="middle" className="muted-text">correct results (log scale; cost axis also log)</text>
    </svg>
  );
}

export function niceTicks(lo: number, hi: number, n: number): number[] {
  const span = hi - lo;
  if (span <= 0) return [lo];
  const step0 = span / n;
  const mag = Math.pow(10, Math.floor(Math.log10(step0)));
  const step = [1, 2, 2.5, 5, 10].map((f) => f * mag).find((s) => span / s <= n) ?? 10 * mag;
  const out = [];
  for (let t = Math.ceil(lo / step) * step; t <= hi + 1e-9; t += step) out.push(Number(t.toFixed(10)));
  return out;
}

function fmtTick(t: number): string {
  return Math.abs(t) >= 100 ? t.toFixed(0) : Math.abs(t) >= 1 ? String(Number(t.toFixed(2))) : String(Number(t.toFixed(3)));
}
