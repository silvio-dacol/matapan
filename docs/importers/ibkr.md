# Interactive Brokers Activity Statement CSV

Matapan's IBKR import uses the statement's dated **Open Positions**, **Cash
Report**, and **Net Asset Value** sections. It does not import trades or infer
current holdings from transactions.

Create an Activity Statement in CSV format that includes:

- **Account Information:** `Base Currency` and `Period`.
- **Open Positions:** detail rows with `Symbol`, `Quantity`, `Currency`, and
  `Value` or `Market Value`.
- **Cash Report:** `Currency` and `Ending Cash` for each currency.
- **Net Asset Value:** a current `Total` value when available. This value is kept
  as reconciliation evidence only.

IBKR's Activity Statement configuration controls whether position details are
included. Its support guide explains how to turn off “Hide Details for Positions,
Trades and Client Fees Sections?” when generating a custom statement:
[View position details](https://www.interactivebrokers.com/support/faq/content/see-lot-details-activity-statement-29084448).
For CSV output, see [IBKR's Flex Query setup](https://www.interactivebrokers.com/support/faq/content/58445893).

During import, Matapan preserves exact decimal quantities and values, records
each snapshot's date and source row, links equivalent overlapping observations,
and blocks unresolved conflicts. Cash remains separate by currency. NAV is never
added to positions and cash; a component comparison is shown only when all
components have the same currency and observation date as NAV.

The supplied sample uses the four-column `Statement,Header,Field Name,Field
Value` layout and includes detailed positions and current NAV. It has no
per-currency ending cash amounts, so it can be reviewed for holdings but cannot
provide a complete component reconciliation. The private export stays outside
Git.
