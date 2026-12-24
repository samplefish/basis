import { Link } from "react-router";
import { useData, type Finding, type Meta, type Scoreboard, type TickerSummary } from "../lib/data";
import { date, pct } from "../lib/format";
import { FindingCard, Loading, StatTile } from "../components/ui";

const GROUPS: { title: string; blurb: string; kinds: (k: string) => boolean }[] = [
  { title: "Market movers", blurb: "Unusual moves for each ticker's own volatility, new 52-week highs and lows, heavy volume.",
    kinds: (k) => ["weekly_move", "high_52w", "low_52w", "volume_spike"].includes(k) },
  { title: "Model calls", blurb: "Where the momentum model changed its mind this week.",
    kinds: (k) => k.startsWith("signal_") },
  { title: "Fundamentals", blurb: "Revenue growth speeding up or slowing down, from the latest SEC filings.",
    kinds: (k) => k === "revenue_growth" },
  { title: "News", blurb: "Days with far more coverage than usual.", kinds: (k) => k === "news_spike" },
  { title: "Macro backdrop", blurb: "Rates, inflation and jobs, from FRED.", kinds: (k) => k.startsWith("macro_") },
];

export default function Home() {
  const meta = useData<Meta>("meta.json");
  const findings = useData<Finding[]>("findings.json");
  const tickers = useData<TickerSummary[]>("tickers.json");
  const board = useData<Scoreboard>("scoreboard.json");

  if (!meta.data || !findings.data || !tickers.data || !board.data) {
    return <Loading error={meta.error ?? findings.error ?? tickers.error ?? board.error} />;
  }
  const spy = tickers.data.find((t) => t.ticker === "SPY");
  const stocks = tickers.data.filter((t) => t.asset_type === "stock");
  const bull = stocks.filter((t) => t.signal === "bullish").length;
  const bear = stocks.filter((t) => t.signal === "bearish").length;
  const bt = board.data.rows.find((r) => r.sample === "backtest" && r.period === "all" && r.signal === "bullish");
  const top = [...stocks].sort((a, b) => (b.return_5d ?? -9) - (a.return_5d ?? -9))[0];

  return (
    <div className="stack">
      <section className="hero">
        <h1>What the market data says today</h1>
        <p>
          Findings for {tickers.data.length} US stocks and ETFs, as of the {date(meta.data.as_of)} close. Written by SQL
          rules over a daily pipeline: Airflow pulls prices, SEC filings, news and macro data into Databricks, dbt models
          it, and this page is rebuilt from the results. <Link to="/about">How it's built →</Link>
        </p>
      </section>

      <section className="grid tiles">
        <StatTile label="S&P 500 (SPY) this week" value={pct(spy?.return_5d)} delta={`${pct(spy?.return_252d)} over the past year`} />
        <StatTile label="Best stock this week" value={top ? `${top.ticker} ${pct(top.return_5d)}` : "–"} delta={top?.name} />
        <StatTile label="Model calls today" value={`${bull} ▲  ${bear} ▼`} delta={`${bull} bullish, ${bear} bearish, of ${stocks.length} stocks`} />
        <StatTile label="Bullish calls that beat SPY" value={pct(bt?.hit_rate, 1, false)}
                  delta={bt ? `vs ${pct(bt.base_rate, 1, false)} by chance · backtest since ${bt.first_signal_date.slice(0, 4)}` : undefined} />
      </section>

      {GROUPS.map((g) => {
        // At most 6 per group (already sorted by score), so one busy rule can't take over the page.
        const items = findings.data!.filter((f) => g.kinds(f.kind)).slice(0, 6);
        if (!items.length) return null;
        return (
          <section key={g.title}>
            <div className="section-head">
              <div>
                <h2>{g.title}</h2>
                <p className="muted small">{g.blurb}</p>
              </div>
            </div>
            <div className="grid cards">{items.map((f) => <FindingCard key={f.finding_id} f={f} />)}</div>
          </section>
        );
      })}

      <p className="notice">
        These are descriptive statistics and a simple, published rule, not investment advice. The model's full track
        record, including where it doesn't work, is on the <Link to="/signals">Signals</Link> page.
      </p>
    </div>
  );
}
