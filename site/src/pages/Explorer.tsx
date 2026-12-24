import { useMemo, useState } from "react";
import { useNavigate } from "react-router";
import { useData, type TickerSummary } from "../lib/data";
import { pct, price } from "../lib/format";
import { Change, Loading, SignalBadge } from "../components/ui";

type Key = keyof TickerSummary;
const COLS: { key: Key; label: string; num?: boolean; render: (t: TickerSummary) => React.ReactNode }[] = [
  { key: "ticker", label: "Ticker", render: (t) => <b>{t.ticker}</b> },
  { key: "name", label: "Name", render: (t) => t.name },
  { key: "close", label: "Close", num: true, render: (t) => price(t.close) },
  { key: "return_1d", label: "1 day", num: true, render: (t) => <Change value={t.return_1d} text={pct(t.return_1d)} /> },
  { key: "return_5d", label: "1 week", num: true, render: (t) => <Change value={t.return_5d} text={pct(t.return_5d)} /> },
  { key: "return_21d", label: "1 month", num: true, render: (t) => <Change value={t.return_21d} text={pct(t.return_21d)} /> },
  { key: "return_252d", label: "1 year", num: true, render: (t) => <Change value={t.return_252d} text={pct(t.return_252d)} /> },
  { key: "pct_from_high_252d", label: "From 52w high", num: true, render: (t) => pct(t.pct_from_high_252d) },
  { key: "signal", label: "Model", render: (t) => t.asset_type === "etf" ? <span className="muted">ETF</span> : <SignalBadge signal={t.signal} /> },
  { key: "articles_7d", label: "News, 7d", num: true, render: (t) => t.articles_7d ?? "–" },
  { key: "latest_revenue_yoy", label: "Revenue YoY", num: true, render: (t) => pct(t.latest_revenue_yoy, 0) },
];

export default function Explorer() {
  const { data, error } = useData<TickerSummary[]>("tickers.json");
  const [sector, setSector] = useState("all");
  const [q, setQ] = useState("");
  const [sort, setSort] = useState<{ key: Key; desc: boolean }>({ key: "return_5d", desc: true });
  const navigate = useNavigate();

  const rows = useMemo(() => {
    if (!data) return [];
    const ql = q.trim().toLowerCase();
    return data
      .filter((t) => sector === "all" || t.sector === sector)
      .filter((t) => !ql || t.ticker.toLowerCase().includes(ql) || t.name.toLowerCase().includes(ql))
      .sort((a, b) => {
        const av = a[sort.key], bv = b[sort.key];
        if (av == null) return 1;
        if (bv == null) return -1;
        const c = typeof av === "number" && typeof bv === "number" ? av - bv : String(av).localeCompare(String(bv));
        return sort.desc ? -c : c;
      });
  }, [data, sector, q, sort]);

  if (!data) return <Loading error={error} />;
  const sectors = [...new Set(data.map((t) => t.sector))].sort();

  return (
    <div className="stack">
      <section className="hero">
        <h1>Explorer</h1>
        <p>Every ticker on the watchlist. Returns include dividends. Click a column to sort, a row to open the ticker.</p>
      </section>
      <section>
        <div className="filters">
          <input type="search" placeholder="Search ticker or name" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search" />
          <select value={sector} onChange={(e) => setSector(e.target.value)} aria-label="Sector">
            <option value="all">All sectors</option>
            {sectors.map((s) => <option key={s}>{s}</option>)}
          </select>
          <span className="muted small">{rows.length} of {data.length}</span>
        </div>
        <div className="card table-wrap" style={{ padding: 0 }}>
          <table>
            <thead>
              <tr>
                {COLS.map((c) => (
                  <th key={c.key} className={c.num ? "num" : ""}
                      aria-sort={sort.key === c.key ? (sort.desc ? "descending" : "ascending") : "none"}>
                    <button onClick={() => setSort((s) => ({ key: c.key, desc: s.key === c.key ? !s.desc : !!c.num }))}>
                      {c.label}{sort.key === c.key ? (sort.desc ? " ↓" : " ↑") : ""}
                    </button>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((t) => (
                <tr key={t.ticker} className="link" tabIndex={0}
                    onClick={() => navigate(`/ticker/${t.ticker}`)}
                    onKeyDown={(e) => e.key === "Enter" && navigate(`/ticker/${t.ticker}`)}>
                  {COLS.map((c) => <td key={c.key} className={c.num ? "num" : ""}>{c.render(t)}</td>)}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
