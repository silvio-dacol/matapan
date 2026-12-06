import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import {
  api,
  calendarDate,
  errorMessage,
  formatDecimal,
  money,
  today,
} from "./api";
import type { FxRate, NetWorthComponent, NetWorthReport, TrackedItem } from "./api";
import { Notice } from "./Notice";

export default function NetWorthDashboard() {
  const [reportingCurrency, setReportingCurrency] = useState("");
  const [cachedFxCurrency, setCachedFxCurrency] = useState<string | null>(null);
  const [reportingCurrencyDraft, setReportingCurrencyDraft] = useState("");
  const [quoteCurrency, setQuoteCurrency] = useState("");
  const [asOf, setAsOf] = useState(today);
  const [compareTo, setCompareTo] = useState("");
  const [report, setReport] = useState<NetWorthReport | null>(null);
  const [items, setItems] = useState<TrackedItem[]>([]);
  const [rates, setRates] = useState<FxRate[]>([]);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [ecbSyncing, setEcbSyncing] = useState(false);
  const backfillInFlight = useRef<{
    currency: string;
    promise: ReturnType<typeof api.backfillEcbFxRates>;
  } | null>(null);
  const [revision, setRevision] = useState(0);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError("");
    Promise.all([api.reportingCurrency(), api.trackedItems(), api.fxRates()])
      .then(([settings, savedItems, savedRates]) => {
        if (!active) return;
        const selectedCurrency = settings.reporting_currency || "";
        setReportingCurrency(selectedCurrency);
        setCachedFxCurrency(settings.fx_rates_cached_for_reporting_currency);
        setReportingCurrencyDraft(settings.reporting_currency || "");
        setQuoteCurrency(settings.reporting_currency || "");
        setItems(savedItems);
        setRates(savedRates);
        if (selectedCurrency && settings.fx_rates_cached_for_reporting_currency !== selectedCurrency) {
          let task = backfillInFlight.current;
          if (!task || task.currency !== selectedCurrency) {
            task = { currency: selectedCurrency, promise: api.backfillEcbFxRates() };
            backfillInFlight.current = task;
          }
          setMessage(`Downloading historical ECB rates for ${selectedCurrency}. This first sync can take a while.`);
          setEcbSyncing(true);
          task.promise
            .then((result) => {
              if (!active) return;
              setCachedFxCurrency(result.reporting_currency);
              setMessage(
                result.already_cached
                  ? `Historical ECB rates for ${result.reporting_currency} are already cached.`
                  : `Historical ECB rates are ready for ${result.reporting_currency}. ${result.observations_added} observations added; ${result.observations_unchanged} reused from the database.`,
              );
              setRevision((value) => value + 1);
            })
            .catch((failure) => {
              if (active) setError("Historical ECB rate download failed: " + errorMessage(failure));
            })
            .finally(() => {
              if (backfillInFlight.current === task) backfillInFlight.current = null;
              if (active) setEcbSyncing(false);
            });
        }
      })
      .catch((failure) => {
        if (active) setError(errorMessage(failure));
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => { active = false; };
  }, [revision]);

  useEffect(() => {
    let active = true;
    api.netWorth(asOf, compareTo || undefined)
      .then((result) => { if (active) setReport(result); })
      .catch((failure) => { if (active) setError(errorMessage(failure)); });
    return () => { active = false; };
  }, [asOf, compareTo, revision]);

  useEffect(() => {
    if (!reportingCurrency || cachedFxCurrency !== reportingCurrency) return;
    let active = true;
    setEcbSyncing(true);
    api.syncEcbFxRates(asOf)
      .then((result) => {
        if (!active) return;
        setMessage(
          result.observations_added
            ? `Imported ${result.observations_added} ECB rates for ${result.currencies.length} currencies; refreshing the report.`
            : result.currencies.length
              ? "ECB reference rates are current for this report date; refreshing the report."
              : "The ECB published no rates in this report window; available saved rates will be used.",
        );
        setRevision((value) => value + 1);
      })
      .catch((failure) => {
        if (active) setError("Automatic ECB rate fetch failed: " + errorMessage(failure));
      })
      .finally(() => { if (active) setEcbSyncing(false); });
    return () => { active = false; };
  }, [asOf, reportingCurrency, cachedFxCurrency]);

  function changed() {
    setError("");
    setRevision((value) => value + 1);
  }

  async function saveReportingCurrency(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true); setError(""); setMessage("");
    try {
      const data = new FormData(event.currentTarget);
      const value = String(data.get("reporting-currency")).trim().toUpperCase();
      await api.setReportingCurrency(value);
      setReportingCurrency(value);
      setReportingCurrencyDraft(value);
      setQuoteCurrency(value);
      setMessage(value !== reportingCurrency
        ? `Reporting currency set to ${value}. Historical ECB rates will now download and may take a while.`
        : "Reporting currency saved.");
      changed();
    } catch (failure) { setError(errorMessage(failure)); }
    finally { setBusy(false); }
  }

  async function createItem(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    setBusy(true); setError(""); setMessage("");
    try {
      const data = new FormData(event.currentTarget);
      const kind = String(data.get("kind")) as "asset" | "liability";
      await api.createTrackedItem({
        kind,
        name: String(data.get("name")).trim(),
        currency_code: String(data.get("currency-code")).trim().toUpperCase(),
        as_of_date: String(data.get("as-of-date")),
        amount: String(data.get("amount")).trim(),
        note: String(data.get("note")).trim() || null,
      });
      form.reset();
      setMessage((kind === "asset" ? "Asset" : "Liability") + " saved with a dated value.");
      changed();
    } catch (failure) { setError(errorMessage(failure)); }
    finally { setBusy(false); }
  }

  async function addValue(event: FormEvent<HTMLFormElement>, item: TrackedItem) {
    event.preventDefault();
    const form = event.currentTarget;
    setBusy(true); setError(""); setMessage("");
    try {
      const data = new FormData(event.currentTarget);
      await api.addTrackedValue(item.id, {
        as_of_date: String(data.get("as-of-date")),
        amount: String(data.get("amount")).trim(),
        note: String(data.get("note")).trim() || null,
      });
      form.reset();
      setMessage("A new dated value was saved for " + item.name + ".");
      changed();
    } catch (failure) { setError(errorMessage(failure)); }
    finally { setBusy(false); }
  }

  async function saveFxRate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    setBusy(true); setError(""); setMessage("");
    try {
      const data = new FormData(event.currentTarget);
      const base = String(data.get("base-currency")).trim().toUpperCase();
      const quote = String(data.get("quote-currency")).trim().toUpperCase();
      await api.createFxRate({
        base_currency: base,
        quote_currency: quote,
        as_of_date: String(data.get("as-of-date")),
        rate: String(data.get("rate")).trim(),
        source: String(data.get("source")).trim(),
      });
      form.reset();
      setMessage("Saved the dated " + base + "/" + quote + " rate.");
      changed();
    } catch (failure) { setError(errorMessage(failure)); }
    finally { setBusy(false); }
  }

  async function syncEcbRates() {
    setBusy(true); setError(""); setMessage("");
    try {
      const result = await api.syncEcbFxRates(asOf);
      const count = result.observations_added;
      setMessage(
        count
          ? `Imported ${count} ECB rates for ${result.currencies.length} currencies. Cross-rates are now available through EUR.`
          : result.currencies.length
            ? `ECB rates for ${calendarDate(result.start_date)} through ${calendarDate(result.end_date)} were already up to date.`
            : `The ECB published no observations from ${calendarDate(result.start_date)} through ${calendarDate(result.end_date)}. Existing saved rates remain available.`,
      );
      changed();
    } catch (failure) { setError(errorMessage(failure)); }
    finally { setBusy(false); }
  }

  async function resolveValue(event: FormEvent<HTMLFormElement>, item: TrackedItem) {
    event.preventDefault();
    setBusy(true); setError(""); setMessage("");
    try {
      const data = new FormData(event.currentTarget);
      await api.resolveTrackedValue(
        item.id,
        String(data.get("selected-value")),
        String(data.get("reason")).trim(),
      );
      setMessage("Selected the value for " + item.name + "; the other observation remains in history.");
      changed();
    } catch (failure) { setError(errorMessage(failure)); }
    finally { setBusy(false); }
  }

  async function resolveRate(event: FormEvent<HTMLFormElement>, component: NetWorthComponent) {
    event.preventDefault();
    setBusy(true); setError(""); setMessage("");
    try {
      const data = new FormData(event.currentTarget);
      const candidate = component.fx_candidates[0];
      await api.resolveFxRate({
        base_currency: component.fx_resolution_base_currency || component.currency_code,
        quote_currency: component.fx_resolution_quote_currency || component.reporting_currency,
        as_of_date: candidate.as_of_date,
        selected_rate_id: String(data.get("selected-rate")),
        reason: String(data.get("reason")).trim(),
      });
      setMessage("Selected the " + candidate.base_currency + "/" + candidate.quote_currency + " source rate.");
      changed();
    } catch (failure) { setError(errorMessage(failure)); }
    finally { setBusy(false); }
  }

  const fxConflicts = new Map<string, NetWorthComponent>();
  for (const component of report?.components || []) {
    if (component.fx_candidates.length > 0) {
      const candidate = component.fx_candidates[0];
      fxConflicts.set(
        component.currency_code + "/" + component.reporting_currency + "/" + candidate.as_of_date,
        component,
      );
    }
  }
  const neededCurrencies = [...new Set(
    (report?.components || [])
      .filter((component) => component.status === "missing_fx")
      .map((component) => component.currency_code),
  )];

  return (
    <section className="net-worth-page" aria-labelledby="net-worth-title">
      <header className="workspace-header">
        <div>
          <span className="eyebrow">CONSOLIDATED VIEW</span>
          <h1 id="net-worth-title">Net worth</h1>
          <p>Tracked cash, investments, assets, and liabilities with dated evidence.</p>
        </div>
        <label>Report as of
          <input aria-label="Net worth report as of" type="date" value={asOf}
            onChange={(event) => { if (event.target.value) setAsOf(event.target.value); }} />
        </label>
      </header>

      {error && <Notice error>{error} <button onClick={changed}>Retry</button></Notice>}
      {message && <Notice>{message}</Notice>}

      <section className="panel" aria-labelledby="reporting-currency-title">
        <div className="section-heading">
          <div><span className="eyebrow">REPORT SETTINGS</span><h2 id="reporting-currency-title">Reporting currency</h2></div>
          {reportingCurrency && <span className="tag">Current: {reportingCurrency}</span>}
        </div>
        <p className="muted compact">This basic currency is saved in settings. Transactions use the rate on their posting date; balances and holdings use the rate on their observation date. The first time you select a currency, Matapan downloads the ECB daily history and caches it locally. Same-currency amounts use an exact rate of 1.</p>
        <form onSubmit={saveReportingCurrency} className="form-grid">
          <label>Currency code
            <input name="reporting-currency" required minLength={3} maxLength={3} pattern="[A-Za-z]{3}"
              value={reportingCurrencyDraft} onChange={(event) => setReportingCurrencyDraft(event.target.value.toUpperCase())}
              placeholder="CHF" />
          </label>
          <div className="button-row"><button className="primary" disabled={busy}>Save reporting currency</button></div>
        </form>
      </section>

      <section className="panel" aria-labelledby="net-worth-summary-title">
        <div className="section-heading">
          <div><span className="eyebrow">AS-OF REPORT</span><h2 id="net-worth-summary-title">Tracked position</h2></div>
          {report && <span className={"tag status-" + report.status}>{report.status}</span>}
        </div>
        {loading || !report ? <p role="status">Loading net-worth evidence…</p> : <>
          <div className="net-worth-totals">
            <div><span>Known assets</span><strong>{money(report.known_assets_total, report.reporting_currency || "")}</strong></div>
            <div><span>Known liabilities</span><strong>{money(report.known_liabilities_total, report.reporting_currency || "")}</strong></div>
            <div className="net-worth-primary"><span>{report.status === "complete" ? "Tracked net worth" : "Known net-worth subtotal"}</span>
              <strong>{money(report.net_worth, report.reporting_currency || "")}</strong></div>
          </div>
          {report.status !== "complete" && <p className="form-note">
            This subtotal includes only values that could be converted. Missing, conflicted, or stale evidence is listed below.
          </p>}
          <div className="comparison-form">
            <label>Compare with
              <input type="date" value={compareTo} max={asOf} onChange={(event) => setCompareTo(event.target.value)} />
            </label>
            {report.comparison && <p>
              {report.comparison.change !== null
                ? "Change since " + calendarDate(report.comparison.as_of_date) + ": " + money(report.comparison.change, report.reporting_currency || "")
                : report.comparison.message || "Comparison needs complete evidence on both dates."}
            </p>}
          </div>
        </>}
      </section>

      {report && report.issues.length > 0 && <section className="panel" aria-labelledby="net-worth-issues-title">
        <div className="section-heading"><div><span className="eyebrow">DATA QUALITY</span><h2 id="net-worth-issues-title">Items to review</h2></div>
          <span className="tag">{report.issues.length} issues</span></div>
        <ul className="net-worth-issues">{report.issues.map((issue, index) =>
          <li key={issue.code + "-" + issue.target + "-" + index} className={"issue-" + issue.severity}>
            <strong>{issue.target}: {issue.message}</strong><span>{issue.action}</span>
          </li>)}</ul>
      </section>}

      <section className="panel" aria-labelledby="net-worth-components-title">
        <div className="section-heading"><div><span className="eyebrow">PROVENANCE</span><h2 id="net-worth-components-title">Components</h2></div></div>
        {!report || report.components.length === 0 ? <p className="muted">No dated financial components are available for this report date.</p> : (
          <div className="table-scroll">
            <table><caption className="sr-only">Net-worth components and conversion evidence</caption>
              <thead><tr><th>Component</th><th>Native value</th><th>Observation</th><th>Converted contribution</th><th>Source</th></tr></thead>
              <tbody>{report.components.map((component, index) => <tr key={component.kind + "-" + component.name + "-" + index}>
                <td><strong>{component.name}</strong><span className="cell-subtitle">{component.kind} · {component.status}</span></td>
                <td>{component.amount === null ? "Needs review" : money(component.amount, component.currency_code)}</td>
                <td>{component.as_of_date ? calendarDate(component.as_of_date) : "Unavailable"}
                  {component.age_days !== null ? <span className="cell-subtitle">{component.age_days} days old</span> : null}</td>
                <td>{component.signed_converted_amount === null
                  ? "Unavailable"
                  : money(component.signed_converted_amount, report.reporting_currency || "")}
                  {component.rate && component.currency_code !== component.reporting_currency &&
                    <span className="cell-subtitle">Rate {formatDecimal(component.rate)} from {calendarDate(component.rate_as_of_date)} · {component.rate_source}</span>}</td>
                <td>{component.source || "Unknown"}
                  {component.source_ids.length > 0 && <details><summary>Source records ({component.source_ids.length})</summary>
                    {component.source_ids.map((id) => <code key={id}>{id}</code>)}</details>}
                  {component.note && <span className="cell-subtitle">{component.note}</span>}</td>
              </tr>)}</tbody>
            </table>
          </div>
        )}
        <p className="form-note">{report?.rounding_rule} Rates older than {report?.fx_max_age_days ?? 7} days are flagged as stale. Brokerage NAV is used only as reconciliation evidence.</p>
      </section>

      {fxConflicts.size > 0 && <section className="panel" aria-labelledby="fx-conflicts-title">
        <h2 id="fx-conflicts-title">Resolve FX source conflicts</h2>
        {[...fxConflicts.entries()].map(([key, component]) => <form key={key} className="fx-resolution"
          onSubmit={(event) => void resolveRate(event, component)}>
          <strong>{component.currency_code}/{component.reporting_currency} · {calendarDate(component.fx_candidates[0].as_of_date)}</strong>
          <label>Selected source rate<select name="selected-rate">
            {component.fx_candidates.map((candidate) => <option key={candidate.id} value={candidate.id}>
              1 {candidate.base_currency} = {formatDecimal(candidate.rate)} {candidate.quote_currency} · {candidate.source}
            </option>)}
          </select></label>
          <label>Reason<input name="reason" required maxLength={500} /></label>
          <button className="primary" disabled={busy}>Use selected rate</button>
        </form>)}
      </section>}

      <section className="panel" aria-labelledby="fx-rate-title">
        <div className="section-heading"><div><span className="eyebrow">FX OBSERVATIONS</span><h2 id="fx-rate-title">Dated exchange rates</h2></div></div>
        <p className="muted compact">Fetch daily ECB reference rates for the report date. Matapan stores EUR-base observations and derives cross-rates through EUR. ECB rates are informational reference rates, not transaction prices. Rates are retained as dated evidence.</p>
        <button className="primary" disabled={busy || ecbSyncing} onClick={() => void syncEcbRates()}>
          {ecbSyncing ? "Fetching ECB rates…" : "Fetch ECB rates for report date"}
        </button>
        <p className="muted compact">The fetch covers the selected report date and the preceding seven days, including all currencies published by the ECB. Weekends and other non-publication days have no observation.</p>
        <h3>Enter a direct rate manually</h3>
        <p className="muted compact">For a manual observation, one base-currency unit equals the quote-currency amount.</p>
        <form onSubmit={saveFxRate} className="form-grid">
          <label>Base currency<input name="base-currency" required minLength={3} maxLength={3} pattern="[A-Za-z]{3}"
            list="needed-currencies" placeholder={neededCurrencies[0] || "USD"} /></label>
          <label>Quote currency<input name="quote-currency" required minLength={3} maxLength={3} pattern="[A-Za-z]{3}"
            value={quoteCurrency} onChange={(event) => setQuoteCurrency(event.target.value.toUpperCase())} /></label>
          <label>Rate date<input name="as-of-date" type="date" required defaultValue={asOf} /></label>
          <label>Rate<input name="rate" required inputMode="decimal" pattern="(0|[1-9][0-9]*)(\.[0-9]{1,16})?" /></label>
          <label>Source<input name="source" required maxLength={120} placeholder="e.g. SNB daily rate" /></label>
          <div className="button-row"><button className="primary" disabled={busy}>Save FX rate</button></div>
          <datalist id="needed-currencies">{neededCurrencies.map((currency) => <option key={currency} value={currency} />)}</datalist>
        </form>
        {rates.length > 0 && <details className="report-details">
          <summary>Saved rates ({rates.length})</summary>
          <ul>{rates.slice(0, 20).map((rate) => <li key={rate.id}>
            1 {rate.base_currency} = {formatDecimal(rate.rate)} {rate.quote_currency} · {calendarDate(rate.as_of_date)} · {rate.source}
            {rate.resolution_history.map((resolution) => " · Selection: " + resolution.reason)}
          </li>)}</ul>
        </details>}
      </section>

      <section className="panel" aria-labelledby="tracked-items-title">
        <div className="section-heading"><div><span className="eyebrow">MANUAL VALUATIONS</span><h2 id="tracked-items-title">Assets and liabilities</h2></div></div>
        <p className="muted compact">Add dated values for items that account imports do not cover. A purchase price or original loan amount is not treated as a current valuation.</p>
        <form onSubmit={createItem} className="form-grid">
          <label>Type<select name="kind"><option value="asset">Asset</option><option value="liability">Liability</option></select></label>
          <label>Name<input name="name" required maxLength={120} placeholder="Home, mortgage, or private loan" /></label>
          <label>Currency<input name="currency-code" required minLength={3} maxLength={3} pattern="[A-Za-z]{3}" placeholder="CHF" /></label>
          <label>Value date<input name="as-of-date" type="date" required defaultValue={asOf} /></label>
          <label>Value<input name="amount" required inputMode="decimal" pattern="(0|[1-9][0-9]*)(\.[0-9]{1,8})?" /></label>
          <label>Source or note<input name="note" maxLength={500} placeholder="Manual estimate, valuation source…" /></label>
          <div className="button-row"><button className="primary" disabled={busy}>Add dated item</button></div>
        </form>
        {items.length > 0 && <div className="tracked-items-list">{items.map((item) => {
          const conflict = report?.components.find(
            (component) => component.item_id === item.id && component.valuation_candidates.length > 0,
          );
          return <details key={item.id} className="report-details">
            <summary>{item.name} · {item.kind} · {item.currency_code}</summary>
            <ul>{item.valuations.map((value) => <li key={value.id}>
              {money(value.amount, item.currency_code)} · {calendarDate(value.as_of_date)} · {value.source}
              {value.note ? " · " + value.note : ""}
              {value.resolution_history.map((resolution) => " · Selection: " + resolution.reason)}
            </li>)}</ul>
            {conflict && <form className="fx-resolution" onSubmit={(event) => void resolveValue(event, item)}>
              <strong>Resolve same-date value conflict</strong>
              <label>Value to use<select name="selected-value">
                {conflict.valuation_candidates.map((candidate) => <option key={candidate.id} value={candidate.id}>
                  {money(candidate.amount, item.currency_code)} {candidate.note ? "· " + candidate.note : ""}
                </option>)}
              </select></label>
              <label>Reason<input name="reason" required maxLength={500} /></label>
              <button className="primary" disabled={busy}>Use selected value</button>
            </form>}
            <form className="item-value-form" onSubmit={(event) => void addValue(event, item)}>
              <strong>Add a later valuation</strong>
              <label>Date<input name="as-of-date" type="date" required defaultValue={asOf} /></label>
              <label>Amount<input name="amount" required inputMode="decimal" pattern="(0|[1-9][0-9]*)(\.[0-9]{1,8})?" /></label>
              <label>Source or note<input name="note" maxLength={500} /></label>
              <button disabled={busy}>Save valuation</button>
            </form>
          </details>;
        })}</div>}
      </section>
    </section>
  );
}
