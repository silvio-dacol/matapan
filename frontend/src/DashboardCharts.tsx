import { useEffect, useMemo, useState } from "react";
import { api, calendarDate, errorMessage, money } from "./api";
import type { Account, AccountReport, BrokerageReport, NetWorthComponent, NetWorthReport } from "./api";

type Bucket = "cash" | "investments" | "personal" | "pension";
type Totals = Record<Bucket | "liabilities", bigint>;
type ChartComponent = Pick<NetWorthComponent, "kind" | "name" | "account_id" | "item_id" | "currency_code" | "signed_converted_amount">;
type ChartReport = Pick<NetWorthReport, "as_of_date" | "status"> & {
  reporting_currency: string | null;
  components: ChartComponent[];
};

const BUCKETS: { key: Bucket; title: string; color: string }[] = [
  { key: "cash", title: "Cash", color: "#64a8bf" },
  { key: "investments", title: "Investments", color: "#187c9b" },
  { key: "personal", title: "Personal", color: "#9bbba8" },
  { key: "pension", title: "Pension", color: "#c2d2be" },
];
const LIABILITY_COLOR = "#bd765f";
const ZERO: Totals = { cash: 0n, investments: 0n, personal: 0n, pension: 0n, liabilities: 0n };

// Amount arithmetic remains decimal text/BigInt; conversion to Number is only for SVG geometry.
function cents(value: string): bigint {
  const match = /^([+-]?)(\d+)(?:\.(\d*))?$/.exec(value);
  if (!match) return 0n;
  const [, sign, whole, fraction = ""] = match;
  let result = BigInt(whole) * 100n + BigInt(fraction.slice(0, 2).padEnd(2, "0") || "0");
  if ((fraction[2] || "0") >= "5") result += 1n;
  return sign === "-" ? -result : result;
}

function percentBasisPoints(value: string): bigint {
  const [whole, fraction = ""] = value.split(".");
  return BigInt(whole || "0") * 100n + BigInt(fraction.slice(0, 2).padEnd(2, "0") || "0");
}

function textAmount(value: bigint): string {
  const absolute = value < 0n ? -value : value;
  const whole = (absolute / 100n).toString();
  const fraction = (absolute % 100n).toString().padStart(2, "0");
  return `${value < 0n ? "-" : ""}${whole}.${fraction}`;
}

function shareLabel(amount: bigint, total: bigint): string {
  if (total <= 0n || amount <= 0n) return "0.0%";
  const tenths = (amount * 1000n + total / 2n) / total;
  return `${tenths / 10n}.${tenths % 10n}%`;
}

function profileTotals(components: ChartComponent[], accounts: Account[], accountId?: string): Totals {
  const result: Totals = { ...ZERO };
  const accountById = new Map(accounts.map((account) => [account.id, account]));
  const accountAmounts = new Map<string, bigint>();
  for (const component of components) {
    const contribution = component.signed_converted_amount;
    if (contribution === null || (accountId && component.account_id !== accountId)) continue;
    const amount = cents(contribution);
    if (component.kind === "liability") {
      result.liabilities += amount;
      continue;
    }
    if (component.item_id) {
      result.personal += amount;
      continue;
    }
    if (!component.account_id) {
      result.personal += amount;
      continue;
    }
    accountAmounts.set(component.account_id, (accountAmounts.get(component.account_id) || 0n) + amount);
  }
  for (const [id, amount] of accountAmounts) {
    const account = accountById.get(id);
    if (!account) continue;
    const allocations = [
      ["cash", account.cash_allocation],
      ["investments", account.investment_allocation],
      ["personal", account.personal_allocation],
      ["pension", account.pension_allocation],
    ] as const;
    const sign = amount < 0n ? -1n : 1n;
    const absolute = amount < 0n ? -amount : amount;
    const shares = allocations.map(([key, percentage], index) => {
      const numerator = absolute * percentBasisPoints(percentage);
      return { key, index, amount: numerator / 10000n, remainder: numerator % 10000n };
    });
    let remainder = absolute - shares.reduce((sum, share) => sum + share.amount, 0n);
    const ranked = [...shares].sort((left, right) =>
      left.remainder === right.remainder
        ? left.index - right.index
        : left.remainder > right.remainder ? -1 : 1,
    );
    for (let index = 0; remainder > 0n; index += 1, remainder -= 1n) ranked[index].amount += 1n;
    for (const share of shares) result[share.key] += sign * share.amount;
  }
  return result;
}

function historyDates(asOf: string): string[] {
  const [year, month, day] = asOf.split("-").map(Number);
  const dates: string[] = [];
  for (let offset = 11; offset >= 1; offset -= 1) {
    const monthEnd = new Date(Date.UTC(year, month - offset, 0));
    dates.push(monthEnd.toISOString().slice(0, 10));
  }
  if (dates[dates.length - 1] !== asOf) dates.push(asOf);
  else dates[dates.length - 1] = `${year}-${String(month).padStart(2, "0")}-${String(day).padStart(2, "0")}`;
  return dates;
}

function chartNumber(value: bigint): number {
  return Number(value) / 100;
}

function axisValue(value: number, currency: string): string {
  const compact = new Intl.NumberFormat("en", { notation: "compact", maximumFractionDigits: 1 }).format(Math.abs(value));
  return `${value < 0 ? "−" : ""}${compact} ${currency}`;
}

function Donut({ totals, currency }: { totals: Totals; currency: string }) {
  const positiveBuckets = BUCKETS.map((bucket) => ({ ...bucket, amount: totals[bucket.key] > 0n ? totals[bucket.key] : 0n }));
  const total = positiveBuckets.reduce((sum, bucket) => sum + bucket.amount, 0n);
  const radius = 58;
  const circumference = 2 * Math.PI * radius;
  let offset = 0;
  const parts = positiveBuckets.map((bucket) => {
    const length = total > 0n ? Number(bucket.amount * 10000n / total) / 10000 * circumference : 0;
    const segment = { ...bucket, length, offset };
    offset += length;
    return segment;
  });
  return <div className="allocation-donut-wrap">
    <svg className="allocation-donut" viewBox="0 0 160 160" role="img"
      aria-label={`Asset allocation: ${BUCKETS.map((bucket) => `${bucket.title} ${money(textAmount(positiveBuckets.find((entry) => entry.key === bucket.key)!.amount), currency)}`).join(", ")}`}>
      <circle cx="80" cy="80" r={radius} fill="none" stroke="#e9ede6" strokeWidth="25" />
      {parts.map((part) => part.length > 0 && <circle key={part.key} cx="80" cy="80" r={radius} fill="none"
        stroke={part.color} strokeWidth="25" strokeDasharray={`${part.length} ${circumference - part.length}`}
        strokeDashoffset={-part.offset} transform="rotate(-90 80 80)" />)}
      <text x="80" y="76" textAnchor="middle" className="donut-center-amount">
        {total > 0n ? new Intl.NumberFormat("en", { notation: "compact", maximumFractionDigits: 1 }).format(Number(total) / 100) : "—"}
      </text>
      <text x="80" y="96" textAnchor="middle" className="donut-center-currency">{currency || "Set currency"}</text>
    </svg>
    <ul className="allocation-legend">
      {positiveBuckets.map((bucket) => <li key={bucket.key}>
        <span className="legend-swatch" style={{ backgroundColor: bucket.color }} />
        <span>{bucket.title} <small>{shareLabel(bucket.amount, total)}</small></span><strong>{money(textAmount(bucket.amount), currency)}</strong>
      </li>)}
    </ul>
  </div>;
}

function TrendChart({ reports, accounts, accountId }: {
  reports: ChartReport[]; accounts: Account[]; accountId?: string;
}) {
  const points = reports.map((report) => ({ date: report.as_of_date, totals: profileTotals(report.components, accounts, accountId) }));
  const keys: (Bucket | "liabilities")[] = [...BUCKETS.map((item) => item.key), "liabilities"];
  const series = keys.map((key) => ({ key, title: key === "liabilities" ? "Liabilities" : BUCKETS.find((item) => item.key === key)!.title,
    color: key === "liabilities" ? LIABILITY_COLOR : BUCKETS.find((item) => item.key === key)!.color,
    values: points.map((point) => chartNumber(point.totals[key])) }));
  const allValues = series.flatMap((item) => item.values).filter(Number.isFinite);
  let minimum = Math.min(0, ...allValues);
  let maximum = Math.max(0, ...allValues);
  if (minimum === maximum) { minimum -= 1; maximum += 1; }
  const pad = (maximum - minimum) * 0.08;
  minimum -= pad; maximum += pad;
  const left = 74, right = 704, top = 18, bottom = 222;
  const x = (index: number) => points.length < 2 ? (left + right) / 2 : left + index * (right - left) / (points.length - 1);
  const y = (value: number) => bottom - (value - minimum) * (bottom - top) / (maximum - minimum);
  const ticks = [0, 1, 2, 3].map((index) => maximum - index * (maximum - minimum) / 3);
  const currency = reports.at(-1)?.reporting_currency || "";
  return <div className="trend-chart-wrap">
    {points.length < 2 ? <p className="muted">Add a reporting currency and dated values to see the trend.</p> : <>
      <svg className="trend-chart" viewBox="0 0 720 270" role="img" aria-label="Monthly asset allocation and liability trend">
        <title>Known wealth by class over time</title>
        {ticks.map((tick) => <g key={tick}>
          <line x1={left} x2={right} y1={y(tick)} y2={y(tick)} className="chart-gridline" />
          <text x={left - 9} y={y(tick) + 4} textAnchor="end" className="chart-axis-label">{axisValue(tick, currency)}</text>
        </g>)}
        {series.map((item) => <polyline key={item.key} fill="none" stroke={item.color} strokeWidth="3"
          strokeLinejoin="round" strokeLinecap="round" points={item.values.map((value, index) => `${x(index)},${y(value)}`).join(" ")} />)}
        {[0, Math.floor((points.length - 1) / 2), points.length - 1].map((index) => <text key={index} x={x(index)} y="249" textAnchor="middle" className="chart-date-label">
          {calendarDate(points[index].date).replace(/ \d{4}$/, "")}
        </text>)}
      </svg>
      <ul className="trend-legend">{series.map((item) => <li key={item.key}>
        <span className="legend-swatch" style={{ backgroundColor: item.color }} />{item.title}
      </li>)}</ul>
      <p className="chart-disclaimer">Values show available dated evidence in {currency}; gaps and unknown balances are not treated as zero.</p>
    </>}
  </div>;
}

export default function DashboardCharts({ accounts, asOf, accountId, revision = 0 }: {
  accounts: Account[]; asOf: string; accountId?: string; revision?: number;
}) {
  const [reports, setReports] = useState<ChartReport[]>([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  useEffect(() => {
    let active = true;
    const dates = historyDates(asOf);
    setLoading(true); setError("");
    async function load() {
      const current = await api.netWorth(asOf);
      if (accountId && !current.reporting_currency) {
        const account = accounts.find((item) => item.id === accountId);
        if (!account) return [current];
        const isBrokerage = Boolean(account.institution && /interactive brokers|ibkr/i.test(account.institution));
        if (!isBrokerage) {
          const nativeReports = await Promise.all(dates.map((date) => api.report(accountId, date)));
          return nativeReports.map((report) => nativeReport(report, account));
        }
        const nativeReports = await Promise.all(dates.map((date) => api.brokerageReport(accountId, date)));
        return nativeReports.map((report) => nativeBrokerageReport(report, account));
      }
      if (!current.reporting_currency) return [current];
      return Promise.all(dates.map((date) => date === asOf ? Promise.resolve(current) : api.netWorth(date)));
    }
    load()
      .then((result) => { if (active) setReports(result); })
      .catch((failure) => { if (active) setError(errorMessage(failure)); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [asOf, revision, accountId]);

  const current = reports.at(-1);
  const totals = useMemo(() => profileTotals(current?.components || [], accounts, accountId), [current, accounts, accountId]);
  const related = accountId ? (current?.components || []).filter((item) => item.account_id === accountId && item.item_id) : [];
  const currency = current?.reporting_currency || "";
  const net = totals.cash + totals.investments + totals.personal + totals.pension + totals.liabilities;
  const title = accountId ? "Account allocation and trend" : "Your wealth over time";

  return <section className="panel dashboard-charts" aria-labelledby="wealth-chart-title">
    <div className="section-heading"><div><span className="eyebrow">CLASSIFICATION · {current?.as_of_date || asOf}</span>
      <h2 id="wealth-chart-title">{title}</h2></div>
      {current && <span className={`tag status-${current.status}`}>{current.status}</span>}
    </div>
    {loading ? <p role="status" className="muted">Loading dated history…</p> : error ? <p className="chart-error" role="status">{error}</p> : !currency ?
      <p className="muted">Choose a reporting currency in Net Worth to build comparable charts across currencies.</p> : <>
        <div className="chart-summary">
          <div><span>Known assets</span><strong>{money(textAmount(totals.cash + totals.investments + totals.personal + totals.pension), currency)}</strong></div>
          <div><span>Known liabilities</span><strong>{money(textAmount(-totals.liabilities), currency)}</strong></div>
          <div><span>Known net worth</span><strong>{money(textAmount(net), currency)}</strong></div>
        </div>
        <div className="chart-grid">
          <section className="chart-card" aria-labelledby="allocation-chart-title">
            <div><span className="eyebrow">ASSET SHARE</span><h3 id="allocation-chart-title">By wealth type</h3></div>
            <Donut totals={totals} currency={currency} />
            {(totals.cash < 0n || totals.investments < 0n || totals.personal < 0n || totals.pension < 0n) &&
              <p className="chart-disclaimer">Negative values are included in the trend and totals, and left out of the asset share.</p>}
          </section>
          <section className="chart-card trend-card" aria-labelledby="trend-chart-title">
            <div><span className="eyebrow">DATED OBSERVATIONS</span><h3 id="trend-chart-title">Monthly trend</h3></div>
            <TrendChart reports={reports} accounts={accounts} accountId={accountId} />
          </section>
        </div>
        {related.length > 0 && <section className="related-financial-items" aria-labelledby="related-financial-items-title">
          <h3 id="related-financial-items-title">Linked assets and liabilities</h3>
          <ul>{related.map((item) => <li key={item.item_id}>
            <span>{item.name}<small>{item.kind}</small></span>
            <strong>{money(item.signed_converted_amount, currency)}</strong>
          </li>)}</ul>
        </section>}
      </>}
  </section>;
}

function nativeReport(report: AccountReport, account: Account): ChartReport {
  return {
    as_of_date: report.as_of_date,
    reporting_currency: account.currency_code,
    status: report.status,
    components: report.amount === null ? [] : [{
      kind: "cash", name: account.name, account_id: account.id, item_id: null,
      currency_code: account.currency_code, signed_converted_amount: report.amount,
    }],
  };
}

function nativeBrokerageReport(report: BrokerageReport, account: Account): ChartReport {
  const rows = [
    ...report.positions.map((item) => ({ kind: "investment" as const, name: `${account.name}: ${item.symbol}`, currency_code: item.currency_code, amount: item.market_value, conflict: item.conflict })),
    ...report.cash_balances.map((item) => ({ kind: "cash" as const, name: `${account.name}: cash`, currency_code: item.currency_code, amount: item.amount, conflict: item.conflict })),
  ];
  const currencies = new Set(rows.filter((item) => item.amount !== null && !item.conflict).map((item) => item.currency_code));
  if (currencies.size > 1) return { as_of_date: report.as_of_date, reporting_currency: null, status: "unavailable", components: [] };
  const currency = [...currencies][0] || account.currency_code;
  return {
    as_of_date: report.as_of_date,
    reporting_currency: currency,
    status: report.status,
    components: rows.filter((item) => !item.conflict && item.amount !== null && item.currency_code === currency)
      .map((item) => ({ kind: item.kind, name: item.name, account_id: account.id, item_id: null,
        currency_code: item.currency_code, signed_converted_amount: item.amount })),
  };
}
