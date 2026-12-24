// Number and date formatting in one place, so every page reads the same way.

const isNum = (v: number | null | undefined): v is number => typeof v === "number" && Number.isFinite(v);
const minus = (s: string) => s.replace("-", "−"); // typographic minus

/** 0.1234 -> "+12.3%" (signed) or "12.3%". */
export function pct(v: number | null | undefined, digits = 1, signed = true): string {
  if (!isNum(v)) return "–";
  const s = (v * 100).toFixed(digits);
  if (Number(s) === 0) return `${(0).toFixed(digits)}%`; // no "−0.0%"
  return `${signed && v > 0 ? "+" : ""}${minus(s)}%`;
}

/** Difference of two rates: 0.021 -> "+2.1 pts". */
export function pts(v: number | null | undefined, digits = 1): string {
  if (!isNum(v)) return "–";
  return `${v > 0 ? "+" : ""}${minus((v * 100).toFixed(digits))} pts`;
}

/** 67798000000 -> "$67.8B". */
export function money(v: number | null | undefined): string {
  if (!isNum(v)) return "–";
  const a = Math.abs(v);
  const sign = v < 0 ? "−" : "";
  if (a >= 1e12) return `${sign}$${(a / 1e12).toFixed(2)}T`;
  if (a >= 1e9) return `${sign}$${(a / 1e9).toFixed(1)}B`;
  if (a >= 1e6) return `${sign}$${(a / 1e6).toFixed(0)}M`;
  return `${sign}$${a.toLocaleString("en-US")}`;
}

export function price(v: number | null | undefined): string {
  if (!isNum(v)) return "–";
  return `$${v.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

export function num(v: number | null | undefined, digits = 0): string {
  if (!isNum(v)) return "–";
  return minus(v.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits }));
}

const asDate = (s: string) => new Date(s.length === 10 ? s + "T00:00:00Z" : s);
const dayFmt = new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric", year: "numeric", timeZone: "UTC" });
const monthFmt = new Intl.DateTimeFormat("en-US", { month: "short", year: "numeric", timeZone: "UTC" });
const shortFmt = new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric", timeZone: "UTC" });

export const date = (s: string | null | undefined) => (s ? dayFmt.format(asDate(s)) : "–");
export const month = (s: string) => monthFmt.format(asDate(s));
export const shortDate = (s: string) => shortFmt.format(asDate(s));
