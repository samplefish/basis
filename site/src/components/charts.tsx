// Small hand-made SVG charts: a line chart (time series) and a column chart (categories).
//
// Conventions: 2px lines, hairline solid gridlines, columns <= 24px with a 4px rounded end
// (square at the baseline), a legend whenever there are 2+ series, a crosshair tooltip on lines
// and per-bar tooltips on columns, keyboard support (arrow keys), and a table view under each
// chart so no value is only reachable by hovering.
import { useLayoutEffect, useMemo, useRef, useState, type ReactNode } from "react";

/* ---------- shared ---------- */

function useWidth<T extends HTMLElement>() {
  const ref = useRef<T>(null);
  const [width, setWidth] = useState(640);
  useLayoutEffect(() => {
    if (!ref.current) return;
    const ro = new ResizeObserver(([e]) => setWidth(Math.max(240, Math.floor(e.contentRect.width))));
    ro.observe(ref.current);
    return () => ro.disconnect();
  }, []);
  return [ref, width] as const;
}

/** Round axis ticks: ~5 values at 1/2/2.5/5 x 10^n steps covering [min, max]. */
export function niceTicks(min: number, max: number, count = 5): number[] {
  if (!(max > min)) {
    const pad = Math.abs(min) * 0.1 || 1;
    min -= pad;
    max += pad;
  }
  const raw = (max - min) / count;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw) ?? raw;
  const start = Math.floor(min / step) * step;
  const ticks: number[] = [];
  for (let v = start; v <= max + step * 0.5; v += step) ticks.push(Math.round(v / step) * step);
  if (ticks[ticks.length - 1] < max) ticks.push(ticks[ticks.length - 1] + step);
  return ticks;
}

export function TableView({ head, rows }: { head: string[]; rows: (string | number)[][] }) {
  return (
    <details className="table-view">
      <summary>Show as table</summary>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>{head.map((h, i) => <th key={h} className={i ? "num" : ""}>{h}</th>)}</tr>
          </thead>
          <tbody>
            {rows.map((r, i) => (
              <tr key={i}>{r.map((c, j) => <td key={j} className={j ? "num" : ""}>{c}</td>)}</tr>
            ))}
          </tbody>
        </table>
      </div>
    </details>
  );
}

function Tooltip({ x, y, width, children }: { x: number; y: number; width: number; children: ReactNode }) {
  // Flip to the left of the pointer near the right edge so it never leaves the card.
  const left = x > width - 180 ? undefined : x + 14;
  const right = x > width - 180 ? width - x + 14 : undefined;
  return <div className="tooltip" style={{ left, right, top: Math.max(0, y) }}>{children}</div>;
}

/* ---------- line chart ---------- */

export interface LineSeries {
  name: string;
  color: string; // a CSS colour, normally var(--series-1) etc.
  values: (number | null)[]; // aligned with `x`
  width?: number;
}

interface LineChartProps {
  x: string[]; // ISO dates, ascending
  series: LineSeries[];
  format: (v: number) => string; // tooltip/end-label values
  tickFormat?: (v: number) => string; // y-axis ticks (defaults to format)
  dateFormat: (d: string) => string; // tooltip date
  axisDateFormat: (d: string) => string; // x-axis ticks
  height?: number;
  zeroLine?: boolean; // draw y=0 as the baseline (returns, spreads)
  label: string; // accessible name
  endLabels?: boolean;
}

export function LineChart({
  x, series, format, tickFormat = format, dateFormat, axisDateFormat, height = 260, zeroLine, label, endLabels = true,
}: LineChartProps) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<number | null>(null);
  const m = { top: 10, right: endLabels ? 74 : 14, bottom: 26, left: 52 };
  const iw = width - m.left - m.right;
  const ih = height - m.top - m.bottom;

  const { ticks, ys, xs } = useMemo(() => {
    const all = series.flatMap((s) => s.values).filter((v): v is number => v != null && Number.isFinite(v));
    let lo = Math.min(...all), hi = Math.max(...all);
    if (zeroLine) { lo = Math.min(lo, 0); hi = Math.max(hi, 0); }
    const ticks = niceTicks(lo, hi);
    const t0 = ticks[0], t1 = ticks[ticks.length - 1];
    const ys = (v: number) => m.top + ih - ((v - t0) / (t1 - t0 || 1)) * ih;
    const n = Math.max(1, x.length - 1);
    const xs = (i: number) => m.left + (i / n) * iw;
    return { ticks, ys, xs };
  }, [series, x.length, iw, ih, zeroLine, m.top, m.left]);

  const path = (vals: (number | null)[]) => {
    let d = "", pen = false;
    vals.forEach((v, i) => {
      if (v == null || !Number.isFinite(v)) { pen = false; return; }
      d += `${pen ? "L" : "M"}${xs(i).toFixed(1)},${ys(v).toFixed(1)}`;
      pen = true;
    });
    return d;
  };

  // ~5 date ticks, evenly spaced by index.
  const xTicks = useMemo(() => {
    const k = Math.min(6, Math.max(2, Math.floor(iw / 110)));
    return Array.from({ length: k }, (_, j) => Math.round((j * (x.length - 1)) / (k - 1)));
  }, [x.length, iw]);

  // End labels: last value of each series, at the right edge. If two would overlap, drop them
  // all (the legend still names every series) rather than nudging them away from their lines.
  const ends = series.map((s) => {
    let i = s.values.length - 1;
    while (i >= 0 && s.values[i] == null) i--;
    return i >= 0 ? { s, v: s.values[i] as number, y: ys(s.values[i] as number) } : null;
  });
  const endsFit = ends.every((a, i) => !a || ends.every((b, j) => i === j || !b || Math.abs(a.y - b.y) > 15));

  const onMove = (e: React.PointerEvent<SVGSVGElement>) => {
    const r = e.currentTarget.getBoundingClientRect();
    const px = e.clientX - r.left;
    const i = Math.round(((px - m.left) / iw) * (x.length - 1));
    setHover(Math.max(0, Math.min(x.length - 1, i)));
  };
  const onKey = (e: React.KeyboardEvent) => {
    if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
    e.preventDefault();
    const step = e.shiftKey ? 20 : 1;
    setHover((h) => Math.max(0, Math.min(x.length - 1, (h ?? x.length - 1) + (e.key === "ArrowRight" ? step : -step))));
  };

  const baseline = zeroLine ? ys(0) : m.top + ih;

  return (
    <div className="chart-box" ref={ref}>
      {series.length > 1 && (
        <div className="legend">
          {series.map((s) => <span key={s.name}><i style={{ background: s.color }} />{s.name}</span>)}
        </div>
      )}
      <svg
        width={width} height={height} role="img" aria-label={label} tabIndex={0}
        onPointerMove={onMove} onPointerLeave={() => setHover(null)} onKeyDown={onKey} onBlur={() => setHover(null)}
      >
        <g className="axis">
          {ticks.map((t) => (
            <g key={t}>
              <line x1={m.left} x2={m.left + iw} y1={ys(t)} y2={ys(t)} stroke="var(--grid)" />
              <text x={m.left - 8} y={ys(t)} dy="0.32em" textAnchor="end">{tickFormat(t)}</text>
            </g>
          ))}
          <line x1={m.left} x2={m.left + iw} y1={baseline} y2={baseline} stroke="var(--axis)" />
          {xTicks.map((i, j) => (
            <text key={i} x={xs(i)} y={height - 6} textAnchor={j === 0 ? "start" : j === xTicks.length - 1 ? "end" : "middle"}>
              {axisDateFormat(x[i])}
            </text>
          ))}
        </g>
        {series.map((s) => (
          <path key={s.name} d={path(s.values)} fill="none" stroke={s.color} strokeWidth={s.width ?? 2}
                strokeLinejoin="round" strokeLinecap="round" />
        ))}
        {endLabels && endsFit && ends.map((e) => e && (
          <g key={e.s.name}>
            <circle cx={xs(e.s.values.length - 1)} cy={e.y} r={4} fill={e.s.color} stroke="var(--surface)" strokeWidth={2} />
            <text x={m.left + iw + 9} y={e.y} dy="0.32em" fontSize={12} fill="var(--text)" fontWeight={600}>{format(e.v)}</text>
          </g>
        ))}
        {hover != null && (
          <g pointerEvents="none">
            <line x1={xs(hover)} x2={xs(hover)} y1={m.top} y2={m.top + ih} stroke="var(--axis)" />
            {series.map((s) => s.values[hover] != null && (
              <circle key={s.name} cx={xs(hover)} cy={ys(s.values[hover] as number)} r={4.5}
                      fill={s.color} stroke="var(--surface)" strokeWidth={2} />
            ))}
          </g>
        )}
      </svg>
      {hover != null && (
        <Tooltip x={xs(hover)} y={m.top} width={width}>
          <div className="t-date">{dateFormat(x[hover])}</div>
          {series.map((s) => (
            <div className="row" key={s.name}>
              <i style={{ background: s.color }} />
              <b>{s.values[hover] == null ? "–" : format(s.values[hover] as number)}</b>
              <span>{s.name}</span>
            </div>
          ))}
        </Tooltip>
      )}
    </div>
  );
}

/* ---------- column chart ---------- */

export interface Column {
  key: string;
  label: string; // x-axis label
  value: number | null;
  tip?: ReactNode; // extra tooltip lines
  color?: string;
}

interface ColumnChartProps {
  data: Column[];
  format: (v: number) => string;
  tickFormat?: (v: number) => string;
  height?: number;
  color?: string;
  label: string;
  labelEvery?: number; // show every nth x label (auto if omitted)
  valueLabels?: "last" | "none"; // direct label on the last column only
}

export function ColumnChart({
  data, format, tickFormat = format, height = 220, color = "var(--series-1)", label, labelEvery, valueLabels = "last",
}: ColumnChartProps) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<number | null>(null);
  const m = { top: 18, right: 10, bottom: 26, left: 52 };
  const iw = width - m.left - m.right;
  const ih = height - m.top - m.bottom;

  const vals = data.map((d) => d.value).filter((v): v is number => v != null);
  const ticks = niceTicks(Math.min(0, ...vals), Math.max(0, ...vals), 4);
  const t0 = ticks[0], t1 = ticks[ticks.length - 1];
  const ys = (v: number) => m.top + ih - ((v - t0) / (t1 - t0 || 1)) * ih;
  const band = iw / Math.max(1, data.length);
  const bw = Math.max(2, Math.min(24, band - 2)); // <= 24px, and a 2px gap between neighbours
  const cx = (i: number) => m.left + band * i + band / 2;
  const every = labelEvery ?? Math.max(1, Math.ceil(data.length / Math.max(2, Math.floor(iw / 64))));
  const r = Math.min(4, bw / 2);

  // Rounded data end, square baseline end (pointing down for negative values).
  const bar = (i: number, v: number) => {
    const x0 = cx(i) - bw / 2, x1 = cx(i) + bw / 2;
    const yb = ys(0), yv = ys(v);
    const h = Math.abs(yb - yv);
    const rr = Math.min(r, h);
    if (v >= 0) {
      return `M${x0},${yb}V${yv + rr}Q${x0},${yv} ${x0 + rr},${yv}H${x1 - rr}Q${x1},${yv} ${x1},${yv + rr}V${yb}Z`;
    }
    return `M${x0},${yb}V${yv - rr}Q${x0},${yv} ${x0 + rr},${yv}H${x1 - rr}Q${x1},${yv} ${x1},${yv - rr}V${yb}Z`;
  };

  const onKey = (e: React.KeyboardEvent) => {
    if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
    e.preventDefault();
    setHover((h) => Math.max(0, Math.min(data.length - 1, (h ?? data.length - 1) + (e.key === "ArrowRight" ? 1 : -1))));
  };
  const lastIdx = data.length - 1;

  return (
    <div className="chart-box" ref={ref}>
      <svg width={width} height={height} role="img" aria-label={label} tabIndex={0}
           onKeyDown={onKey} onBlur={() => setHover(null)} onPointerLeave={() => setHover(null)}>
        <g className="axis">
          {ticks.map((t) => (
            <g key={t}>
              <line x1={m.left} x2={m.left + iw} y1={ys(t)} y2={ys(t)} stroke={t === 0 ? "var(--axis)" : "var(--grid)"} />
              <text x={m.left - 8} y={ys(t)} dy="0.32em" textAnchor="end">{tickFormat(t)}</text>
            </g>
          ))}
          {data.map((d, i) => (i % every === (lastIdx % every)) && (
            <text key={d.key} x={cx(i)} y={height - 6} textAnchor="middle">{d.label}</text>
          ))}
        </g>
        {data.map((d, i) => d.value != null && (
          <path key={d.key} d={bar(i, d.value)} fill={d.color ?? color}
                opacity={hover == null || hover === i ? 1 : 0.55} />
        ))}
        {valueLabels === "last" && data[lastIdx]?.value != null && (
          <text x={cx(lastIdx)} y={data[lastIdx].value! >= 0 ? ys(data[lastIdx].value!) - 6 : ys(data[lastIdx].value!) + 14}
                textAnchor="end" fontSize={12} fontWeight={600} fill="var(--text)">
            {format(data[lastIdx].value!)}
          </text>
        )}
        {/* Hit targets: the whole band, taller than the bar. */}
        {data.map((d, i) => (
          <rect key={d.key} x={m.left + band * i} y={m.top} width={band} height={ih} fill="transparent"
                onPointerEnter={() => setHover(i)} />
        ))}
      </svg>
      {hover != null && data[hover] && (
        <Tooltip x={cx(hover)} y={m.top} width={width}>
          <div className="t-date">{data[hover].label}</div>
          <div className="row"><b>{data[hover].value == null ? "–" : format(data[hover].value!)}</b></div>
          {data[hover].tip}
        </Tooltip>
      )}
    </div>
  );
}
