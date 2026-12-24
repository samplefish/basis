import { useState } from "react";
import { Link, useParams } from "react-router";
import { useData, type Meta, type TickerDetail } from "../lib/data";
import { date, money, month, pct, price, pts, shortDate } from "../lib/format";
import { ColumnChart, LineChart, TableView } from "../components/charts";
import { Change, Loading, Seg, SignalBadge, StatTile } from "../components/ui";

type Range = "3m" | "6m" | "1y" | "3y";
const DAYS: Record<Range, number> = { "3m": 63, "6m": 126, "1y": 252, "3y": 100000 };
const quarterLabel = (q: string) => `Q${q.slice(-1)} '${q.slice(2, 4)}`; // 2026-Q3 -> Q3 '26

export default function Ticker() {
  const { symbol = "" } = useParams();
  const { data, error } = useData<TickerDetail>(`ticker/${encodeURIComponent(symbol.toUpperCase())}.json`);
  const meta = useData<Meta>("meta.json");
  const [range, setRange] = useState<Range>("1y");

  if (!data || data.summary.ticker !== symbol.toUpperCase()) return <Loading error={error} />;
  const s = data.summary;
  // +1 row: a 252-day return compares today with the close 252 trading days earlier.
  const rows = data.prices.rows.slice(-(DAYS[range] + 1));
  const x = rows.map((r) => r[0]);
  const tr0 = rows[0]?.[1], spy0 = rows.find((r) => r[4] != null)?.[4];
  const isSpy = s.ticker === "SPY";

  // Total return since the start of the range, for the ticker and SPY.
  const ret = rows.map((r) => r[1] / tr0 - 1);
  const spyRet = rows.map((r) => (r[4] != null && spy0 ? r[4] / spy0 - 1 : null));
  // Price index -> today's share price (the index is split-adjusted, so scaling by today's close
  // gives the split-adjusted price history).
  const last = data.prices.rows[data.prices.rows.length - 1];
  const k = s.close != null && last ? s.close / last[2] : 1;
  const px = rows.map((r) => r[2] * k);
  const ma = rows.map((r) => (r[3] != null ? r[3] * k : null));
  const firstDate = x[0];
  const signals = data.signals.filter((p) => p.d >= firstDate);
  // SPY's 1-year return, from the same index 252 trading days back.
  const all = data.prices.rows, n = all.length;
  const spy1y = n > 252 && all[n - 1][4] && all[n - 253][4] ? all[n - 1][4]! / all[n - 253][4]! - 1 : null;
  const excess = !isSpy && s.return_252d != null && spy1y != null ? s.return_252d - spy1y : null;

  return (
    <div className="stack">
      <p className="small"><Link to="/tickers" className="muted">← Explorer</Link></p>
      <section className="ticker-head">
        <h1>{s.ticker}</h1>
        <span className="muted" style={{ fontSize: 18 }}>{s.name} · {s.sector}</span>
        <span className="price">{price(s.close)}</span>
        <Change value={s.return_1d} text={`${pct(s.return_1d)} on ${date(s.price_date)}`} />
      </section>

      <section className="grid tiles">
        <StatTile label="Past year, with dividends" value={pct(s.return_252d)}
                  delta={excess != null ? `${pts(excess)} vs the S&P 500` : undefined} />
        <StatTile label="From 52-week high" value={pct(s.pct_from_high_252d)}
                  delta={s.above_ma_200d == null ? undefined : s.above_ma_200d ? "Above its 200-day average" : "Below its 200-day average"} />
        <StatTile label="Volatility (21-day, annualized)" value={pct(s.volatility_21d, 0, false)} />
        {s.asset_type === "stock"
          ? <div className="card tile"><div className="label">Model call</div>
              <div className="value" style={{ fontSize: 20, marginTop: 8 }}><SignalBadge signal={s.signal} /></div>
              <div className="delta">12-month momentum rank: {s.momentum_percentile == null ? "–" : `${Math.round(s.momentum_percentile * 100)}th percentile`}</div></div>
          : <StatTile label="News, last 7 days" value={String(s.articles_7d ?? 0)} delta="articles" />}
      </section>

      <section>
        <div className="filters">
          <Seg label="Date range" value={range} onChange={setRange}
               options={[{ value: "3m", label: "3M" }, { value: "6m", label: "6M" }, { value: "1y", label: "1Y" }, { value: "3y", label: "3Y" }]} />
          <span className="muted small">{date(firstDate)} – {date(x[x.length - 1])}</span>
        </div>
        <div className="grid two">
          <div className="card chart">
            <h3>Total return{isSpy ? "" : " vs the S&P 500"}</h3>
            <p className="muted small">Since {date(firstDate)}, dividends reinvested.</p>
            <LineChart
              x={x} label={`${s.ticker} total return${isSpy ? "" : " versus SPY"}`}
              series={[
                { name: s.ticker, color: "var(--series-1)", values: ret },
                ...(isSpy ? [] : [{ name: "S&P 500 (SPY)", color: "var(--reference)", values: spyRet, width: 1.5 }]),
              ]}
              format={(v) => pct(v)} tickFormat={(v) => pct(v, 0)} zeroLine
              dateFormat={date} axisDateFormat={range === "3m" ? shortDate : month}
            />
            <TableView head={["Date", s.ticker, ...(isSpy ? [] : ["SPY"])]}
                       rows={x.map((d, i) => [d, pct(ret[i]), ...(isSpy ? [] : [pct(spyRet[i])])]).reverse()} />
          </div>
          <div className="card chart">
            <h3>Share price and 200-day average</h3>
            <p className="muted small">Split-adjusted closing price.</p>
            <LineChart
              x={x} label={`${s.ticker} price and 200-day moving average`}
              series={[
                { name: "Price", color: "var(--series-1)", values: px },
                { name: "200-day average", color: "var(--series-2)", values: ma },
              ]}
              format={price} tickFormat={(v) => `$${v.toLocaleString("en-US")}`}
              dateFormat={date} axisDateFormat={range === "3m" ? shortDate : month}
            />
            <TableView head={["Date", "Price", "200-day avg"]}
                       rows={x.map((d, i) => [d, price(px[i]), price(ma[i])]).reverse()} />
          </div>
        </div>
      </section>

      {s.asset_type === "stock" && signals.length > 0 && (
        <section className="card">
          <h3>Model calls, week by week</h3>
          <p className="muted small" style={{ marginBottom: 10 }}>
            Each block is one week's call: <span className="badge bullish"><span className="dot" />bullish</span>{" "}
            <span className="badge bearish"><span className="dot" />bearish</span>{" "}
            <span className="badge"><span className="dot" />no call</span>. Hover a block for the outcome.
          </p>
          <div className="strip" role="img" aria-label="Weekly model calls">
            {signals.map((p) => (
              <div key={p.d} className={p.signal}
                   title={`${date(p.d)}: ${p.signal}${p.excess != null ? `, next ${meta.data?.signal_horizon_days ?? 20} days ${pct(p.excess)} vs SPY${p.hit != null ? (p.hit ? " (hit)" : " (miss)") : ""}` : ", outcome pending"}`} />
            ))}
          </div>
          <TableView head={["Week of", "Call", "Momentum rank", "Next 20d vs SPY", "Result"]}
                     rows={[...signals].reverse().map((p) => [p.d, p.signal, p.pct == null ? "–" : `${Math.round(p.pct * 100)}th`,
                       pct(p.excess), p.signal === "neutral" ? "–" : p.hit == null ? "open" : p.hit ? "hit" : "miss"])} />
        </section>
      )}

      <div className="grid two">
        {data.fundamentals.length > 0 && (
          <section className="card chart">
            <h3>Quarterly revenue</h3>
            <p className="muted small">From SEC 10-Q and 10-K filings, by calendar quarter. Hover for growth and profit.</p>
            <ColumnChart
              label={`${s.ticker} quarterly revenue`}
              data={data.fundamentals.map((q) => ({
                key: q.q, label: quarterLabel(q.q), value: q.revenue,
                tip: <>
                  <div className="row"><span>YoY</span><b>{pct(q.revenue_yoy)}</b></div>
                  <div className="row"><span>Net income</span><b>{money(q.net_income)}</b></div>
                  {q.has_derived_q4 && <div className="row"><span>Q4 = full year − Q1–Q3</span></div>}
                </>,
              }))}
              format={money} tickFormat={(v) => money(v).replace(".0", "")}
            />
            <TableView head={["Quarter", "Revenue", "YoY", "Net income", "Margin", "Filed"]}
                       rows={[...data.fundamentals].reverse().map((q) => [q.q, money(q.revenue), pct(q.revenue_yoy), money(q.net_income), pct(q.net_margin, 1, false), q.filed_date])} />
          </section>
        )}

        <section className="card chart">
          <h3>News coverage</h3>
          <p className="muted small">Articles per day (UTC) mentioning {s.ticker}, from Finnhub.</p>
          {data.news_daily.length > 1
            ? <ColumnChart label={`${s.ticker} articles per day`}
                           data={data.news_daily.map((n) => ({ key: n.d, label: shortDate(n.d), value: n.articles }))}
                           format={(v) => `${Math.round(v)}`} />
            : <p className="muted small" style={{ padding: "24px 0" }}>Not enough history yet.</p>}
          <TableView head={["Date", "Articles"]} rows={[...data.news_daily].reverse().map((n) => [n.d, n.articles])} />
        </section>
      </div>

      {data.headlines.length > 0 && (
        <section className="card">
          <h3>Latest headlines</h3>
          <ul className="headlines">
            {data.headlines.map((h) => (
              <li key={h.url + h.published_at}>
                <a href={h.url} target="_blank" rel="noopener noreferrer">{h.headline}</a>
                <div className="muted small">{h.source} · {date(h.published_at)}</div>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
