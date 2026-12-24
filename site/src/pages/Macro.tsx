import { useState } from "react";
import { useData, type MacroSeries } from "../lib/data";
import { date, month, num, pct } from "../lib/format";
import { LineChart, TableView, type LineSeries } from "../components/charts";
import { Loading, Seg } from "../components/ui";

type Range = "2y" | "5y" | "10y";
const YEARS: Record<Range, number> = { "2y": 2, "5y": 5, "10y": 10 };

interface Panel {
  title: string;
  note: string;
  series: { id: string; name: string; color: string; yoy?: boolean }[];
  format: (v: number) => string;
  tick?: (v: number) => string;
  zero?: boolean;
}

const PANELS: Panel[] = [
  { title: "Treasury yields", note: "10-year and 2-year, daily (one point per week shown).",
    series: [{ id: "DGS10", name: "10-year", color: "var(--series-1)" }, { id: "DGS2", name: "2-year", color: "var(--series-2)" }],
    format: (v) => `${v.toFixed(2)}%`, tick: (v) => `${v}%` },
  { title: "Yield curve: 10-year minus 2-year", note: "Below zero = inverted, which has preceded most US recessions.",
    series: [{ id: "T10Y2Y", name: "10y − 2y", color: "var(--series-1)" }], format: (v) => `${v > 0 ? "+" : ""}${v.toFixed(2)} pts`, tick: (v) => `${v}`, zero: true },
  { title: "Federal funds rate", note: "Monthly average of the Fed's policy rate.",
    series: [{ id: "FEDFUNDS", name: "Fed funds", color: "var(--series-1)" }], format: (v) => `${v.toFixed(2)}%`, tick: (v) => `${v}%` },
  { title: "Inflation (CPI, year over year)", note: "Change in the Consumer Price Index vs 12 months earlier.",
    series: [{ id: "CPIAUCSL", name: "CPI YoY", color: "var(--series-1)", yoy: true }], format: (v) => pct(v), tick: (v) => pct(v, 0, false), zero: true },
  { title: "Unemployment rate", note: "Monthly, seasonally adjusted.",
    series: [{ id: "UNRATE", name: "Unemployment", color: "var(--series-1)" }], format: (v) => `${v.toFixed(1)}%`, tick: (v) => `${v}%` },
  { title: "Real GDP growth (year over year)", note: "Inflation-adjusted output vs 4 quarters earlier.",
    series: [{ id: "GDPC1", name: "Real GDP YoY", color: "var(--series-1)", yoy: true }], format: (v) => pct(v), tick: (v) => pct(v, 0, false), zero: true },
  { title: "US dollar index (broad)", note: "Trade-weighted value of the dollar vs major partners. Jan 2006 = 100.",
    series: [{ id: "DTWEXBGS", name: "Dollar index", color: "var(--series-1)" }], format: (v) => num(v, 1) },
];

export default function Macro() {
  const { data, error } = useData<MacroSeries[]>("macro.json");
  const [range, setRange] = useState<Range>("5y");
  if (!data) return <Loading error={error} />;
  const byId = new Map(data.map((s) => [s.series_id, s]));
  const latest = Math.max(...data.flatMap((s) => s.points.map((p) => Date.parse(p.d))));
  const from = new Date(latest - YEARS[range] * 365.25 * 864e5).toISOString().slice(0, 10);

  return (
    <div className="stack">
      <section className="hero">
        <h1>Macro backdrop</h1>
        <p>Rates, inflation, jobs and growth from FRED (Federal Reserve Bank of St. Louis), refreshed daily with revisions.</p>
      </section>
      <section>
        <div className="filters">
          <Seg label="Date range" value={range} onChange={setRange}
               options={[{ value: "2y", label: "2Y" }, { value: "5y", label: "5Y" }, { value: "10y", label: "10Y" }]} />
        </div>
        <div className="grid two">
          {PANELS.map((p) => {
            const first = byId.get(p.series[0].id);
            if (!first) return null;
            // The first series sets the dates; others are matched to them by date.
            const pts = first.points.filter((q) => q.d >= from && (!p.series[0].yoy || q.change_yoy != null));
            const x = pts.map((q) => q.d);
            const series: LineSeries[] = p.series.map((s) => {
              const m = new Map((byId.get(s.id)?.points ?? []).map((q) => [q.d, s.yoy ? q.change_yoy : q.value]));
              return { name: s.name, color: s.color, values: x.map((d) => m.get(d) ?? null) };
            });
            if (x.length < 2) return null;
            return (
              <div className="card chart" key={p.title}>
                <h3>{p.title}</h3>
                <p className="muted small">{p.note} Latest: {date(x[x.length - 1])}.</p>
                <LineChart x={x} series={series} label={p.title} format={p.format} tickFormat={p.tick}
                           zeroLine={p.zero} dateFormat={date} axisDateFormat={month} height={220} />
                <TableView head={["Date", ...series.map((s) => s.name)]}
                           rows={x.map((d, i) => [d, ...series.map((s) => (s.values[i] == null ? "–" : p.format(s.values[i]!)))]).reverse()} />
              </div>
            );
          })}
        </div>
      </section>
      <p className="notice">
        VIX and high-yield credit spreads are collected too, but they're licensed data (Cboe, ICE BofA), so they stay in
        the warehouse and aren't republished here.
      </p>
    </div>
  );
}
