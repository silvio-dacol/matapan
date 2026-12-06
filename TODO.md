# TODO

## Standardize FX valuation dates and IBKR reconciliation

- Decide and document the FX source policy for net-worth reporting: ECB daily
  reference rates as the standard, using the latest published rate on or before
  the report date and a shared observation date for cross-rates. Keep any manual
  rate as an explicit, reviewed override.
- Keep valuation dates distinct: net worth uses report-date FX for dated cash
  and position snapshots; transaction-date FX belongs to cash-flow or investment
  performance reporting. Make carried-forward snapshot ages and FX dates clear.
- Make historical IBKR comparisons use the statement's valuation date and a
  consistent FX basis. Explain or surface any remaining difference from the
  broker's NAV, which is reconciliation evidence and must not be added to cash
  and positions.
- Keep `Ending Cash` in net-worth totals once. Show `Ending Settled Cash` as
  overlapping liquidity evidence, not as an additional asset.
- Add regression coverage for historical and current report dates, missing or
  stale FX rates, multi-currency brokerage components, and NAV comparison.
