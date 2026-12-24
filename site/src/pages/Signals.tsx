import { Link } from "react-router";
import { useData, type Meta, type Scoreboard, type TickerSummary } from "../lib/data";
import { date, pct, pts } from "../lib/format";
import { ColumnChart, TableView } from "../components/charts";
import { Loading, SignalBadge, StatTile } from "../components/ui";

export default function Signals() {
  const meta = useData<Meta>("meta.json");
  const board = useData<Scoreboard>("scoreboard.json");
  const tickers = useData<TickerSummary[]>("tickers.json");
  if (!meta.data || !board.data || !tickers.data) return <Loading error={meta.error ?? board.error ?? tickers.error} />;

  const H = meta.data.signal_horizon_days;
  const asOf = meta.data.as_of;
  const rows = board.data.rows;
  const get = (sample: string, period: string, signal: string) =>
    rows.find((r) => r.sample === sample && r.period === period && r.signal === signal);
  const bull = get("backtest", "all", "bullish");
  const bear = get("backtest", "all", "bearish");
  const liveBull = get("live", "all", "bullish");
  const liveBear = get("live", "all", "bearish");
  const liveCalls = (liveBull?.calls ?? 0) + (liveBear?.calls ?? 0);
  const liveHits = (liveBull?.hits ?? 0) + (liveBear?.hits ?? 0);
  const firstScore = new Date(Date.parse(meta.data.signal_live_since) + Math.ceil((H * 7) / 5 + 2) * 864e5).toISOString().slice(0, 10);

  const years = (signal: "bullish" | "bearish") =>
    rows.filter((r) => r.sample === "backtest" && r.signal === signal && r.period !== "all")
      .sort((a, b) => a.period.localeCompare(b.period));
  const stocks = tickers.data.filter((t) => t.asset_type === "stock");
  const current = (sig: "bullish" | "bearish") =>
    stocks.filter((t) => t.signal === sig).sort((a, b) => (b.momentum_percentile ?? 0) - (a.momentum_percentile ?? 0));
  const scored = board.data.calls.filter((c) => c.is_hit != null).slice(0, 40);
  const bearHasEdge = bear ? bear.hit_rate_edge > 0.01 : false;

  return (
    <div className="stack">
      <section className="hero">
        <h1>The signal, and its scoreboard</h1>
        <p>
          A deliberately simple, published rule, scored on every call it would have made. The point isn't to beat the
          market; it's to make a prediction that can be checked, and show the record honestly.
        </p>
      </section>

      <section className="card prose">
        <h2>The rule</h2>
        <p style={{ marginTop: 8 }}>
          Every trading day, rank the watchlist's stocks by <b>12-month momentum</b>: total return from 12 months ago to
          1 month ago. (The latest month is skipped because over a few weeks stocks tend to partly reverse.)
        </p>
        <ul>
          <li><SignalBadge signal="bullish" /> top third <b>and</b> price above its 200-day average: expected to beat the S&P 500 over the next {H} trading days.</li>
          <li><SignalBadge signal="bearish" /> bottom third <b>and</b> price below its 200-day average: expected to trail it.</li>
          <li><SignalBadge signal="neutral" /> everything else.</li>
        </ul>
        <p>
          A call <b>hits</b> if the stock's total return over the next {H} trading days beats SPY (bullish) or trails it (bearish).
          Calls are scored weekly (one per stock per week), because daily calls {H} days long overlap so much that counting
          them all would overstate the evidence. Each hit rate is compared with <b>chance</b>: the share of all stock-weeks
          that beat (or trailed) SPY in the same period.
        </p>
      </section>

      <section>
        <div className="section-head"><h2>Backtest, {bull?.first_signal_date.slice(0, 4)}–{bull?.last_signal_date.slice(0, 4)}</h2></div>
        <div className="grid tiles">
          <StatTile label="Bullish calls that beat SPY" value={pct(bull?.hit_rate, 1, false)}
                    delta={`vs ${pct(bull?.base_rate, 1, false)} by chance · ${bull?.calls.toLocaleString()} calls`} />
          <StatTile label="Average bullish call vs SPY" value={pct(bull?.avg_excess_return, 2)} delta={`over ${H} trading days`} />
          <StatTile label="Bearish calls that trailed SPY" value={pct(bear?.hit_rate, 1, false)}
                    delta={`vs ${pct(bear?.base_rate, 1, false)} by chance · ${bear?.calls.toLocaleString()} calls`} />
          <StatTile label="Live record" value={liveCalls ? `${liveHits} / ${liveCalls} hits` : "Started"}
                    delta={liveCalls ? `since ${date(meta.data.signal_live_since)}` : `${date(meta.data.signal_live_since)}; first results ~${date(firstScore)}`} />
        </div>
        <p className="notice" style={{ marginTop: 14 }}>
          Reading it: bullish calls have beaten chance by {pts(bull?.hit_rate_edge)} on average.
          {bearHasEdge
            ? ` Bearish calls have too, by ${pts(bear?.hit_rate_edge)}.`
            : ` Bearish calls have not (${pts(bear?.hit_rate_edge)}): large caps in a downtrend have bounced about as often as they kept falling. It's shown as is, not tuned away.`}
          {" "}The backtest was run on history the rule's author could see, so treat it as an upper bound; the live record
          (calls made after {date(meta.data.signal_live_since)}, when the rule was frozen) is the real test.
        </p>
      </section>

      <section className="grid two">
        {(["bullish", "bearish"] as const).map((sig) => {
          const ys = years(sig);
          return (
            <div className="card chart" key={sig}>
              <h3>{sig === "bullish" ? "Bullish" : "Bearish"} edge over chance, by year</h3>
              <p className="muted small">Hit rate minus the chance rate, in percentage points. Above zero = better than chance.</p>
              <ColumnChart
                label={`${sig} hit rate edge by year`}
                data={ys.map((r) => ({
                  key: r.period, label: `'${r.period.slice(2)}`, value: r.hit_rate_edge * 100,
                  color: sig === "bullish" ? "var(--bullish)" : "var(--bearish)",
                  tip: <>
                    <div className="row"><span>Hit rate</span><b>{pct(r.hit_rate, 1, false)}</b></div>
                    <div className="row"><span>Chance</span><b>{pct(r.base_rate, 1, false)}</b></div>
                    <div className="row"><span>Calls</span><b>{r.calls}</b></div>
                  </>,
                }))}
                format={(v) => `${v > 0 ? "+" : ""}${v.toFixed(1)} pts`} tickFormat={(v) => `${v > 0 ? "+" : ""}${v}`}
              />
              <TableView head={["Year", "Calls", "Hit rate", "Chance", "Edge", "Avg vs SPY"]}
                         rows={[...ys].reverse().map((r) => [r.period, r.calls, pct(r.hit_rate, 1, false), pct(r.base_rate, 1, false), pts(r.hit_rate_edge), pct(r.avg_excess_return, 2)])} />
            </div>
          );
        })}
      </section>

      <section className="grid two">
        {(["bullish", "bearish"] as const).map((sig) => (
          <div className="card" key={sig}>
            <h3>Current {sig} calls</h3>
            <p className="muted small" style={{ marginBottom: 8 }}>As of {date(asOf)}, strongest momentum first.</p>
            {current(sig).length === 0 ? <p className="muted">None today.</p> : (
              <table>
                <thead><tr><th>Ticker</th><th>Name</th><th className="num">Momentum rank</th><th className="num">12-1m return</th></tr></thead>
                <tbody>
                  {current(sig).map((t) => (
                    <tr key={t.ticker}>
                      <td><Link to={`/ticker/${t.ticker}`}><b>{t.ticker}</b></Link></td>
                      <td>{t.name}</td>
                      <td className="num">{t.momentum_percentile == null ? "–" : `${Math.round(t.momentum_percentile * 100)}th`}</td>
                      <td className="num">{pct(t.momentum_12_1)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        ))}
      </section>

      <section className="card">
        <h3>Most recent scored calls</h3>
        <p className="muted small" style={{ marginBottom: 8 }}>Weekly calls whose {H}-day outcome is now known.</p>
        <div className="table-wrap">
          <table>
            <thead><tr><th>Called</th><th>Ticker</th><th>Call</th><th className="num">Stock</th><th className="num">SPY</th><th className="num">Difference</th><th>Result</th></tr></thead>
            <tbody>
              {scored.map((c) => (
                <tr key={c.ticker + c.signal_date}>
                  <td>{date(c.signal_date)}</td>
                  <td><Link to={`/ticker/${c.ticker}`}><b>{c.ticker}</b></Link></td>
                  <td><SignalBadge signal={c.signal} /></td>
                  <td className="num">{pct(c.forward_return)}</td>
                  <td className="num">{pct(c.spy_forward_return)}</td>
                  <td className="num">{pts(c.forward_excess_return)}</td>
                  <td>{c.is_hit ? "✓ Hit" : "✗ Miss"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
