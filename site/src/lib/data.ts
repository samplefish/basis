// Types for the JSON files the publish_site DAG writes to /data, and a tiny cached loader.
import { useEffect, useState } from "react";

export type Direction = "up" | "down" | "neutral";
export type Signal = "bullish" | "bearish" | "neutral";

export interface Meta {
  as_of: string;
  generated_at: string;
  signal_horizon_days: number;
  signal_live_since: string;
  chart_years: number;
}

export interface Finding {
  finding_id: string;
  as_of_date: string;
  ticker: string | null;
  kind: string;
  direction: Direction;
  score: number;
  headline: string;
  detail: string;
}

export interface TickerSummary {
  ticker: string;
  name: string;
  sector: string;
  asset_type: "stock" | "etf";
  price_date: string | null;
  close: number | null;
  return_1d: number | null;
  return_5d: number | null;
  return_21d: number | null;
  return_252d: number | null;
  pct_from_high_252d: number | null;
  above_ma_200d: boolean | null;
  volatility_21d: number | null;
  signal: Signal | null;
  momentum_percentile: number | null;
  momentum_12_1: number | null;
  articles_7d: number | null;
  latest_quarter: string | null;
  latest_revenue_yoy: number | null;
}

export interface SignalPoint {
  d: string;
  signal: Signal;
  pct: number | null;
  excess: number | null;
  hit: boolean | null;
  outcome_date: string | null;
}

export interface Quarter {
  q: string;
  period_end: string;
  revenue: number | null;
  net_income: number | null;
  net_margin: number | null;
  revenue_yoy: number | null;
  net_income_yoy: number | null;
  filed_date: string;
  has_derived_q4: boolean;
}

export interface Headline {
  published_at: string;
  headline: string;
  source: string;
  url: string;
}

/** prices.rows: [date, total-return index, price index, 200-day avg of price index, SPY total-return index] */
export type PriceRow = [string, number, number, number | null, number | null];

export interface TickerDetail {
  summary: TickerSummary;
  prices: { columns: string[]; rows: PriceRow[] };
  signals: SignalPoint[];
  fundamentals: Quarter[];
  news_daily: { d: string; articles: number }[];
  headlines: Headline[];
}

export interface ScoreRow {
  sample: "backtest" | "live";
  period: string;
  signal: "bullish" | "bearish";
  calls: number;
  hits: number;
  hit_rate: number;
  base_rate: number;
  hit_rate_edge: number;
  avg_excess_return: number;
  first_signal_date: string;
  last_signal_date: string;
}

export interface Call {
  ticker: string;
  signal_date: string;
  signal: "bullish" | "bearish";
  momentum_percentile: number;
  outcome_date: string | null;
  forward_return: number | null;
  spy_forward_return: number | null;
  forward_excess_return: number | null;
  is_hit: boolean | null;
  sample: "backtest" | "live";
}

export interface Scoreboard {
  rows: ScoreRow[];
  calls: Call[];
}

export interface MacroSeries {
  series_id: string;
  title: string;
  units: string;
  frequency: string;
  points: { d: string; value: number; change_yoy: number | null }[];
}

const cache = new Map<string, Promise<unknown>>();

export function load<T>(path: string): Promise<T> {
  if (!cache.has(path)) {
    cache.set(
      path,
      fetch(`/data/${path}`).then((r) => {
        if (!r.ok) throw new Error(`${path}: HTTP ${r.status}`);
        return r.json();
      }),
    );
  }
  return cache.get(path) as Promise<T>;
}

/** Fetch one data file. While a new path loads, the previous data stays (no flash). */
export function useData<T>(path: string): { data?: T; error?: Error } {
  const [state, setState] = useState<{ data?: T; error?: Error }>({});
  useEffect(() => {
    let live = true;
    load<T>(path).then(
      (data) => live && setState({ data }),
      (error: Error) => live && setState({ error }),
    );
    return () => {
      live = false;
    };
  }, [path]);
  return state;
}

export const toDate = (s: string) => new Date(s.length === 10 ? s + "T00:00:00Z" : s);
