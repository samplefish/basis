"""Marts -> the JSON files the static site reads (site/public/data/*.json).

The site has no backend: every page fetches a few small JSON files written here. One query per
file (or one for all tickers, split up in Python) keeps the Databricks side to ~8 statements.

Sizes stay small on purpose (the whole data folder is ~1-2 MB): price series are the last
3 years, and numbers are rounded to what a chart can show.
"""

from __future__ import annotations

import json
import math
import os
from collections import defaultdict
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path

MARTS = "workspace.marts"
STAGING = "workspace.staging"
CHART_YEARS = 3

QUERIES: dict[str, str] = {
    "findings": f"""
        select finding_id, as_of_date, ticker, kind, direction, score, headline, detail
        from {MARTS}.fct_findings
        order by score desc, finding_id
    """,
    # Latest row per ticker, plus its current signal, news volume and latest quarter.
    "tickers": f"""
        with latest as (
            select * from {MARTS}.fct_daily_metrics
            qualify row_number() over (partition by ticker order by price_date desc) = 1
        ),
        sig as (
            select * from {MARTS}.fct_signals
            qualify row_number() over (partition by ticker order by signal_date desc) = 1
        ),
        news as (
            select ticker, sum(articles) as articles_7d
            from {MARTS}.fct_news_daily
            where news_date > (select max(news_date) from {MARTS}.fct_news_daily) - interval 7 days
            group by ticker
        ),
        fund as (
            select * from {MARTS}.fct_fundamentals_quarterly
            qualify row_number() over (partition by ticker order by period_end desc) = 1
        )
        select
            t.ticker, t.name, t.sector, t.asset_type,
            l.price_date, l.close, l.return_1d, l.return_5d, l.return_21d, l.return_252d,
            l.pct_from_high_252d, l.above_ma_200d, l.volatility_21d,
            s.signal, s.momentum_percentile, s.momentum_12_1,
            n.articles_7d,
            f.calendar_quarter as latest_quarter, f.revenue_yoy as latest_revenue_yoy
        from {MARTS}.dim_ticker t
        left join latest l using (ticker)
        left join sig s using (ticker)
        left join news n using (ticker)
        left join fund f using (ticker)
        order by t.ticker
    """,
    # Each ticker's last 3 years, with SPY alongside for the "vs market" line.
    "prices": f"""
        select m.ticker, m.price_date as d, m.total_return_index as tr, m.price_index as px,
               m.ma_200d as ma, spy.total_return_index as spy
        from {MARTS}.fct_daily_metrics m
        left join {MARTS}.fct_daily_metrics spy on spy.ticker = 'SPY' and spy.price_date = m.price_date
        where m.price_date >= (select max(price_date) from {MARTS}.fct_daily_metrics) - interval {CHART_YEARS} years
        order by m.ticker, m.price_date
    """,
    "signals": f"""
        select ticker, signal_date as d, signal, momentum_percentile as pct,
               forward_excess_return as excess, is_hit as hit, outcome_date
        from {MARTS}.fct_signals
        where is_week_end
          and signal_date >= (select max(signal_date) from {MARTS}.fct_signals) - interval {CHART_YEARS} years
        order by ticker, signal_date
    """,
    "fundamentals": f"""
        select ticker, calendar_quarter as q, period_end, revenue, net_income, net_margin,
               revenue_yoy, net_income_yoy, filed_date, has_derived_q4
        from {MARTS}.fct_fundamentals_quarterly
        qualify row_number() over (partition by ticker order by period_end desc) <= 16
        order by ticker, period_end
    """,
    "news_daily": f"""
        select ticker, news_date as d, articles
        from {MARTS}.fct_news_daily
        where news_date > (select max(news_date) from {MARTS}.fct_news_daily) - interval 90 days
        order by ticker, news_date
    """,
    # Headlines link out to the publisher; the summary text is not republished.
    "headlines": f"""
        select ticker, published_at, headline, source, url
        from {STAGING}.stg_finnhub__company_news
        qualify row_number() over (partition by ticker order by published_at desc, article_id desc) <= 12
        order by ticker, published_at desc
    """,
    "scoreboard": f"""
        select sample, period, signal, calls, hits, hit_rate, base_rate, hit_rate_edge,
               avg_excess_return, first_signal_date, last_signal_date
        from {MARTS}.fct_signal_scoreboard
        order by sample, period, signal
    """,
    # The latest call per stock (open, outcome unknown yet) and the most recent scored ones.
    "calls": f"""
        select ticker, signal_date, signal, momentum_percentile, outcome_date,
               forward_return, spy_forward_return, forward_excess_return, is_hit, sample
        from {MARTS}.fct_signals
        where signal <> 'neutral' and is_week_end
        qualify row_number() over (partition by ticker order by signal_date desc) <= 8
        order by signal_date desc, ticker
    """,
    # Public series only. Daily series thinned to one point per week: 10 years of daily points
    # would be ~2,500 per series, more than a 600px chart can show.
    "macro": f"""
        select series_id, title, units, frequency_short, observation_date as d, value, change_yoy
        from {MARTS}.fct_macro_observations
        where is_public
          and observation_date >= (select max(observation_date) from {MARTS}.fct_macro_observations) - interval 10 years
        qualify frequency_short <> 'D'
             or row_number() over (partition by series_id, date_trunc('week', observation_date)
                                   order by observation_date desc) = 1
        order by series_id, observation_date
    """,
}


def _clean(v):
    """Make a database value JSON-friendly: dates as ISO strings, decimals as rounded floats."""
    if isinstance(v, datetime):
        return v.astimezone(timezone.utc).isoformat().replace("+00:00", "Z") if v.tzinfo else v.isoformat()
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, Decimal):
        v = float(v)
    if isinstance(v, float):
        if math.isnan(v) or math.isinf(v):
            return None
        return round(v, 6) if abs(v) < 1000 else round(v, 2)
    return v


def _rows(results) -> list[dict]:
    # The Airflow hook turns rows into namedtuples, hence _asdict().
    return [{k: _clean(v) for k, v in row._asdict().items()} for row in results or []]


def _by_ticker(rows: list[dict]) -> dict[str, list[dict]]:
    out = defaultdict(list)
    for r in rows:
        out[r.pop("ticker")].append(r)
    return out


def run_queries(hook) -> dict[str, list[dict]]:
    from airflow.providers.common.sql.hooks.handlers import fetch_all_handler

    names = list(QUERIES)
    results = hook.run([QUERIES[n] for n in names], handler=fetch_all_handler, return_last=False)
    return {name: _rows(res) for name, res in zip(names, results)}


def dbt_vars() -> dict:
    import yaml  # PyYAML ships with Airflow
    project = Path(os.environ.get("DBT_PROJECT_DIR", "/opt/airflow/dbt")) / "dbt_project.yml"
    return yaml.safe_load(project.read_text(encoding="utf-8"))["vars"]


def build_files(data: dict[str, list[dict]], dbt_vars: dict) -> dict[str, object]:
    """Shape query results into {relative path: JSON object}."""
    tickers = data["tickers"]
    as_of = max((t["price_date"] for t in tickers if t.get("price_date")), default=None)
    files: dict[str, object] = {
        "meta.json": {
            "as_of": as_of,
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
            # Same values the dbt models used, read from dbt_project.yml so they can't drift apart.
            "signal_horizon_days": dbt_vars["signal_horizon_days"],
            "signal_live_since": dbt_vars["signal_live_since"],
            "chart_years": CHART_YEARS,
        },
        "findings.json": data["findings"],
        "tickers.json": tickers,
        "scoreboard.json": {"rows": data["scoreboard"], "calls": data["calls"]},
    }

    macro = defaultdict(lambda: {"points": []})
    for r in data["macro"]:
        s = macro[r["series_id"]]
        s.update(series_id=r["series_id"], title=r["title"], units=r["units"], frequency=r["frequency_short"])
        s["points"].append({"d": r["d"], "value": r["value"], "change_yoy": r["change_yoy"]})
    files["macro.json"] = list(macro.values())

    per = {k: _by_ticker(data[k]) for k in ("prices", "signals", "fundamentals", "news_daily", "headlines")}
    for t in tickers:
        sym = t["ticker"]
        files[f"ticker/{sym}.json"] = {
            "summary": t,
            # Compact arrays instead of objects: ~750 rows x 5 keys would otherwise repeat the key names.
            "prices": {"columns": ["d", "tr", "px", "ma", "spy"],
                       "rows": [[p["d"], p["tr"], p["px"], p["ma"], p["spy"]] for p in per["prices"].get(sym, [])]},
            "signals": per["signals"].get(sym, []),
            "fundamentals": per["fundamentals"].get(sym, []),
            "news_daily": per["news_daily"].get(sym, []),
            "headlines": per["headlines"].get(sym, []),
        }
    return files


def write_files(files: dict[str, object], out_dir: Path) -> list[str]:
    """Write every file (compact JSON, atomic rename) and delete ticker files no longer produced."""
    out_dir.mkdir(parents=True, exist_ok=True)
    for rel, obj in files.items():
        path = out_dir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(obj, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
    stale = [p for p in (out_dir / "ticker").glob("*.json") if f"ticker/{p.name}" not in files]
    for p in stale:
        p.unlink()
    return sorted(files)
