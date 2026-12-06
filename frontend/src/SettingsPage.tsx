import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { api, errorMessage } from "./api";
import { Notice } from "./Notice";

export default function SettingsPage() {
  const [currency, setCurrency] = useState("");
  const [timezone, setTimezone] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    Promise.all([api.reportingCurrency(), api.matapanTimezone()])
      .then(([report, zone]) => {
        setCurrency(report.reporting_currency || "");
        setTimezone(zone.default_statement_timezone || "");
      })
      .catch((failure) => setError(errorMessage(failure)));
  }, []);

  async function saveCurrency(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setBusy(true); setError(""); setMessage("");
    try {
      const previous = currency;
      const result = await api.setReportingCurrency(currency.trim().toUpperCase());
      setCurrency(result.reporting_currency);
      setMessage(previous !== result.reporting_currency
        ? `Reporting currency set to ${result.reporting_currency}. Historical ECB rates will download when you open Net worth.`
        : "Reporting currency saved.");
    } catch (failure) { setError(errorMessage(failure)); }
    finally { setBusy(false); }
  }

  async function saveTimezone(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setBusy(true); setError(""); setMessage("");
    try {
      const result = await api.setMatapanTimezone(timezone.trim());
      setTimezone(result.default_statement_timezone);
      setMessage("Website default timezone saved. Accounts without an override will use it.");
    } catch (failure) { setError(errorMessage(failure)); }
    finally { setBusy(false); }
  }

  return <section className="settings-page" aria-labelledby="settings-title">
    <header className="workspace-header"><div><span className="eyebrow">PREFERENCES</span><h1 id="settings-title">Settings</h1>
      <p>Website wide defaults apply across your Matapan workspace.</p></div></header>
    {error && <Notice error>{error}</Notice>}{message && <Notice>{message}</Notice>}
    <section className="panel" aria-labelledby="global-settings-title">
      <div className="section-heading"><div><span className="eyebrow">WHOLE WEBSITE</span><h2 id="global-settings-title">Global settings</h2></div></div>
      <form onSubmit={saveCurrency} className="settings-form">
        <label>Reporting currency
          <input required minLength={3} maxLength={3} pattern="[A-Za-z]{3}" value={currency}
            onChange={(event) => setCurrency(event.target.value.toUpperCase())} placeholder="CHF" />
        </label>
        <p className="form-note">Used to present converted amounts in reports. Daily ECB rates are cached locally when needed.</p>
        <div className="button-row"><button className="primary" disabled={busy}>Save reporting currency</button></div>
      </form>
      <form onSubmit={saveTimezone} className="settings-form">
        <label>Default statement timezone
          <input required maxLength={100} value={timezone} onChange={(event) => setTimezone(event.target.value)} placeholder="Europe/Zurich" />
        </label>
        <p className="form-note">Interprets imported local timestamps when an account has no timezone override. Use an IANA timezone. Changes can affect reconciliation proposals.</p>
        <div className="button-row"><button disabled={busy}>Save default timezone</button></div>
      </form>
    </section>
    <section className="panel" aria-labelledby="account-settings-title">
      <div className="section-heading"><div><span className="eyebrow">PER ACCOUNT</span><h2 id="account-settings-title">Account settings</h2></div><span className="tag">Next scope</span></div>
      <p className="muted">Account currency and statement timezone override are already stored on each account. More account specific preferences can live with that account; they will not affect the website wide reporting currency or default timezone.</p>
    </section>
  </section>;
}
