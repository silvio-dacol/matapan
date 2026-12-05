import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { api, ApiError, calendarDate, errorMessage, formatDecimal, money } from "./api";
import type { Account, BrokeragePreview, BrokerageRowDecision } from "./api";
import { Notice } from "./Notice";

const recordLabels = {
  position: "Holding",
  cash: "Cash balance",
  aggregate: "NAV reference",
} as const;

export default function BrokerageImportPanel({
  account,
  onClose,
  onCommitted,
}: {
  account: Account;
  onClose: () => void;
  onCommitted: (message: string) => void;
}) {
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<BrokeragePreview | null>(null);
  const [choices, setChoices] = useState<Record<string, { action: "import_new" | "skip" | ""; reason: string }>>({});
  const [approved, setApproved] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [now, setNow] = useState(Date.now());
  const heading = useRef<HTMLHeadingElement>(null);
  const finalized = preview?.status === "committed";
  const expired = Boolean(preview && !finalized && new Date(preview.expires_at).getTime() <= now);
  const conflicts = preview?.rows.filter((row) => row.classification === "conflict") || [];
  const unresolved = conflicts.filter((row) => {
    const choice = choices[row.id];
    return !choice?.action || !choice.reason.trim();
  }).length;

  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 10_000);
    return () => window.clearInterval(timer);
  }, []);
  useEffect(() => {
    if (preview) heading.current?.focus();
  }, [preview?.id]);
  useEffect(() => {
    if (!preview || finalized) return;
    const warn = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [preview, finalized]);

  function acceptFile(candidate: File | null) {
    setError("");
    if (candidate && !/\.csv$/i.test(candidate.name)) {
      setError("Choose an Interactive Brokers CSV Activity Statement.");
      setFile(null);
      return;
    }
    if (candidate && candidate.size > 10 * 1024 * 1024) {
      setError("The statement must be 10 MiB or smaller.");
      setFile(null);
      return;
    }
    setFile(candidate);
  }

  function showPreview(value: BrokeragePreview) {
    setPreview(value);
    setChoices({});
    setApproved(false);
    setNow(Date.now());
    if (value.already_imported) {
      const text = "This statement was already imported. No duplicate observations were created.";
      setMessage(text);
      onCommitted(text);
    }
  }

  async function upload(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!file || busy) return;
    setBusy(true);
    setError("");
    setMessage("");
    try {
      showPreview(await api.previewBrokerage(account.id, file));
    } catch (failure) {
      setError(errorMessage(failure));
    } finally {
      setBusy(false);
    }
  }

  async function refreshPreview() {
    if (!preview) return;
    setBusy(true);
    setError("");
    try {
      showPreview(await api.refreshBrokeragePreview(preview.id));
      setMessage("Preview refreshed. Review any changed matching results again.");
    } catch (failure) {
      setError(errorMessage(failure));
    } finally {
      setBusy(false);
    }
  }

  async function commit() {
    if (!preview || busy || expired || unresolved || !approved) return;
    setBusy(true);
    setError("");
    try {
      const decisions: BrokerageRowDecision[] = conflicts.flatMap((row) => {
        const choice = choices[row.id];
        if (!choice?.action) return [];
        return [{ row_id: row.id, action: choice.action, reason: choice.reason.trim() }];
      });
      const result = await api.commitBrokerage(preview.id, decisions);
      setPreview({ ...preview, status: "committed", already_imported: true });
      const summary = result.already_imported
        ? "This statement was already imported. No duplicate observations were created."
        : `Import complete. ${result.created_observations} observations saved, ${result.linked_duplicates} linked duplicates, ${result.skipped_rows} skipped.`;
      setMessage(summary);
      onCommitted(summary);
    } catch (failure) {
      setApproved(false);
      setError(errorMessage(failure));
      if (failure instanceof ApiError && failure.status === 409) {
        setChoices({});
        try {
          showPreview(await api.refreshBrokeragePreview(preview.id));
        } catch (refreshFailure) {
          setError(`${errorMessage(failure)} ${errorMessage(refreshFailure)}`);
        }
        setMessage("The import was not confirmed. Review the refreshed preview before retrying.");
      }
    } finally {
      setBusy(false);
    }
  }

  async function cancel() {
    if (busy) return;
    if (!preview || finalized || expired) {
      onClose();
      return;
    }
    setBusy(true);
    setError("");
    try {
      await api.cancel(preview.id);
      onClose();
    } catch (failure) {
      if (failure instanceof ApiError && failure.status === 410) onClose();
      else setError(errorMessage(failure));
    } finally {
      setBusy(false);
    }
  }

  function setChoice(rowId: string, key: "action" | "reason", value: string) {
    setApproved(false);
    setChoices((current) => ({
      ...current,
      [rowId]: { action: current[rowId]?.action || "", reason: current[rowId]?.reason || "", [key]: value } as {
        action: "import_new" | "skip" | "";
        reason: string;
      },
    }));
  }

  return (
    <section className="panel import-panel" aria-labelledby="brokerage-import-title">
      <div className="section-heading">
        <div>
          <span className="eyebrow">INTERACTIVE BROKERS CSV IMPORT</span>
          <h2 id="brokerage-import-title" tabIndex={-1} ref={heading}>
            {finalized ? "Portfolio evidence saved" : preview ? "Review before you import" : "Import holdings and cash"}
          </h2>
        </div>
        <span className="tag">Base currency · {account.currency_code}</span>
      </div>
      <ol className="import-steps" aria-label="Import progress">
        {["Upload", "Review", "Confirm"].map((step, index) => (
          <li key={step} className={index === (finalized ? 2 : preview ? 1 : 0) ? "current" : ""}>
            <span>{index + 1}</span>{step}
          </li>
        ))}
      </ol>
      {error && <Notice error>{error}</Notice>}
      {message && <div className="notice" role="status">{message}</div>}
      {!preview ? (
        <form onSubmit={upload}>
          <fieldset disabled={busy}>
            <div className="upload-zone">
              <span className="upload-symbol" aria-hidden="true">↥</span>
              <h3>{file ? file.name : "Choose your IBKR Activity Statement"}</h3>
              <p>Choose the CSV export from Interactive Brokers.</p>
              <label className="file-picker">
                Choose CSV
                <input type="file" accept=".csv,text/csv" aria-label="Choose Interactive Brokers CSV"
                  onChange={(event) => acceptFile(event.target.files?.[0] || null)} />
              </label>
              <span className="form-note">Detailed Activity Statement CSV · Up to 10 MiB</span>
            </div>
            <p className="muted compact">
              The export must include security symbols, quantities and position values, plus ending cash by currency.
              You will review all observations before they are saved.
            </p>
            <div className="button-row">
              <button className="primary" type="submit" disabled={!file}>{busy ? "Reading statement…" : "Preview statement"}</button>
              <button type="button" onClick={() => void cancel()}>Cancel</button>
            </div>
          </fieldset>
        </form>
      ) : finalized ? (
        <div className="import-success">
          <span className="success-symbol" aria-hidden="true">✓</span>
          <h3>Portfolio observations saved.</h3>
          <p className="muted">Dated holdings and currency cash are shown in the portfolio evidence below. NAV is retained only as a reconciliation reference.</p>
          <button className="primary" onClick={onClose}>Back to account</button>
        </div>
      ) : (
        <>
          <div className="import-context">
            <p>
              <strong>{file?.name || "IBKR Activity Statement"}</strong>
              <span className="cell-subtitle">Statement period: {calendarDate(preview.observed_start)} – {calendarDate(preview.observed_end)}</span>
            </p>
            <button onClick={() => void refreshPreview()} disabled={busy || expired}>Refresh preview</button>
          </div>
          <div className="review-counts">
            {["new", "duplicate", "conflict", "invalid"].map((status) => (
              <div key={status}><strong>{preview.counts[status] || 0}</strong><span>{status === "new" ? "New" : status === "duplicate" ? "Linked duplicates" : status === "conflict" ? "Needs review" : "Invalid"}</span></div>
            ))}
          </div>
          {preview.warnings.length > 0 && (
            <details className="warning-details" open>
              <summary>Statement notes ({preview.warnings.length})</summary>
              <ul>{preview.warnings.map((warning) => <li key={warning}>{warning}</li>)}</ul>
            </details>
          )}
          <div className="review-toolbar"><h3>Holdings, cash and NAV evidence</h3></div>
          {preview.rows.length === 0 ? <p className="muted">No importable observations were found.</p> : (
            <div className="table-scroll">
              <table className="preview-table">
                <caption className="sr-only">Brokerage holdings, cash and NAV preview</caption>
                <thead><tr><th>Type / date</th><th>Source record</th><th className="numeric">Value</th><th>Status / decision</th></tr></thead>
                <tbody>{preview.rows.map((row) => {
                  const choice = choices[row.id] || { action: "", reason: "" };
                  const value = row.market_value ?? row.amount;
                  return <tr key={row.id}>
                    <td>#{row.row_number}<span className="cell-subtitle">{recordLabels[row.record_type]}</span></td>
                    <td>
                      <span className="transaction-description">{row.symbol || row.description || (row.record_type === "aggregate" ? "Portfolio aggregate" : row.currency_code || "Cash")}</span>
                      {row.symbol && row.description && row.description !== row.symbol && <span className="cell-subtitle">{row.description}</span>}
                      <span className="cell-subtitle">{row.asset_category || row.currency_code || ""}{row.quantity ? ` · Qty ${formatDecimal(row.quantity)}` : ""}</span>
                      {row.record_type === "aggregate" && <span className="cell-subtitle">Reconciliation evidence only; excluded from component totals.</span>}
                      {row.duplicate_of_row_id && <span className="cell-subtitle">Linked to prior source row {row.duplicate_of_row_id.slice(0, 8)}.</span>}
                      {row.errors.map((item) => <span className="cell-subtitle" key={item}>{item}</span>)}
                    </td>
                    <td className="numeric amount">{value === null ? "Unavailable" : money(value, row.currency_code || "")}</td>
                    <td>
                      <span className={`row-status ${row.classification}`}>{row.classification === "new" ? "New" : row.classification === "duplicate" ? "Duplicate" : row.classification === "conflict" ? "Needs review" : "Invalid"}</span>
                      {row.classification === "conflict" ? <>
                        <label className="form-note">Decision
                          <select aria-label={`Decision for brokerage row ${row.row_number}`} value={choice.action}
                            disabled={busy || expired} onChange={(event) => setChoice(row.id, "action", event.target.value)}>
                            <option value="">Choose…</option><option value="import_new">Keep this observation separately</option><option value="skip">Skip this row</option>
                          </select>
                        </label>
                        <label className="form-note">Reason
                          <input value={choice.reason} maxLength={500} disabled={busy || expired}
                            onChange={(event) => setChoice(row.id, "reason", event.target.value)} />
                        </label>
                      </> : <span className="cell-subtitle">{row.classification === "duplicate" ? "Link provenance to the saved observation" : row.classification === "invalid" ? "Cannot be imported" : "Included after confirmation"}</span>}
                    </td>
                  </tr>;
                })}</tbody>
              </table>
            </div>
          )}
          <div className="subtle-note">
            Cash and security positions remain separate by currency. The broker’s aggregate equity/NAV is never added to those components; it is used only when a safe same-currency comparison is available.
          </div>
          <label className="check-label import-approval">
            <input type="checkbox" checked={approved} disabled={busy || expired || unresolved > 0}
              onChange={(event) => setApproved(event.target.checked)} />
            I reviewed this dated portfolio evidence and its notes.
          </label>
          {expired && <p className="conflict-explanation">This preview expired. Upload the statement again to review it.</p>}
          <div className="button-row">
            <button className="primary" disabled={busy || expired || unresolved > 0 || !approved}
              onClick={() => void commit()}>{busy ? "Saving…" : "Confirm import"}</button>
            <button disabled={busy} onClick={() => void cancel()}>Cancel import</button>
          </div>
        </>
      )}
    </section>
  );
}
