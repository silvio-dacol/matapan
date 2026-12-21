import { useCallback, useEffect, useState } from "react";
import type { FormEvent } from "react";
import { api, calendarDate, errorMessage, money, today } from "./api";
import type { Account, ItemExpenseTag, NetWorthReport, TrackedDocument, TrackedItem, Transaction } from "./api";
import { Notice } from "./Notice";
import DashboardCharts from "./DashboardCharts";

export default function AssetsLiabilitiesPage({ accounts }: { accounts: Account[] }) {
  const [kind, setKind] = useState<"asset" | "liability">("asset");
  const [items, setItems] = useState<TrackedItem[]>([]);
  const [report, setReport] = useState<NetWorthReport | null>(null);
  const [documents, setDocuments] = useState<Record<string, TrackedDocument[]>>({});
  const [expenseTags, setExpenseTags] = useState<Record<string, ItemExpenseTag[]>>({});
  const [transactionRows, setTransactionRows] = useState<Record<string, Transaction[]>>({});
  const [selectedAccounts, setSelectedAccounts] = useState<Record<string, string>>({});
  const [selectedTransactions, setSelectedTransactions] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [revision, setRevision] = useState(0);
  const refresh = useCallback(() => setRevision((v) => v + 1), []);

  useEffect(() => {
    let active = true;
    Promise.all([api.trackedItems(), api.netWorth(today())])
      .then(([saved, currentReport]) => { if (active) { setItems(saved); setReport(currentReport); } })
      .catch((failure) => { if (active) setError(errorMessage(failure)); });
    return () => { active = false; };
  }, [revision]);

  async function createItem(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); const form = event.currentTarget; const data = new FormData(form);
    setBusy(true); setError(""); setMessage("");
    try {
      await api.createTrackedItem({ kind, category: String(data.get("category")) as TrackedItem["category"], name: String(data.get("name")).trim(),
        currency_code: String(data.get("currency")).trim().toUpperCase(),
        as_of_date: String(data.get("date")), amount: String(data.get("amount")).trim(),
        note: String(data.get("note")).trim() || null });
      form.reset(); setMessage(`${kind === "asset" ? "Asset" : "Liability"} saved with a dated value.`); refresh();
    } catch (failure) { setError(errorMessage(failure)); } finally { setBusy(false); }
  }

  async function addValue(event: FormEvent<HTMLFormElement>, item: TrackedItem) {
    event.preventDefault(); const form = event.currentTarget; const data = new FormData(form);
    setBusy(true); setError("");
    try {
      await api.addTrackedValue(item.id, { as_of_date: String(data.get("date")), amount: String(data.get("amount")).trim(), note: String(data.get("note")).trim() || null });
      form.reset(); setMessage(`A new dated valuation was saved for ${item.name}.`); refresh();
    } catch (failure) { setError(errorMessage(failure)); } finally { setBusy(false); }
  }

  async function loadDocuments(itemId: string) {
    try { const result = await api.trackedDocuments(itemId); setDocuments((current) => ({ ...current, [itemId]: result })); }
    catch (failure) { setError(errorMessage(failure)); }
  }
  async function loadItemTags(itemId: string) {
    try { const result = await api.physicalItemExpenseTags(itemId); setExpenseTags((current) => ({ ...current, [itemId]: result })); }
    catch (failure) { setError(errorMessage(failure)); }
  }
  async function saveRelatedAccount(item: TrackedItem) {
    const accountId = selectedAccounts[item.id] || "";
    setBusy(true); setError("");
    try { await api.linkPhysicalItemAccount(item.id, accountId || null); setMessage(accountId ? "Related institution account saved." : "Institution account link removed."); refresh(); }
    catch (failure) { setError(errorMessage(failure)); } finally { setBusy(false); }
  }
  async function selectExpenseAccount(itemId: string, accountId: string) {
    setSelectedAccounts((current) => ({ ...current, [`expense-${itemId}`]: accountId }));
    if (accountId && !transactionRows[accountId]) {
      try { const result = await api.transactions(accountId); setTransactionRows((current) => ({ ...current, [accountId]: result })); }
      catch (failure) { setError(errorMessage(failure)); }
    }
  }
  async function tagExpense(item: TrackedItem) {
    const txId = selectedTransactions[item.id]; if (!txId) return;
    setBusy(true); setError("");
    try { await api.tagPhysicalItemExpense(item.id, txId); await loadItemTags(item.id); setMessage("Expense linked to " + item.name + ". This is a reference tag and does not change valuation or totals."); }
    catch (failure) { setError(errorMessage(failure)); } finally { setBusy(false); }
  }
  async function uploadDocument(item: TrackedItem, file?: File) {
    if (!file) return;
    setBusy(true); setError("");
    try { await api.uploadTrackedDocument(item.id, file); await loadDocuments(item.id); setMessage(`Saved ${file.name} with ${item.name}.`); }
    catch (failure) { setError(errorMessage(failure)); } finally { setBusy(false); }
  }
  async function removeDocument(item: TrackedItem, document: TrackedDocument) {
    setBusy(true); setError("");
    try { await api.deleteTrackedDocument(item.id, document.id); await loadDocuments(item.id); }
    catch (failure) { setError(errorMessage(failure)); } finally { setBusy(false); }
  }
  async function resolveValue(event: FormEvent<HTMLFormElement>, item: TrackedItem) {
    event.preventDefault(); const data = new FormData(event.currentTarget); setBusy(true); setError("");
    try { await api.resolveTrackedValue(item.id, String(data.get("value")), String(data.get("reason")).trim()); setMessage(`Selected the valuation for ${item.name}; other evidence remains saved.`); refresh(); }
    catch (failure) { setError(errorMessage(failure)); } finally { setBusy(false); }
  }

  const currentItems = items.filter((item) => item.kind === kind);
  return <section className="assets-page" aria-labelledby="assets-title">
    <header className="workspace-header"><div><span className="eyebrow">YOUR FINANCIAL PICTURE</span><h1 id="assets-title">Assets &amp; liabilities</h1>
      <p>Track your accounts, personal assets, and outstanding debts together with dated values.</p></div></header>
    {error && <Notice error>{error} <button onClick={refresh}>Retry</button></Notice>}{message && <Notice>{message}</Notice>}
    <DashboardCharts accounts={accounts} asOf={today()} revision={revision} />
    <div className="item-kind-switch" role="group" aria-label="Choose asset or liability records">
      <button className={kind === "asset" ? "primary" : ""} onClick={() => setKind("asset")}>Assets ({items.filter((item) => item.kind === "asset").length})</button>
      <button className={kind === "liability" ? "primary" : ""} onClick={() => setKind("liability")}>Liabilities ({items.filter((item) => item.kind === "liability").length})</button>
    </div>
    <section className="panel"><div className="section-heading"><div><span className="eyebrow">ADD TO YOUR RECORD</span><h2>New {kind}</h2></div></div>
      <p className="muted">Record a current estimate with its date. Purchase prices and original loan amounts are not treated as current values.</p>
      <form className="form-grid" onSubmit={createItem}>
        <label>Category<select name="category">{kind === "asset" ? <>
          <option value="home">House or property</option><option value="vehicle">Car or vehicle</option><option value="jewellery">Jewellery</option><option value="personal_item">Personal item</option><option value="other">Other</option>
        </> : <><option value="mortgage">Mortgage</option><option value="loan">Loan</option><option value="credit">Credit</option><option value="other">Other liability</option></>}</select></label>
        <label>Name<input name="name" required maxLength={120} placeholder={kind === "asset" ? "House, car, jewellery" : "Mortgage, personal loan"} /></label>
        <label>Currency<input name="currency" required minLength={3} maxLength={3} pattern="[A-Za-z]{3}" placeholder="CHF" /></label>
        <label>Value date<input name="date" type="date" required defaultValue={today()} /></label>
        <label>{kind === "asset" ? "Current estimated value" : "Outstanding amount"}<input name="amount" required inputMode="decimal" pattern="(0|[1-9][0-9]*)(\.[0-9]{1,8})?" /></label>
        <label>Source or note<input name="note" maxLength={500} placeholder="Estimate, statement, details" /></label>
        <div className="button-row"><button className="primary" disabled={busy}>Add {kind}</button></div>
      </form>
    </section>
    <section className="panel"><div className="section-heading"><div><span className="eyebrow">YOUR RECORDS</span><h2>{kind === "asset" ? "Assets" : "Liabilities"}</h2></div><span className="tag">{currentItems.length}</span></div>
      {currentItems.length === 0 ? <p className="muted">No {kind} records yet. Add one above to include its dated value in Net Worth.</p> : <div className="tracked-items-list">{currentItems.map((item) => {
        const conflict = report?.components.find((component) => component.item_id === item.id && component.valuation_candidates.length > 0);
        return <details key={item.id} className="tracked-item" onToggle={(event) => { if ((event.currentTarget as HTMLDetailsElement).open) { if (!documents[item.id]) void loadDocuments(item.id); if (!expenseTags[item.id]) void loadItemTags(item.id); } }}>
          <summary><strong>{item.name}</strong><span className="tag">{item.category.replace("_", " ")} · {item.kind} · {item.currency_code}</span></summary>
          <div className="tracked-item-content"><h3>Valuation history</h3>
            <ul>{item.valuations.map((value) => <li key={value.id}>{money(value.amount, item.currency_code)} · {calendarDate(value.as_of_date)} · {value.source}{value.note ? ` · ${value.note}` : ""}</li>)}</ul>
            {conflict && <form className="fx-resolution" onSubmit={(event) => void resolveValue(event, item)}><strong>Resolve same-date valuation conflict</strong>
              <label>Valuation to use<select name="value">{conflict.valuation_candidates.map((candidate) => <option key={candidate.id} value={candidate.id}>{money(candidate.amount, item.currency_code)}{candidate.note ? ` · ${candidate.note}` : ""}</option>)}</select></label>
              <label>Reason<input name="reason" required maxLength={500} /></label><button className="primary" disabled={busy}>Use selected value</button></form>}
            <form className="item-value-form" onSubmit={(event) => void addValue(event, item)}><strong>Add a later valuation</strong>
              <label>Date<input name="date" type="date" required defaultValue={today()} /></label><label>Amount<input name="amount" required inputMode="decimal" pattern="(0|[1-9][0-9]*)(\.[0-9]{1,8})?" /></label>
              <label>Source or note<input name="note" maxLength={500} /></label><button disabled={busy}>Save valuation</button></form>
            <div className="item-documents"><h3>Related financing account</h3><p className="muted">Link the account where a mortgage or other financing is recorded. This reference does not create another liability or affect Net Worth.</p>
              <div className="item-account-link"><select aria-label={`Related institution account for ${item.name}`} value={selectedAccounts[item.id] ?? item.related_account_id ?? ""} onChange={(event) => setSelectedAccounts((current) => ({ ...current, [item.id]: event.target.value }))}>
                <option value="">No linked account</option>{accounts.map((account) => <option key={account.id} value={account.id}>{account.name} · {account.institution || "Account"}</option>)}</select>
                <button disabled={busy} onClick={() => void saveRelatedAccount(item)}>Save account link</button></div>
            </div>
            <div className="item-documents"><h3>Related expenses</h3><p className="muted">Tag account transactions such as repairs, insurance, or purchase costs. Tags are references only; they do not change balances or net worth.</p>
              <div className="item-account-link"><select aria-label="Choose account for related expense" value={selectedAccounts[`expense-${item.id}`] || ""} onChange={(event) => void selectExpenseAccount(item.id, event.target.value)}><option value="">Choose an account</option>{accounts.map((account) => <option key={account.id} value={account.id}>{account.name}</option>)}</select>
                <select aria-label="Choose related transaction" value={selectedTransactions[item.id] || ""} onChange={(event) => setSelectedTransactions((current) => ({ ...current, [item.id]: event.target.value }))}>
                  <option value="">Choose an expense transaction</option>{(transactionRows[selectedAccounts[`expense-${item.id}`] || ""] || []).filter((transaction) => transaction.amount.startsWith("-")).map((transaction) => <option key={transaction.id} value={transaction.id}>{calendarDate(transaction.posted_at)} · {transaction.source_description} · {money(transaction.amount, transaction.currency_code)}</option>)}
                </select><button disabled={busy || !selectedTransactions[item.id]} onClick={() => void tagExpense(item)}>Tag expense</button></div>
              {(expenseTags[item.id] || []).length > 0 && <ul>{expenseTags[item.id].map((tag) => <li key={tag.id}>{calendarDate(tag.posted_at)} · {tag.description} · {money(tag.amount, tag.currency_code)} · {tag.account_name}
                <button type="button" disabled={busy} onClick={async () => { setBusy(true); try { await api.untagPhysicalItemExpense(item.id, tag.id); await loadItemTags(item.id); } catch (failure) { setError(errorMessage(failure)); } finally { setBusy(false); } }}>Remove tag</button></li>)}</ul>}
            </div>
            <div className="item-documents"><h3>Documents and related files</h3><p className="muted">Files are stored in the local Matapan database with this item. Maximum 15 MiB per file.</p>
              <label className="file-picker">Add document<input type="file" disabled={busy} onChange={(event) => { void uploadDocument(item, event.target.files?.[0]); event.currentTarget.value = ""; }} /></label>
              {(documents[item.id] || []).length === 0 ? <p className="muted">No documents saved for this item.</p> : <ul>{documents[item.id].map((doc) => <li key={doc.id}>
                <a href={api.trackedDocumentUrl(item.id, doc.id)}>{doc.filename}</a> · {(doc.size / 1024).toFixed(0)} KB
                <button type="button" disabled={busy} onClick={() => void removeDocument(item, doc)}>Remove</button></li>)}</ul>}
            </div>
          </div>
        </details>;
      })}</div>}
    </section>
  </section>;
}
