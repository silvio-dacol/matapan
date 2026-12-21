import { useCallback, useEffect, useState } from "react";
import type { FormEvent } from "react";
import { api, calendarDate, errorMessage, money, today } from "./api";
import type { Account, ItemExpenseTag, NetWorthReport, TrackedDocument, TrackedItem, Transaction } from "./api";
import { Notice } from "./Notice";

type ItemKind = "asset" | "liability";

const ITEM_GROUPS: { kind: ItemKind; title: string; description: string; empty: string }[] = [
  { kind: "asset", title: "Things you own", description: "Property, vehicles, and other valuables", empty: "No personal assets added yet." },
  { kind: "liability", title: "Debts", description: "Mortgages, loans, and credit balances", empty: "No debts added yet." },
];

function categoryLabel(category: TrackedItem["category"]) {
  const labels: Record<TrackedItem["category"], string> = {
    home: "Home or property",
    vehicle: "Vehicle",
    jewellery: "Jewellery or valuables",
    personal_item: "Personal item",
    mortgage: "Mortgage",
    loan: "Loan",
    credit: "Credit",
    other: "Other",
  };
  return labels[category];
}

function cents(value: string | null): bigint {
  if (!value) return 0n;
  const match = /^(-?)(\d+)(?:\.(\d*))?$/.exec(value);
  if (!match) return 0n;
  const [, sign, whole, fraction = ""] = match;
  const amount = BigInt(whole) * 100n + BigInt(fraction.padEnd(2, "0").slice(0, 2));
  return sign ? -amount : amount;
}

function centsText(value: bigint): string {
  const absolute = value < 0n ? -value : value;
  return `${value < 0n ? "-" : ""}${absolute / 100n}.${(absolute % 100n).toString().padStart(2, "0")}`;
}

export default function AssetsLiabilitiesPage({ accounts }: { accounts: Account[] }) {
  const [addingKind, setAddingKind] = useState<ItemKind | null>(null);
  const [entryCurrency, setEntryCurrency] = useState("");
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
  const refresh = useCallback(() => setRevision((value) => value + 1), []);
  const physicalComponents = (report?.components || []).filter((component) =>
    component.item_id !== null && (component.kind === "asset" || component.kind === "liability"));
  const physicalAssets = physicalComponents.filter((component) => component.kind === "asset");
  const physicalDebts = physicalComponents.filter((component) => component.kind === "liability");
  const assetTotal = physicalAssets.reduce((total, component) => total + cents(component.converted_amount), 0n);
  const debtTotal = physicalDebts.reduce((total, component) => total + cents(component.converted_amount), 0n);
  const valuedItemIds = new Set(physicalComponents.filter((component) => component.converted_amount !== null).map((component) => component.item_id));
  const itemsNeedingValue = Math.max(0, items.length - valuedItemIds.size);

  useEffect(() => {
    let active = true;
    Promise.all([api.trackedItems(), api.netWorth(today())])
      .then(([saved, currentReport]) => {
        if (active) {
          setItems(saved);
          setReport(currentReport);
          setEntryCurrency((current) => current || currentReport.reporting_currency || accounts[0]?.currency_code || "");
        }
      })
      .catch((failure) => { if (active) setError(errorMessage(failure)); });
    return () => { active = false; };
  }, [revision]);

  async function createItem(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!addingKind) return;
    const form = event.currentTarget;
    const data = new FormData(form);
    setBusy(true); setError(""); setMessage("");
    try {
      await api.createTrackedItem({
        kind: addingKind,
        category: String(data.get("category")) as TrackedItem["category"],
        name: String(data.get("name")).trim(),
        currency_code: String(data.get("currency")).trim().toUpperCase(),
        as_of_date: String(data.get("date")),
        amount: String(data.get("amount")).trim(),
        note: String(data.get("note") || "").trim() || null,
      });
      form.reset();
      setAddingKind(null);
      setMessage(`${addingKind === "asset" ? "Asset" : "Debt"} saved with a dated value.`);
      refresh();
    } catch (failure) { setError(errorMessage(failure)); }
    finally { setBusy(false); }
  }

  async function addValue(event: FormEvent<HTMLFormElement>, item: TrackedItem) {
    event.preventDefault(); const form = event.currentTarget; const data = new FormData(form);
    setBusy(true); setError("");
    try {
      await api.addTrackedValue(item.id, { as_of_date: String(data.get("date")), amount: String(data.get("amount")).trim(), note: String(data.get("note") || "").trim() || null });
      form.reset(); setMessage(`A new dated value was saved for ${item.name}.`); refresh();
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
    try { await api.tagPhysicalItemExpense(item.id, txId); await loadItemTags(item.id); setMessage(`Expense linked to ${item.name}. This reference does not change valuation or totals.`); }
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
    try { await api.resolveTrackedValue(item.id, String(data.get("value")), String(data.get("reason")).trim()); setMessage(`Selected the value for ${item.name}; other evidence remains saved.`); refresh(); }
    catch (failure) { setError(errorMessage(failure)); } finally { setBusy(false); }
  }

  function renderItem(item: TrackedItem) {
    const latestValue = item.valuations[0];
    const conflict = report?.components.find((component) => component.item_id === item.id && component.valuation_candidates.length > 0);
    return <details key={item.id} className="physical-item" onToggle={(event) => {
      if ((event.currentTarget as HTMLDetailsElement).open) {
        if (!documents[item.id]) void loadDocuments(item.id);
        if (!expenseTags[item.id]) void loadItemTags(item.id);
      }
    }}>
      <summary>
        <span className="physical-item-name"><strong>{item.name}</strong><small>{categoryLabel(item.category)}</small></span>
        <span className="physical-item-amount">
          <strong>{latestValue ? money(latestValue.amount, item.currency_code) : "No value"}</strong>
          <small>{latestValue ? `As of ${calendarDate(latestValue.as_of_date)}` : "Add a dated value"}</small>
        </span>
      </summary>
      <div className="physical-item-content">
        {conflict && <form className="fx-resolution" onSubmit={(event) => void resolveValue(event, item)}>
          <strong>Choose which value to use</strong>
          <p className="form-note">Two sources recorded different values for the same date. Both remain saved for review.</p>
          <label>Value to use<select name="value">{conflict.valuation_candidates.map((candidate) => <option key={candidate.id} value={candidate.id}>{money(candidate.amount, item.currency_code)}{candidate.note ? ` - ${candidate.note}` : ""}</option>)}</select></label>
          <label>Why are you choosing this value?<input name="reason" required maxLength={500} /></label>
          <button className="primary" disabled={busy}>Use this value</button>
        </form>}
        <details className="item-tools">
          <summary>Value history and supporting details</summary>
          <div className="item-tools-content">
            <section className="item-detail-section">
              <h3>Value history</h3>
              {item.valuations.length === 0 ? <p className="muted">No dated values saved.</p> : <ul>{item.valuations.map((value) => <li key={value.id}>
                <span>{money(value.amount, item.currency_code)} on {calendarDate(value.as_of_date)}</span>
                <small>{value.source}{value.note ? ` - ${value.note}` : ""}</small>
              </li>)}</ul>}
              <form className="item-value-form" onSubmit={(event) => void addValue(event, item)}>
                <strong>Update this value</strong>
                <label>Date<input name="date" type="date" required defaultValue={today()} /></label>
                <label>{item.kind === "asset" ? "Current estimated value" : "Amount still owed"}<input name="amount" required inputMode="decimal" pattern="(0|[1-9][0-9]*)(\.[0-9]{1,8})?" /></label>
                <label>Source or note<input name="note" maxLength={500} placeholder="Optional" /></label>
                <button disabled={busy}>Save value</button>
              </form>
            </section>
            <section className="item-detail-section">
              <h3>Related account</h3>
              <p className="muted">Link a bank account used to pay for or finance this item. The link does not add another value to Net Worth.</p>
              <div className="item-account-link">
                <select aria-label={`Related institution account for ${item.name}`} value={selectedAccounts[item.id] ?? item.related_account_id ?? ""} onChange={(event) => setSelectedAccounts((current) => ({ ...current, [item.id]: event.target.value }))}>
                  <option value="">No linked account</option>{accounts.map((account) => <option key={account.id} value={account.id}>{account.name} - {account.institution || "Account"}</option>)}
                </select>
                <button disabled={busy} onClick={() => void saveRelatedAccount(item)}>Save account link</button>
              </div>
            </section>
            <section className="item-detail-section">
              <h3>Related expenses</h3>
              <p className="muted">Tag repairs, insurance, or purchase transactions for reference. Tags do not change balances or net worth.</p>
              <div className="item-account-link">
                <select aria-label={`Account for expenses related to ${item.name}`} value={selectedAccounts[`expense-${item.id}`] || ""} onChange={(event) => void selectExpenseAccount(item.id, event.target.value)}>
                  <option value="">Choose an account</option>{accounts.map((account) => <option key={account.id} value={account.id}>{account.name}</option>)}
                </select>
                <select aria-label={`Expense transaction related to ${item.name}`} value={selectedTransactions[item.id] || ""} onChange={(event) => setSelectedTransactions((current) => ({ ...current, [item.id]: event.target.value }))}>
                  <option value="">Choose a transaction</option>{(transactionRows[selectedAccounts[`expense-${item.id}`] || ""] || []).filter((transaction) => transaction.amount.startsWith("-")).map((transaction) => <option key={transaction.id} value={transaction.id}>{calendarDate(transaction.posted_at)} - {transaction.source_description} - {money(transaction.amount, transaction.currency_code)}</option>)}
                </select>
                <button disabled={busy || !selectedTransactions[item.id]} onClick={() => void tagExpense(item)}>Tag expense</button>
              </div>
              {(expenseTags[item.id] || []).length > 0 && <ul>{expenseTags[item.id].map((tag) => <li key={tag.id}>
                <span>{calendarDate(tag.posted_at)} - {tag.description} - {money(tag.amount, tag.currency_code)} - {tag.account_name}</span>
                <button type="button" disabled={busy} onClick={async () => { setBusy(true); try { await api.untagPhysicalItemExpense(item.id, tag.id); await loadItemTags(item.id); } catch (failure) { setError(errorMessage(failure)); } finally { setBusy(false); } }}>Remove tag</button>
              </li>)}</ul>}
            </section>
            <section className="item-detail-section">
              <h3>Documents</h3>
              <p className="muted">Store a valuation, loan statement, or other file with this item. Maximum 15 MiB per file.</p>
              <label className="file-picker">Add document<input type="file" disabled={busy} onChange={(event) => { void uploadDocument(item, event.target.files?.[0]); event.currentTarget.value = ""; }} /></label>
              {(documents[item.id] || []).length === 0 ? <p className="muted">No documents saved for this item.</p> : <ul>{documents[item.id].map((document) => <li key={document.id}>
                <a href={api.trackedDocumentUrl(item.id, document.id)}>{document.filename}</a><small>{(document.size / 1024).toFixed(0)} KB</small>
                <button type="button" disabled={busy} onClick={() => void removeDocument(item, document)}>Remove</button>
              </li>)}</ul>}
            </section>
          </div>
        </details>
      </div>
    </details>;
  }

  return <section className="assets-page" aria-labelledby="assets-title">
    <header className="workspace-header"><div><span className="eyebrow">YOUR FINANCIAL PICTURE</span><h1 id="assets-title">Assets &amp; liabilities</h1>
      <p>Keep property and personal items alongside the debts attached to them.</p></div></header>
    {error && <Notice error>{error} <button onClick={refresh}>Retry</button></Notice>}{message && <Notice>{message}</Notice>}

    <section className="panel physical-summary" aria-labelledby="physical-summary-title">
      <div className="section-heading"><div><span className="eyebrow">ITEMS IN THIS SECTION</span><h2 id="physical-summary-title">Physical assets and debts</h2></div>
        {report && <span className="tag">As of {calendarDate(report.as_of_date)}</span>}
      </div>
      {report?.reporting_currency ? <>
        <div className="physical-summary-totals">
          <div><span>Physical assets</span><strong>{money(centsText(assetTotal), report.reporting_currency)}</strong><small>{items.filter((item) => item.kind === "asset").length} recorded</small></div>
          <div><span>Debts</span><strong>{money(centsText(debtTotal), report.reporting_currency)}</strong><small>{items.filter((item) => item.kind === "liability").length} recorded</small></div>
        </div>
        <p className="physical-summary-note">These totals include only the property, personal items, and debts listed below. Bank and investment accounts are shown on the Net Worth page.</p>
        {itemsNeedingValue > 0 && <p className="physical-summary-attention">{itemsNeedingValue} {itemsNeedingValue === 1 ? "item is" : "items are"} excluded until a usable value and exchange rate are available.</p>}
      </> : <p className="physical-summary-note">Set a reporting currency in Settings to see combined totals here. Each item remains listed in its own currency below.</p>}
    </section>

    <section className="physical-entry" aria-labelledby="physical-entry-title">
      <div className="physical-entry-heading">
        <div><span className="eyebrow">PROPERTY AND DEBT</span><h2 id="physical-entry-title">Add something you own or owe</h2></div>
        <p>Start with a current estimate or balance. You can add source documents and history later.</p>
      </div>
      <div className="quick-add-choices">
        <button type="button" className={addingKind === "asset" ? "quick-add-choice selected" : "quick-add-choice"} onClick={() => { setAddingKind(addingKind === "asset" ? null : "asset"); setError(""); }}>
          <span className="quick-add-symbol" aria-hidden="true">+</span>
          <span><strong>Add an asset</strong><small>A home, car, or valuable item</small></span>
          <span className="quick-add-arrow" aria-hidden="true">{addingKind === "asset" ? "−" : "→"}</span>
        </button>
        <button type="button" className={addingKind === "liability" ? "quick-add-choice selected" : "quick-add-choice"} onClick={() => { setAddingKind(addingKind === "liability" ? null : "liability"); setError(""); }}>
          <span className="quick-add-symbol debt" aria-hidden="true">−</span>
          <span><strong>Add a debt</strong><small>A mortgage, loan, or credit balance</small></span>
          <span className="quick-add-arrow" aria-hidden="true">{addingKind === "liability" ? "−" : "→"}</span>
        </button>
      </div>
      {addingKind && <section className="quick-add-panel" aria-labelledby="quick-add-title">
        <div className="quick-add-panel-heading"><div><span className="eyebrow">NEW {addingKind === "asset" ? "ASSET" : "DEBT"}</span><h3 id="quick-add-title">What would you like to record?</h3></div>
          <button type="button" aria-label="Close add form" onClick={() => setAddingKind(null)}>Close</button></div>
        <form className="quick-add-form" onSubmit={createItem}>
          <label>Type<select name="category">{addingKind === "asset" ? <>
            <option value="home">Home or property</option><option value="vehicle">Vehicle</option><option value="jewellery">Jewellery or valuables</option><option value="personal_item">Personal item</option><option value="other">Other asset</option>
          </> : <><option value="mortgage">Mortgage</option><option value="loan">Loan</option><option value="credit">Credit balance</option><option value="other">Other debt</option></>}</select></label>
          <label>Name<input name="name" required maxLength={120} autoFocus placeholder={addingKind === "asset" ? "For example, family home" : "For example, home mortgage"} /></label>
          <label>{addingKind === "asset" ? "Current estimated value" : "Amount still owed"}<input name="amount" required inputMode="decimal" pattern="(0|[1-9][0-9]*)(\.[0-9]{1,8})?" placeholder="0.00" /></label>
          <label>Currency code<input name="currency" required minLength={3} maxLength={3} pattern="[A-Za-z]{3}" value={entryCurrency} onChange={(event) => setEntryCurrency(event.target.value.toUpperCase())} placeholder="CHF" /></label>
          <label>Value date<input name="date" type="date" required defaultValue={today()} /><small>Use the date of the estimate or statement.</small></label>
          <details className="optional-entry-details"><summary>Add a source note (optional)</summary><label>Where did this value come from?<input name="note" maxLength={500} placeholder="Recent estimate, lender statement, or your own estimate" /></label></details>
          <p className="quick-add-guidance">For a home with a mortgage, add the home's estimated value as an asset and the remaining mortgage balance as a debt.</p>
          <div className="button-row"><button type="button" onClick={() => setAddingKind(null)}>Cancel</button><button className="primary" disabled={busy}>Save {addingKind === "asset" ? "asset" : "debt"}</button></div>
        </form>
      </section>}
    </section>

    <section className="physical-inventory" aria-labelledby="physical-inventory-title">
      <div className="section-heading"><div><span className="eyebrow">YOUR RECORDS</span><h2 id="physical-inventory-title">Property and debts</h2></div><span className="tag">{items.length} items</span></div>
      <div className="physical-list-grid">{ITEM_GROUPS.map((group) => {
        const groupItems = items.filter((item) => item.kind === group.kind);
        return <section key={group.kind} className="physical-list-group" aria-labelledby={`group-${group.kind}`}>
          <div className="physical-list-heading"><div><h3 id={`group-${group.kind}`}>{group.title}</h3><p>{group.description}</p></div><span className="tag">{groupItems.length}</span></div>
          {groupItems.length === 0 ? <div className="physical-empty"><p>{group.empty}</p><button type="button" onClick={() => setAddingKind(group.kind)}>Add {group.kind === "asset" ? "an asset" : "a debt"}</button></div> : <div className="physical-items">{groupItems.map(renderItem)}</div>}
        </section>;
      })}</div>
    </section>
  </section>;
}
