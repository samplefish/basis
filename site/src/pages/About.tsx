import { Link } from "react-router";
import { useData, type Meta } from "../lib/data";
import { date } from "../lib/format";

const REPO = "https://github.com/samplefish/basis";

const STEPS = [
  { b: "4 APIs", s: "Tiingo prices, SEC EDGAR filings, Finnhub news, FRED macro" },
  { b: "Airflow", s: "one DAG per source, rate-limited pools, retries" },
  { b: "S3", s: "raw JSON, exactly as the API returned it" },
  { b: "Databricks", s: "volume + COPY INTO raw Delta tables (VARIANT)" },
  { b: "dbt", s: "staging → marts, ~40 tests, signal + findings in SQL" },
  { b: "Firebase", s: "marts exported to JSON, static React site" },
];

export default function About() {
  const meta = useData<Meta>("meta.json");
  return (
    <div className="stack">
      <section className="hero">
        <h1>How it's built</h1>
        <p>
          An end-to-end data engineering project: everything on this site is produced by a pipeline that runs every day
          without anyone touching it. {meta.data && <>Data last refreshed {date(meta.data.generated_at)}.</>}
        </p>
      </section>

      <section className="card">
        <h2>The pipeline</h2>
        <div className="flow" style={{ marginTop: 14 }}>
          {STEPS.map((st, i) => (
            <div key={st.b} style={{ display: "contents" }}>
              {i > 0 && <span className="arrow" aria-hidden>→</span>}
              <div className="step"><b>{st.b}</b><span>{st.s}</span></div>
            </div>
          ))}
        </div>
      </section>

      <section className="grid two">
        <div className="card prose">
          <h2>Sources</h2>
          <ul>
            <li><b>Tiingo</b>: daily prices for 34 tickers back to 2000. Free tier allows 50 requests/hour, so every Tiingo
              task shares one Airflow pool slot and paces itself; each daily pull re-fetches a 7-day window so missed
              days and corrections heal themselves.</li>
            <li><b>SEC EDGAR</b>: XBRL company facts (every number in every 10-Q/10-K) for 29 companies, weekly; ~800k values.</li>
            <li><b>Finnhub</b>: company news, one request per ticker per day (the API silently caps responses at ~250
              articles, so requests are kept to a single day and near-cap responses are flagged).</li>
            <li><b>FRED</b>: Treasury yields, Fed funds, CPI, unemployment, GDP, dollar index; a 400-day window
              re-pulled daily to pick up revisions.</li>
          </ul>
        </div>
        <div className="card prose">
          <h2>Design choices</h2>
          <ul>
            <li><b>Raw first.</b> API responses land unchanged in S3, wrapped with request metadata. All reshaping happens
              in dbt, so any model can be rebuilt from history.</li>
            <li><b>Safe to re-run.</b> Deterministic file keys, mirror-then-delete-stale partitions, and
              delete-then-COPY loads: re-running any day gives the same result, never duplicates.</li>
            <li><b>Rate limits across processes.</b> Each Airflow task is its own process, so in-memory limiters don't
              work; per-source pools with one slot plus client-side pacing do.</li>
            <li><b>Returns computed, not trusted.</b> Total returns are rebuilt from raw closes, splits and dividends
              rather than the vendor's adjusted close, which shifts between extracts.</li>
            <li><b>Point-in-time fundamentals.</b> Each SEC value keeps its filing date; missing Q4s are derived as
              full year minus Q1–Q3.</li>
            <li><b>Light on compute.</b> Runs on Databricks Free Edition: the heavy JSON explode is materialized once,
              everything downstream is small.</li>
          </ul>
        </div>
      </section>

      <section className="grid two">
        <div className="card prose">
          <h2>The findings</h2>
          <p>
            The cards on the <Link to="/">front page</Link> are SQL rules in one dbt model: weekly moves scaled by each
            stock's own volatility, new 52-week highs and lows, volume and news spikes, model calls that changed, revenue
            growth turning, and macro context. Each carries a score so the most unusual sort first. Text is generated in
            SQL, so the wording is versioned and tested with the rules.
          </p>
        </div>
        <div className="card prose">
          <h2>The signal</h2>
          <p>
            A momentum + trend rule with a public scoreboard: every call is scored against the S&P 500 and compared with
            chance. Calls after the rule was frozen are tracked separately as the live record.{" "}
            <Link to="/signals">See the record →</Link>
          </p>
        </div>
      </section>

      <section className="card prose">
        <h2>Stack</h2>
        <p>
          Python, Apache Airflow 3 (Docker Compose, LocalExecutor, asset-triggered DAGs), AWS S3, Databricks (Unity
          Catalog volumes, Delta, VARIANT), dbt (dbt-databricks), React + TypeScript (Vite), hand-written SVG charts,
          Firebase Hosting deployed through its REST API from Airflow.
        </p>
        <p><a href={REPO} target="_blank" rel="noopener noreferrer">Source code on GitHub →</a></p>
      </section>

      <p className="notice">
        Data: prices from Tiingo (shown with permission), fundamentals from SEC EDGAR, news headlines from Finnhub (linked
        to their publishers), macro series from FRED, Federal Reserve Bank of St. Louis. For information only; not
        investment advice.
      </p>
    </div>
  );
}
