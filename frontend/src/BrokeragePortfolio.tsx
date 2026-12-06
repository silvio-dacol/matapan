import { useEffect, useState } from "react";
import { api, calendarDate, errorMessage, formatDecimal, money } from "./api";
import type { BrokerageReport } from "./api";
import { Notice } from "./Notice";

function quantity(value: string | null): string {
  if (value === null) return "Needs review";
  return formatDecimal(value);
}

export default function BrokeragePortfolio({
  accountId,
  asOf,
  onAsOfChange,
  revision,
}: {
  accountId: string;
  asOf: string;
  onAsOfChange: (date: string) => void;
  revision: number;
}) {
  const [report, setReport] = useState<BrokerageReport | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError("");
    api.brokerageReport(accountId, asOf)
      .then((value) => { if (active) setReport(value); })
      .catch((failure) => { if (active) { setReport(null); setError(errorMessage(failure)); } })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [accountId, asOf, revision, retry]);

  return (
    <section className="panel brokerage-portfolio" aria-labelledby="brokerage-portfolio-title">
      <div className="section-heading">
        <div><span className="eyebrow">DATED BROKERAGE EVIDENCE</span><h2 id="brokerage-portfolio-title">Holdings and cash</h2></div>
        <label className="brokerage-asof">Report as of
          <input aria-label="Brokerage report as of" type="date" value={asOf}
            onChange={(event) => { if (event.target.value) onAsOfChange(event.target.value); }} />
        </label>
      </div>
      {error && <Notice error>{error} <button onClick={() => setRetry((value) => value + 1)}>Retry portfolio</button></Notice>}
      {loading ? <p className="loading" role="status">Loading portfolio evidence…</p> : report ? <>
        {report.issues.length > 0 && <details className="warning-details" open>
          <summary>Portfolio notes ({report.issues.length})</summary><ul>{report.issues.map((issue) => <li key={issue}>{issue}</li>)}</ul>
        </details>}
        <div className="brokerage-component-grid">
          <section aria-labelledby="brokerage-cash-title">
            <h3 id="brokerage-cash-title">Cash by currency</h3>
            {report.cash_balances.length === 0 ? <p className="muted">No dated cash observations saved.</p> : <ul className="balance-list">
              {report.cash_balances.map((item) => <li key={`${item.currency_code}-${item.as_of_date}`}>
                <div><strong className="amount">{item.conflict ? "Needs review" : money(item.amount, item.currency_code)}</strong>
                  <span className="cell-subtitle">{item.currency_code} · {calendarDate(item.as_of_date)}{item.carried_forward ? " · carried forward" : ""}</span>
                  {item.reporting_amount !== null && item.reporting_currency && <span className="cell-subtitle" title={item.fx_source || ""}>{money(item.reporting_amount, item.reporting_currency)} at observation date{item.fx_rate_as_of_date && item.fx_status !== "same_currency" ? ` · rate ${calendarDate(item.fx_rate_as_of_date)}` : ""}</span>}
                  {item.conflict && <span className="cell-subtitle">Conflicting values were preserved; none was selected.</span>}
                  <details><summary>Source rows ({item.source_row_ids.length})</summary>{item.source_row_ids.map((id) => <code key={id}>{id}</code>)}</details>
                </div><span className={`evidence-dot ${item.conflict ? "" : "confirmed"}`} aria-hidden="true" />
              </li>)}
            </ul>}
          </section>
          <section aria-labelledby="brokerage-nav-title">
            <h3 id="brokerage-nav-title">Calculated equity (positions + cash)</h3>
            {!report.calculated_equity ? <p className="muted">Cannot calculate a complete total: a component is conflicted or lacks a reporting-currency conversion.</p> : <div className="brokerage-nav-reference">
              <span className="amount">{money(report.calculated_equity.amount, report.calculated_equity.currency_code)}</span>
              <p className="form-note">Calculated from the dated position and cash rows above, using the same component method as net worth.</p>
            </div>}
          </section>
        </div>
        <div className="review-toolbar"><h3>Security positions</h3><span className="tag">{report.positions.length} positions</span></div>
        {report.positions.length === 0 ? <p className="muted">No dated security positions saved.</p> : <div className="table-scroll">
          <table><caption className="sr-only">Dated Interactive Brokers holdings</caption>
            <thead><tr><th>Security</th><th>Quantity</th><th>As of</th><th className="numeric">Market value</th></tr></thead>
            <tbody>{report.positions.map((item) => <tr key={item.security_id}>
              <td><strong>{item.symbol}</strong><span className="cell-subtitle">{item.description} · {item.asset_category}</span></td>
              <td>{quantity(item.quantity)}</td><td>{calendarDate(item.as_of_date)}{item.carried_forward ? <span className="cell-subtitle">Carried forward</span> : null}</td>
              <td className="numeric amount">{item.conflict ? "Needs review" : <>{money(item.market_value, item.currency_code)}{item.reporting_amount !== null && item.reporting_currency && <span className="cell-subtitle" title={item.fx_source || ""}>{money(item.reporting_amount, item.reporting_currency)} at observation date{item.fx_rate_as_of_date && item.fx_status !== "same_currency" ? ` · rate ${calendarDate(item.fx_rate_as_of_date)}` : ""}</span>}</>}</td>
            </tr>)}</tbody>
          </table>
        </div>}
      </> : <div className="empty-state"><h3>No portfolio observations yet</h3><p>Import a detailed IBKR statement with holdings and per-currency ending cash.</p></div>}
    </section>
  );
}
