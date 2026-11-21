"use client";

import { useEffect, useRef } from "react";

export interface OcFrame {
  t: number;
  players: { pos: [number, number]; facing: string; held: string | null }[];
  pots: { pos: [number, number]; onions: number; cooking: boolean; ready: boolean; remaining: number | null }[];
  counters: [number, number, string][];
  actions: string[];
  delivered: number;
}

export interface OcTrajectory {
  grid: string[];
  width: number;
  height: number;
  horizon: number;
  soups: number;
  frames: OcFrame[];
}

const CELL = 36;
const TILE_LABEL: Record<string, string> = { O: "onion", D: "dish", P: "pot", S: "serve" };
const ITEM_COLOR: Record<string, string> = { onion: "#e2b007", dish: "#e8e8e8", soup: "#d9541e" };
const FACING: Record<string, [number, number]> = { N: [0, -1], S: [0, 1], E: [1, 0], W: [-1, 0] };

function cssVar(name: string): string {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || "#888";
}

/** Draws one frame of an Overcooked trajectory on a canvas. Player 1 = policy, player 2 = partner. */
export function OvercookedCanvas({ traj, t }: { traj: OcTrajectory; t: number }) {
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const cv = ref.current;
    if (!cv) return;
    const ctx = cv.getContext("2d")!;
    const dpr = window.devicePixelRatio || 1;
    cv.width = traj.width * CELL * dpr;
    cv.height = traj.height * CELL * dpr;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    const f = traj.frames[Math.min(t, traj.frames.length - 1)];
    const floor = cssVar("--grid-floor");
    const counter = cssVar("--grid-counter");
    const line = cssVar("--grid-line");
    const text = cssVar("--text");

    traj.grid.forEach((row, y) =>
      [...row].forEach((c, x) => {
        ctx.fillStyle = c === " " ? floor : counter;
        ctx.fillRect(x * CELL, y * CELL, CELL, CELL);
        ctx.strokeStyle = line;
        ctx.strokeRect(x * CELL + 0.5, y * CELL + 0.5, CELL - 1, CELL - 1);
        if (TILE_LABEL[c]) {
          ctx.fillStyle = c === "O" ? ITEM_COLOR.onion : c === "D" ? "#cfd6df" : c === "S" ? "#7bc47f" : "#5a5f66";
          ctx.fillRect(x * CELL + 5, y * CELL + 5, CELL - 10, CELL - 10);
          ctx.fillStyle = c === "P" ? "#fff" : "#222";
          ctx.font = "10px system-ui";
          ctx.textAlign = "center";
          ctx.fillText(TILE_LABEL[c], x * CELL + CELL / 2, y * CELL + CELL / 2 + 3);
        }
      }),
    );

    for (const [x, y, item] of f.counters) dot(ctx, x, y, ITEM_COLOR[item] ?? "#999", 7);

    for (const p of f.pots) {
      const [x, y] = p.pos;
      ctx.fillStyle = p.ready ? "#2e9d57" : p.cooking ? "#d9541e" : "#fff";
      ctx.font = "bold 11px system-ui";
      ctx.textAlign = "center";
      const label = p.ready ? "ready" : p.cooking ? `${p.remaining ?? ""}` : p.onions ? `${p.onions}/3` : "";
      ctx.fillText(label, x * CELL + CELL / 2, y * CELL + CELL - 4);
    }

    f.players.forEach((p, i) => {
      const [x, y] = p.pos;
      const cx = x * CELL + CELL / 2;
      const cy = y * CELL + CELL / 2;
      ctx.beginPath();
      ctx.arc(cx, cy, CELL * 0.34, 0, Math.PI * 2);
      ctx.fillStyle = i === 0 ? "#2f5fd0" : "#8a8f98";
      ctx.fill();
      const [dx, dy] = FACING[p.facing] ?? [0, 0];
      ctx.beginPath();
      ctx.moveTo(cx + dx * CELL * 0.45, cy + dy * CELL * 0.45);
      ctx.lineTo(cx + dx * CELL * 0.2 - dy * 6, cy + dy * CELL * 0.2 + dx * 6);
      ctx.lineTo(cx + dx * CELL * 0.2 + dy * 6, cy + dy * CELL * 0.2 - dx * 6);
      ctx.fillStyle = text;
      ctx.fill();
      ctx.fillStyle = "#fff";
      ctx.font = "bold 12px system-ui";
      ctx.textAlign = "center";
      ctx.fillText(String(i + 1), cx, cy + 4);
      if (p.held) dot(ctx, x, y, ITEM_COLOR[p.held] ?? "#999", 6, 0.32, -0.32);
    });
  }, [traj, t]);
  return <canvas ref={ref} style={{ aspectRatio: `${traj.width} / ${traj.height}` }} />;
}

function dot(ctx: CanvasRenderingContext2D, x: number, y: number, color: string, r: number, ox = 0, oy = 0) {
  ctx.beginPath();
  ctx.arc(x * CELL + CELL / 2 + ox * CELL, y * CELL + CELL / 2 + oy * CELL, r, 0, Math.PI * 2);
  ctx.fillStyle = color;
  ctx.fill();
  ctx.strokeStyle = "#0006";
  ctx.stroke();
}
