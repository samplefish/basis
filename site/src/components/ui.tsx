import { Link } from "react-router";
import type { Direction, Finding, Signal } from "../lib/data";

export function StatTile({ label, value, delta }: { label: string; value: string; delta?: string }) {
  return (
    <div className="card tile">
      <div className="label">{label}</div>
      <div className="value">{value}</div>
      {delta && <div className="delta">{delta}</div>}
    </div>
  );
}

const ARROW: Record<Direction, string> = { up: "▲", down: "▼", neutral: "●" };

/** A signed value with an arrow and colour; the sign and arrow carry it without colour. */
export function Change({ value, text }: { value: number | null | undefined; text: string }) {
  if (value == null || !Number.isFinite(value)) return <span className="muted">–</span>;
  // Below what the text shows (e.g. -0.0004 prints as 0.0%), don't draw an arrow either.
  const dir = value > 0.0005 ? "up" : value < -0.0005 ? "down" : "neutral";
  return <span className={`dir ${dir}`}>{dir === "neutral" ? "" : ARROW[dir] + " "}{text}</span>;
}

export function SignalBadge({ signal }: { signal: Signal | null | undefined }) {
  if (!signal) return <span className="muted">–</span>;
  const label = { bullish: "▲ Bullish", bearish: "▼ Bearish", neutral: "No call" }[signal];
  return <span className={`badge ${signal}`}><span className="dot" />{label}</span>;
}

const KIND_LABEL: Record<string, string> = {
  weekly_move: "Weekly move",
  high_52w: "52-week high",
  low_52w: "52-week low",
  volume_spike: "Volume",
  news_spike: "News",
  signal_bullish: "Model call",
  signal_bearish: "Model call",
  signal_summary: "Model calls",
  revenue_growth: "Fundamentals",
  macro_t10y2y: "Rates",
  macro_cpiaucsl: "Inflation",
  macro_unrate: "Jobs",
};

export function FindingCard({ f }: { f: Finding }) {
  const body = (
    <>
      <div className={`icon ${f.direction}`} aria-hidden>{ARROW[f.direction]}</div>
      <div>
        <h3>{f.headline}</h3>
        <p>{f.detail}</p>
        <div className="tag">
          {KIND_LABEL[f.kind] ?? f.kind}
          {f.ticker && <> · {f.ticker} →</>}
        </div>
      </div>
    </>
  );
  return f.ticker
    ? <Link to={`/ticker/${f.ticker}`} className="card finding">{body}</Link>
    : <div className="card finding">{body}</div>;
}

export function Loading({ error }: { error?: Error }) {
  return error
    ? <p className="error">Couldn't load data ({error.message}).</p>
    : <p className="loading">Loading…</p>;
}

export function Seg<T extends string>({ options, value, onChange, label }: {
  options: { value: T; label: string }[]; value: T; onChange: (v: T) => void; label: string;
}) {
  return (
    <div className="seg" role="group" aria-label={label}>
      {options.map((o) => (
        <button key={o.value} aria-pressed={o.value === value} onClick={() => onChange(o.value)}>{o.label}</button>
      ))}
    </div>
  );
}
