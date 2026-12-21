// Money is always a decimal string. The server owns all financial calculations.
export interface Account {
  id: string;
  name: string;
  institution: string | null;
  currency_code: string;
  revolut_product: "Current" | "Savings" | null;
  created_at: string;
  statement_timezone: string | null;
  cash_allocation: string;
  investment_allocation: string;
  personal_allocation: string;
  pension_allocation: string;
}

export type AccountCreate = Pick<
  Account,
  "name" | "institution" | "currency_code" | "revolut_product"
>;

export interface Balance {
  id: string;
  account_id: string;
  currency_code: string;
  as_of_date: string;
  amount: string;
  source: "manual" | "revolut";
  status: "user_confirmed" | "source_reported";
  source_timestamp: string | null;
  note: string | null;
  recorded_at: string;
  effective_at: string | null;
  effective_offset: string | null;
  reporting_currency: string | null;
  reporting_amount: string | null;
  fx_rate: string | null;
  fx_rate_as_of_date: string | null;
  fx_source: string | null;
  fx_status: string;
}

export interface ImportHistoryBatch {
  id: string;
  status: string;
  created_at: string;
  committed_at: string | null;
  observed_start: string | null;
  observed_end: string | null;
  parser_id: string;
  warnings: string[];
  rows: { id: string; row_number: number; classification: string;
    decision: string | null; transaction_id: string | null;
    description: string; amount: string | null; posted_at: string | null;
    corrected_posted_at: string | null; corrected_offset: string | null;
    record_type?: "position" | "cash" | "aggregate";
    cash_measure?: string | null;
    currency_code?: string | null; quantity?: string | null; market_value?: string | null;
    decision_history?: { id: string; previous_decision: string | null; decision: string;
      reason: string; created_at: string }[];
    candidates: { id: string; description: string; amount: string }[] }[];
}

export interface AccountReport {
  account_id: string;
  currency_code: string;
  as_of_date: string;
  scope: "account_cash";
  status: "partial" | "unavailable";
  amount: string | null;
  balance_as_of_date: string | null;
  balance_status:
    "user_confirmed" | "source_reported" | "missing" | "conflicted";
  source: "manual" | "revolut" | null;
  source_timestamp: string | null;
  balance_effective_at: string | null;
  observation_ids: string[];
  carried_forward: boolean;
  issues: string[];
  resolution: { id: string; selected_balance_id: string; reason: string } | null;
  reporting_currency: string | null;
  reporting_amount: string | null;
  fx_rate: string | null;
  fx_rate_as_of_date: string | null;
  fx_source: string | null;
  fx_status: string;
}

export interface Transaction {
  id: string;
  account_id: string;
  currency_code: string;
  product: string;
  transaction_type: string;
  posted_at: string;
  posted_offset: string | null;
  started_at: string;
  amount: string;
  source_amount: string;
  fee: string;
  source_description: string;
  import_row_ids: string[];
  source: "import" | "manual";
  manual_reason: string | null;
  reporting_currency: string | null;
  reporting_amount: string | null;
  fx_rate: string | null;
  fx_rate_as_of_date: string | null;
  fx_source: string | null;
  fx_status: "available" | "same_currency" | "stale_fx" | "missing_fx" | "fx_conflict" | "reporting_currency_required";
}

export type Classification =
  | "new"
  | "duplicate"
  | "possible_duplicate"
  | "invalid"
  | "excluded"
  | "conflict";
export interface PreviewRow {
  id: string;
  row_number: number;
  classification: Classification;
  product: string;
  currency_code: string;
  transaction_type: string;
  source_state: string;
  description: string;
  posted_at: string | null;
  started_at: string | null;
  amount: string | null;
  source_amount: string | null;
  fee: string | null;
  errors: string[];
  candidate_transactions: {
    id: string;
    posted_at: string;
    amount: string;
    description: string;
  }[];
  decision: string | null;
  transaction_id: string | null;
  balance_id: string | null;
}

export interface ImportPreview {
  id: string;
  account_id: string;
  currency_code: string;
  product: string;
  parser_id: string;
  parser_version: string;
  status: "preview" | "committed" | "cancelled";
  already_imported: boolean;
  expires_at: string;
  observed_start: string | null;
  observed_end: string | null;
  declared_period: null;
  counts: Partial<Record<Classification, number>>;
  warnings: string[];
  balance: {
    classification: "new" | "duplicate" | "conflict";
    amount: string;
    as_of_date: string;
    source_timestamp: string;
    row_id: string;
    existing_balance_id: string | null;
    source: "revolut";
    status: "source_reported";
  } | null;
  rows: PreviewRow[];
}

export interface BrokeragePreviewRow {
  id: string;
  row_number: number;
  record_type: "position" | "cash" | "aggregate";
  cash_measure: string | null;
  classification: "new" | "duplicate" | "conflict" | "invalid";
  decision: "import_new" | "link_duplicate" | "skip" | null;
  currency_code: string | null;
  asset_category: string | null;
  symbol: string | null;
  description: string | null;
  quantity: string | null;
  amount: string | null;
  market_value: string | null;
  errors: string[];
  duplicate_of_row_id: string | null;
}

export interface BrokeragePreview {
  id: string;
  account_id: string;
  currency_code: string;
  parser_id: string;
  parser_version: string;
  status: "preview" | "committed" | "cancelled";
  already_imported: boolean;
  expires_at: string;
  observed_start: string | null;
  observed_end: string | null;
  counts: Record<string, number>;
  warnings: string[];
  rows: BrokeragePreviewRow[];
}

export interface BrokerageReport {
  account_id: string;
  base_currency: string;
  as_of_date: string;
  status: "partial" | "unavailable";
  positions: {
    security_id: string;
    symbol: string;
    description: string;
    asset_category: string;
    quantity: string | null;
    market_value: string | null;
    currency_code: string;
    as_of_date: string;
    carried_forward: boolean;
    conflict: boolean;
    source_row_ids: string[];
    reporting_currency: string | null;
    reporting_amount: string | null;
    fx_rate: string | null;
    fx_rate_as_of_date: string | null;
    fx_source: string | null;
    fx_status: string;
  }[];
  cash_balances: {
    currency_code: string;
    amount: string | null;
    as_of_date: string;
    carried_forward: boolean;
    conflict: boolean;
    source_row_ids: string[];
    reporting_currency: string | null;
    reporting_amount: string | null;
    fx_rate: string | null;
    fx_rate_as_of_date: string | null;
    fx_source: string | null;
    fx_status: string;
  }[];
  calculated_equity: { amount: string; currency_code: string } | null;
  issues: string[];
}

export interface NetWorthIssue {
  code: string;
  severity: "blocker" | "warning" | "information";
  target: string;
  message: string;
  action: string;
}

export interface NetWorthComponent {
  kind: "cash" | "investment" | "asset" | "liability";
  name: string;
  account_id: string | null;
  item_id: string | null;
  currency_code: string;
  amount: string | null;
  as_of_date: string | null;
  age_days: number | null;
  source: string | null;
  source_ids: string[];
  note: string | null;
  status: "available" | "missing" | "conflict" | "fx_conflict" | "missing_fx";
  carried_forward: boolean;
  reporting_currency: string;
  rate: string | null;
  rate_as_of_date: string | null;
  rate_source: string | null;
  fx_resolution_base_currency: string | null;
  fx_resolution_quote_currency: string | null;
  converted_amount: string | null;
  signed_converted_amount: string | null;
  fx_candidates: {
    id: string; rate: string; source: string; as_of_date: string;
    base_currency: string; quote_currency: string;
  }[];
  valuation_candidates: { id: string; amount: string; note: string | null }[];
  issues: NetWorthIssue[];
}

export interface NetWorthReport {
  as_of_date: string;
  reporting_currency: string | null;
  status: "complete" | "partial" | "unavailable";
  net_worth: string | null;
  known_assets_total: string | null;
  known_liabilities_total: string | null;
  rounding_rule: string;
  fx_max_age_days: number;
  components: NetWorthComponent[];
  issues: NetWorthIssue[];
  comparison: {
    as_of_date: string;
    status: "complete" | "partial" | "unavailable";
    net_worth: string | null;
    change: string | null;
    message: string | null;
  } | null;
}

export interface TrackedItem {
  id: string;
  kind: "asset" | "liability";
  category: "home" | "vehicle" | "jewellery" | "personal_item" | "mortgage" | "loan" | "credit" | "other";
  related_account_id: string | null;
  name: string;
  currency_code: string;
  created_at: string;
  valuations: {
    id: string;
    as_of_date: string;
    amount: string;
    source: string;
    note: string | null;
    recorded_at: string;
    resolution_history: { reason: string; created_at: string }[];
  }[];
}

export interface TrackedDocument { id: string; filename: string; content_type: string; size: number; uploaded_at: string; }
export interface ItemExpenseTag { id: string; transaction_id: string; account_id: string; account_name: string; description: string; posted_at: string; amount: string; currency_code: string; }

export interface FxRate {
  id: string;
  base_currency: string;
  quote_currency: string;
  as_of_date: string;
  rate: string;
  source: string;
  recorded_at: string;
  resolution_history: { reason: string; created_at: string }[];
}

export interface BrokerageRowDecision {
  row_id: string;
  action: "import_new" | "link_duplicate" | "skip";
  reason: string;
}

export interface RowDecision {
  row_id: string;
  action: "keep_separate" | "link_duplicate" | "skip";
  transaction_id?: string;
}

export interface CommitResult {
  id: string;
  status: string;
  new_transactions: number;
  transactions_in_batch: number;
  linked_duplicates: number;
  skipped_rows: number;
  balance_id: string | null;
  already_imported: boolean;
}

export interface Checkpoint {
  id: string;
  amount: string;
  effective_at: string;
  effective_offset: string;
}

export interface Reconciliation {
  id: string;
  currency_code: string;
  opening: Checkpoint;
  closing: Checkpoint;
  state: "reconciled" | "unresolved" | "needs_review" | "blocked" | "superseded";
  current: boolean;
  coverage: "unverified";
  coverage_diagnostics: { code: string; message: string; action: string }[];
  movement_count: number;
  real_total: string;
  expected_close: string | null;
  required_adjustment: string | null;
  active_adjustment: string;
  difference: string | null;
  signature: string;
  issues: string[];
  evidence: {
    imports: { id: string; observed_start: string | null; observed_end: string | null;
      warnings: string[]; decisions: { row_id: string; action: string; transaction_id: string | null }[] }[];
    pending_rows: number;
    excluded_rows: number;
    statement_timezone: string | null;
    statement_timezone_source: "account" | "matapan" | "unset";
  };
  history: { id: string; amount: string; state: string; action: string; reason: string;
    approved_at: string; actor: string; replaces_id: string | null }[];
}

export interface Projection {
  at: string;
  amount: string | null;
  status: "confirmed" | "calculated" | "unavailable";
  checkpoint: Checkpoint | null;
  real_total: string;
  movement_count: number;
  issues: string[];
}

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    message: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  let response: Response;
  try {
    response = await fetch(path, { ...options, credentials: "same-origin" });
  } catch {
    throw new ApiError(
      0,
      "Matapan could not connect. Check that the local API is running, then retry.",
    );
  }
  const content = (await response.json().catch(() => null)) as {
    detail?: unknown;
  } | null;
  if (!response.ok) {
    let message =
      "The request could not be completed. Check that the local API is running.";
    if (typeof content?.detail === "string") message = content.detail;
    if (Array.isArray(content?.detail)) {
      message = content.detail
        .map(
          (item: { loc?: string[]; msg?: string }) =>
            `${item.loc?.slice(1).join(" · ") || "Request"}: ${item.msg || "Invalid value"}`,
        )
        .join("; ");
    }
    throw new ApiError(response.status, message);
  }
  return content as T;
}

const json = (body: unknown): RequestInit => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const api = {
  health: () => request<{ status: "ok"; version: string }>("/health"),
  accounts: async () => {
    const accounts: Account[] = [];
    for (let offset = 0; ; offset += 100) {
      const page = await request<Account[]>(
        `/api/v1/accounts?limit=100&offset=${offset}`,
      );
      accounts.push(...page);
      if (page.length < 100) return accounts;
    }
  },
  createAccount: (body: AccountCreate) =>
    request<Account>("/api/v1/accounts", json(body)),
  updateAccountAllocation: (id: string, body: Pick<Account, "cash_allocation" | "investment_allocation" | "personal_allocation" | "pension_allocation">) =>
    request<Account>(`/api/v1/accounts/${id}/allocation`, { ...json(body), method: "PUT" }),
  report: (id: string, date: string) =>
    request<AccountReport>(`/api/v1/accounts/${id}/report?as_of=${date}`),
  brokerageReport: (id: string, date: string) =>
    request<BrokerageReport>(`/api/v1/accounts/${id}/brokerage-report?as_of=${date}`),
  transactions: (id: string, offset = 0) =>
    request<Transaction[]>(
      `/api/v1/accounts/${id}/transactions?limit=25&offset=${offset}`,
    ),
  balances: (id: string, offset = 0) =>
    request<Balance[]>(
      `/api/v1/accounts/${id}/cash-balances?limit=10&offset=${offset}`,
    ),
  resolveBalance: (id: string, selected_balance_id: string, reason: string) =>
    request<AccountReport>(`/api/v1/accounts/${id}/balance-resolution`,
      json({ selected_balance_id, reason })),
  importHistory: (id: string) =>
    request<ImportHistoryBatch[]>(`/api/v1/accounts/${id}/import-history`),
  reviewImportRow: (id: string, action: "keep_separate" | "link_duplicate" | "skip",
    reason: string, transaction_id?: string) =>
    request<{ row_id: string; decision: string; transaction_id: string | null }>(
      `/api/v1/import-rows/${id}/review`,
      json({ action, reason, ...(transaction_id ? { transaction_id } : {}) })),
  importRowDecisionHistory: (id: string) =>
    request<{ id: string; previous_action: string | null; previous_transaction_id: string | null;
      action: string; transaction_id: string | null; reason: string; created_at: string }[]>(
      `/api/v1/import-rows/${id}/decision-history`),
  correctImportTime: (id: string, posted_at: string, reason: string) =>
    request<{ row_id: string; corrected_posted_at: string; corrected_offset: string }>(
      `/api/v1/import-rows/${id}/correct-time`, json({ posted_at, reason })),
  confirmBalance: (
    id: string,
    body: {
      currency_code: string;
      as_of_date: string;
      amount: string;
      note: string | null;
      effective_at?: string;
    },
  ) => request<Balance>(`/api/v1/accounts/${id}/cash-balances`, json(body)),
  createManualMovement: (id: string, body: { posted_at: string; amount: string;
    description: string; reason: string }) =>
    request<Transaction>(`/api/v1/accounts/${id}/transactions/manual`, json(body)),
  statementTimezone: (id: string, zone: string | null) =>
    request<Account>(`/api/v1/accounts/${id}/statement-timezone`, {
      ...json({ statement_timezone: zone }), method: "PUT",
    }),
  matapanTimezone: () =>
    request<{ default_statement_timezone: string | null }>("/api/v1/settings/timezone"),
  setMatapanTimezone: (zone: string) =>
    request<{ default_statement_timezone: string }>("/api/v1/settings/timezone", {
      ...json({ default_statement_timezone: zone }), method: "PUT",
    }),
  reportingCurrency: () =>
    request<{ reporting_currency: string | null; fx_rates_cached_for_reporting_currency: string | null }>("/api/v1/settings/reporting-currency"),
  setReportingCurrency: (reporting_currency: string) =>
    request<{ reporting_currency: string; fx_rates_cached_for_reporting_currency: string | null }>("/api/v1/settings/reporting-currency", {
      ...json({ reporting_currency }), method: "PUT",
    }),
  netWorth: (asOf: string, compareTo?: string) =>
    request<NetWorthReport>(
      "/api/v1/net-worth?as_of=" + encodeURIComponent(asOf) +
        (compareTo ? "&compare_to=" + encodeURIComponent(compareTo) : ""),
    ),
  trackedItems: () => request<TrackedItem[]>("/api/v1/tracked-items"),
  createTrackedItem: (body: {
    kind: "asset" | "liability"; category: TrackedItem["category"]; name: string; currency_code: string;
    as_of_date: string; amount: string; note: string | null;
  }) => request<TrackedItem>("/api/v1/tracked-items", json(body)),
  addTrackedValue: (id: string, body: { as_of_date: string; amount: string; note: string | null }) =>
    request<TrackedItem["valuations"][number]>("/api/v1/tracked-items/" + id + "/valuations", json(body)),
  resolveTrackedValue: (id: string, selected_value_id: string, reason: string) =>
    request<{ id: string; selected_value_id: string }>(
      "/api/v1/tracked-items/" + id + "/valuation-resolution", json({ selected_value_id, reason }),
    ),
  trackedDocuments: (id: string) => request<TrackedDocument[]>(`/api/v1/tracked-items/${id}/documents`),
  uploadTrackedDocument: async (id: string, file: File) => {
    const data = new FormData(); data.append("file", file);
    return request<TrackedDocument>(`/api/v1/tracked-items/${id}/documents`, { method: "POST", body: data });
  },
  deleteTrackedDocument: (id: string, documentId: string) =>
    request<void>(`/api/v1/tracked-items/${id}/documents/${documentId}`, { method: "DELETE" }),
  trackedDocumentUrl: (id: string, documentId: string) => `/api/v1/tracked-items/${id}/documents/${documentId}`,
  linkPhysicalItemAccount: (id: string, account_id: string | null) =>
    request<{ item_id: string; related_account_id: string | null }>(`/api/v1/tracked-items/${id}/related-account`, { ...json({ account_id }), method: "PUT" }),
  physicalItemExpenseTags: (id: string) => request<ItemExpenseTag[]>(`/api/v1/tracked-items/${id}/transactions`),
  tagPhysicalItemExpense: (id: string, transaction_id: string) =>
    request<{ id: string }>(`/api/v1/tracked-items/${id}/transactions`, json({ transaction_id })),
  untagPhysicalItemExpense: (id: string, link_id: string) =>
    request<void>(`/api/v1/tracked-items/${id}/transactions/${link_id}`, { method: "DELETE" }),
  fxRates: () => request<FxRate[]>("/api/v1/fx-rates"),
  createFxRate: (body: {
    base_currency: string; quote_currency: string; as_of_date: string; rate: string; source: string;
  }) => request<FxRate>("/api/v1/fx-rates", json(body)),
  syncEcbFxRates: (asOf: string) =>
    request<{
      source: string; start_date: string; end_date: string;
      observations_added: number; observations_unchanged: number; currencies: string[];
    }>("/api/v1/fx-rates/ecb/sync?as_of=" + encodeURIComponent(asOf), { method: "POST" }),
  backfillEcbFxRates: () => request<{
    reporting_currency: string; already_cached: boolean; observations_added: number;
    observations_unchanged: number; currencies: string[]; start_date: string; end_date: string;
  }>("/api/v1/fx-rates/ecb/backfill", { method: "POST" }),
  resolveFxRate: (body: {
    base_currency: string; quote_currency: string; as_of_date: string;
    selected_rate_id: string; reason: string;
  }) => request<{ id: string; selected_rate_id: string }>("/api/v1/fx-rates/resolution", json(body)),
  reconciliations: (id: string) =>
    request<Reconciliation[]>(`/api/v1/accounts/${id}/reconciliations`),
  adjustment: (id: string, signature: string, reason: string, reverse = false) =>
    request<Reconciliation>(`/api/v1/reconciliations/${id}/${reverse ? "reverse" : "accept"}-adjustment`,
      json({ signature, reason })),
  projection: (id: string, at: string) =>
    request<Projection>(`/api/v1/accounts/${id}/projection?at=${encodeURIComponent(at)}`),
  preview: (id: string, file: File) => {
    const body = new FormData();
    body.append("account_id", id);
    body.append("file", file);
    return request<ImportPreview>("/api/v1/imports/preview", {
      method: "POST",
      body,
    });
  },
  previewBrokerage: (id: string, file: File) => {
    const body = new FormData();
    body.append("account_id", id);
    body.append("file", file);
    return request<BrokeragePreview>("/api/v1/imports/preview", {
      method: "POST",
      body,
    });
  },
  refreshBrokeragePreview: (id: string) =>
    request<BrokeragePreview>(`/api/v1/imports/${id}`),
  commitBrokerage: (id: string, decisions: BrokerageRowDecision[]) =>
    request<{
      id: string;
      status: string;
      created_observations: number;
      linked_duplicates: number;
      skipped_rows: number;
      already_imported: boolean;
    }>(`/api/v1/imports/${id}/commit`, json({ decisions })),
  refreshPreview: (id: string) =>
    request<ImportPreview>(`/api/v1/imports/${id}`),
  commit: (id: string, decisions: RowDecision[], includeBalance: boolean) =>
    request<CommitResult>(
      `/api/v1/imports/${id}/commit`,
      json({ decisions, include_balance: includeBalance }),
    ),
  cancel: (id: string) =>
    request<{ status: string }>(`/api/v1/imports/${id}/cancel`, {
      method: "POST",
    }),
};

export function errorMessage(error: unknown): string {
  return error instanceof Error
    ? error.message
    : "Something went wrong. Please retry.";
}

const DECIMAL_TEXT = /^([+-]?)(\d+)(?:\.(\d*))?$/;

// Round decimal text half up without passing through binary floats.
export function roundToTwoDecimals(value: string): string {
  const match = DECIMAL_TEXT.exec(value);
  if (!match) return value;

  const [, sign, whole, fraction = ""] = match;
  let minorUnits = BigInt(whole + fraction.slice(0, 2).padEnd(2, "0"));
  if ((fraction[2] ?? "0") >= "5") minorUnits += 1n;

  const rounded = minorUnits.toString().padStart(3, "0");
  const roundedWhole = rounded.slice(0, -2);
  const roundedFraction = rounded.slice(-2);
  const negative = sign === "-" && minorUnits !== 0n;
  return (negative ? "-" : "") + roundedWhole + "." + roundedFraction;
}

// Format non-currency decimals, such as share quantities, to at most two places.
export function formatDecimal(value: string | null): string {
  if (value === null) return "Not available";
  if (!DECIMAL_TEXT.test(value)) return value;

  const rounded = roundToTwoDecimals(value);
  const negative = rounded.startsWith("-");
  const [integer, fraction = ""] = rounded.replace(/^-/, "").split(".");
  const trimmedFraction = fraction.replace(/0+$/, "");
  const groupedInteger = integer.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  return (negative ? "−" : "") + groupedInteger + (trimmedFraction ? "." + trimmedFraction : "");
}

// Format monetary decimal text to two places without converting it to a JS number.
export function money(amount: string | null, currency: string): string {
  if (amount === null) return "Not available";
  if (!DECIMAL_TEXT.test(amount)) return amount + " " + currency;
  const rounded = roundToTwoDecimals(amount);
  const negative = rounded.startsWith("-");
  const [integer, fraction = ""] = rounded.replace(/^-/, "").split(".");
  return `${negative ? "−" : ""}${integer.replace(/\B(?=(\d{3})+(?!\d))/g, ",")}.${fraction.padEnd(2, "0")} ${currency}`;
}

export function calendarDate(value: string | null): string {
  if (!value) return "No date";
  // Provider timestamps have no timezone; retain their calendar date.
  return new Intl.DateTimeFormat("en-GB", {
    day: "numeric",
    month: "short",
    year: "numeric",
    timeZone: "UTC",
  }).format(new Date(`${value.slice(0, 10)}T12:00:00Z`));
}

export function today(): string {
  const date = new Date();
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`;
}

export function localOffset(): string {
  const minutes = -new Date().getTimezoneOffset();
  return `${minutes < 0 ? "-" : "+"}${String(Math.floor(Math.abs(minutes) / 60)).padStart(2, "0")}:${String(Math.abs(minutes) % 60).padStart(2, "0")}`;
}

export function checkpointTime(checkpoint: Checkpoint): string {
  return `${new Intl.DateTimeFormat("en-GB", { dateStyle: "medium", timeStyle: "medium", timeZone: checkpoint.effective_offset === "+00:00" ? "UTC" : checkpoint.effective_offset }).format(new Date(checkpoint.effective_at))} UTC${checkpoint.effective_offset}`;
}
