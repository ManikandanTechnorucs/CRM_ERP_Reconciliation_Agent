# Business process

## Workflow

1. Finance keeps CRM and ERP history in the Data Lake. The agent only reads it.
2. Every hour the sync job loads the rolling window into Cosmos DB and skips unchanged rows.
3. At 00:00 and again at 07:00 in the business timezone, the agent refreshes the match window and builds yesterday's workbook.
4. The workbook is stored under `reports/history/YYYY/MM/DD/` and the latest scheduled file is replaced.
5. A user can open yesterday's stored report, ask for another date, or compare records by invoice, customer, or field.
6. Dates inside the latest 7 calendar days are served from Cosmos DB. Older dates are read from the Data Lake. The matching rules are the same.
7. At 00:30 the retention job deletes cached transactions older than the window. Lake files stay in place.

The 7-day window is the business today plus the previous 6 days. A row dated the morning after midnight in `Asia/Dubai` belongs to the new day even when UTC is still on the previous day.

## Field mapping

Invoice number is the only match key: CRM `Invoice No` = ERP `CRM Invoice number`. Two rows are not matched because their amounts are equal.

| CRM | ERP | Use |
|---|---|---|
| Invoice No | CRM Invoice number | Match key |
| Customer | Customer name | Validation |
| Report Type | Report name | Validation and summary description |
| Application Id | CRM Request Number | Validation |
| Payment Source | Payment Channel | Validation |
| SuperApp Payment Number | Payment Reference Id, unless `SUPERAPP_ERP_FIELD` names another column | Validation |
| Request Initiation Type | Request Initiation Type | Validation |
| Location | Location | Validation |
| Channel | Channel, then Channel Name | Validation and summary grouping |
| Unit Price | Amount-Final | Validation |
| Total Price | Total | Validation and the summary amount |
| Date | Invoice date, then Created | Business date and cross-date remark |

VAT is available for questions and is stored on the record. It does not, by itself, fail a match.

Text is trimmed, internal spaces are collapsed, and comparison is case-insensitive. Blank and null are the same empty value. Money is compared to two decimal places. A difference within `AMOUNT_TOLERANCE` (default 0.01) is treated as equal. Numeric dates are day-first, so `14/11/2026` is 14 November 2026.

## Match results

For CRM business date D, ERP candidates are dated from D minus `CROSS_DATE_PAST_DAYS` through D plus `CROSS_DATE_FUTURE_DAYS` (defaults 1 and 2).

- Same-day match: one CRM row and one ERP row, same date, mapped fields agree.
- Cross-date match: one row on each side, fields agree, dates differ. The remark is `Cross-date (+2 days)` or `Cross-date (-1 day)`. The CRM Date and ERP Date columns show the two dates.
- Field mismatch: the invoice matches, and at least one mapped field differs. The remark names those fields once, for example `Channel and SuperApp Payment Number differ`. A date difference is added as `cross-date (+2 days)` and the row is also on the Cross-Date sheet.
- Missing in ERP: the CRM invoice has no ERP row inside the window.
- Missing in CRM: an ERP row on date D is not claimed by exactly one CRM row in the surrounding window.
- Duplicate: the invoice appears more than once on either side inside the window. Those rows are not paired. One ERP row is never given to more than one CRM row.

An ERP row that belongs to a CRM invoice on another day is reported on that CRM date. It is not reported again as missing on the ERP date.

## Summary calculations

Rows are grouped by date, then by location and channel. CRM-anchored results use the CRM date, location, and channel. ERP-only results use the ERP values.

- A = CRM enquiry count
- B = sum of CRM Total Price
- C = ERP enquiry count
- D = sum of ERP Total
- E = A - C
- F = B - D

Each location and channel has a summary row with the date and a name such as `Dubai - AECB Website`, then one row for each report description in it. The same channel on another date is a separate block. The workbook ends with a TOTAL row. A remark names each mismatched field and issue type once, such as `Channel and SuperApp Payment Number differ; Missing in ERP; Cross-date`. A channel, report description, or total with no issues leaves Remarks empty. A zero variance is shown as `-`.

## Workbook

- Summary — `Reconciliation Summary – CRM vs ERP`
- Exceptions — every row that is not a same-day match
- Cross-Date — delayed and early ERP dates, including mismatches that also differ by date
- Duplicates
- Run Info — window, source, timezone, and row counts

The Summary sheet uses a light-blue header. Date, Description, Channel, and Remarks span both header rows. CRM, ERP, and Variance each span their enquiry and amount columns. The header is frozen, amounts keep two decimal places, and remarks wrap.

## Custom questions

A date question runs the full reconciliation and returns the summary preview plus an Excel download.

A field question filters the loaded records, then uses the same matcher so the table can show counts, amounts, differences, and remarks. Examples:

- Payment Source is SuperApp
- transactions for customer ABC
- invoices missing in ERP
- amount differences
- different payment references
- one invoice number

If the date or the comparison target is missing, the agent asks one clarification question. If nothing matches, the answer says so and does not invent rows.
