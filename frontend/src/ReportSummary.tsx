import { useState } from "react";
import type { Preview } from "./api";
import { formatPage, t, type Lang } from "./i18n";
import {
  buildSummaryTable,
  classifyPreview,
  dateRangeFromPreview,
} from "./previewLayout";

const PAGE_SIZE = 10;

function emptyDash(value: string | undefined): string {
  const text = (value ?? "").trim();
  if (!text || text.toLowerCase() === "blank" || text === "—" || text === "-") return "-";
  return text;
}

// Transactions, Amount and Matched always come first in a summary and are always shown.
const ESSENTIAL_ROWS = 3;

function hasValue(value: string | undefined): boolean {
  const text = emptyDash(value);
  if (text === "-" || /^(n\/?a|unavailable)$/i.test(text)) return false;
  const number = Number(text.replace(/[,%]/g, ""));
  // Text such as "3 Cancelled" is a value.
  return Number.isNaN(number) || number !== 0;
}

/** Hides a metric only when its count and all its values are empty, so an issue with a net difference of 0.00 stays. */
function visibleSummaryFacts(facts: string[][]): string[][] {
  return facts.filter(([label = "", ...values], index) => {
    const count = label.match(/\(([\d,]+)\)\s*$/)?.[1];
    return index < ESSENTIAL_ROWS || hasValue(count) || values.some(hasValue);
  });
}

export function ReportSummary({
  preview,
  downloadUrl,
  lang,
}: {
  preview: Preview;
  downloadUrl?: string | null;
  lang: Lang;
}) {
  const strings = t(lang);
  const dateRange = dateRangeFromPreview(preview);
  const shape = classifyPreview(preview);
  const ranking = shape === "rank" || preview.focus === "rank";
  // Older stored reports have no question kind and keep the original layout.
  const shaped = Boolean(preview.question_kind);
  const allFacts = preview.facts ?? [];
  const facts = preview.question_kind === "summary" ? visibleSummaryFacts(allFacts) : allFacts;
  const legacySummary = !shaped || (shape === "field_compare" && facts.length === 0);
  const rows = buildSummaryTable(preview, {
    transactions: strings.summaryTransactions,
    amount: strings.summaryAmountMetric,
    countVariance: strings.summaryCountVariance,
    amountVariance: strings.summaryAmountVariance,
    uniqueCustomers: strings.summaryUniqueCustomers,
    channels: strings.summaryChannelsInvolved,
    customers: strings.summaryCustomersInvolved,
    dates: strings.summaryDatesInvolved,
    reportTypes: strings.summaryReportTypes,
    matched: strings.summaryMatched,
    crmOnly: strings.summaryCrmOnly,
    erpOnly: strings.summaryErpOnly,
    mismatched: strings.summaryMismatched,
    mismatchInvoices: strings.summaryMismatchInvoices,
    crossDate: strings.summaryCrossDate,
    duplicate: strings.summaryDuplicate,
    matchedFields: strings.summaryMatchedFields,
    differingFields: strings.summaryDifferingFields,
    channelDiffers: strings.summaryChannelDiffers,
    amountDiffers: strings.summaryAmountDiffers,
    customerDiffers: strings.summaryCustomerDiffers,
    reportTypeDiffers: strings.summaryReportTypeDiffers,
    paymentMethodDiffers: strings.summaryPaymentMethodDiffers,
    otherDiffers: strings.summaryOtherDiffers,
    topResult: strings.summaryTopGroup,
    differences: strings.summaryDifferences,
    crmTransactions: strings.summaryCrmTransactions,
    erpTransactions: strings.summaryErpTransactions,
    crmAmount: strings.summaryCrmAmount,
    erpAmount: strings.summaryErpAmount,
  });

  return (
    <div className="mt-4 space-y-3">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <h3 className="text-sm font-semibold text-ink">{preview.title}</h3>
          {dateRange && (
            <p className="mt-1 text-xs text-ink/60">
              <span className="font-semibold uppercase tracking-wide">{strings.summaryDateRange}: </span>
              {dateRange}
            </p>
          )}
        </div>
        {downloadUrl && (
          <a
            className="inline-flex shrink-0 rounded-full bg-ink px-4 py-2 text-sm font-semibold text-bureau"
            href={downloadUrl}
          >
            {strings.exportExcel}
          </a>
        )}
      </div>

      {shaped && facts.length > 0 && <FactsTable columns={preview.fact_columns ?? []} facts={facts} />}

      {legacySummary && rows.length > 0 && (
        <div className="overflow-x-auto rounded-xl border border-line bg-paper">
          <table className="min-w-full text-left text-xs text-ink">
            <thead className="bg-mist text-[11px] uppercase tracking-wide text-ink/60">
              <tr>
                <th className="px-3 py-2 font-semibold">{strings.summaryMetric}</th>
                <th className="px-3 py-2 font-semibold">{strings.summaryCrmValues}</th>
                <th className="px-3 py-2 font-semibold">{strings.summaryErpValues}</th>
                <th className="px-3 py-2 font-semibold">{strings.summaryCommonValues}</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row, index) => (
                <tr key={`${row.metric}-${index}`} className="border-t border-line">
                  <td className="px-3 py-2 align-top font-medium text-ink">{row.metric}</td>
                  <td className="px-3 py-2 align-top">{emptyDash(row.crm)}</td>
                  <td className="px-3 py-2 align-top">{emptyDash(row.erp)}</td>
                  <td className="px-3 py-2 align-top">{emptyDash(row.common)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {shaped && preview.show_rows && preview.rows.length > 0 && <RowsTable preview={preview} lang={lang} />}

      {!shaped && ranking && <RankingTable preview={preview} lang={lang} />}

      {!shaped && preview.show_details && preview.columns.includes("Invoice") && (
        <InvoiceDetails preview={preview} lang={lang} />
      )}
    </div>
  );
}

function FactsTable({ columns, facts }: { columns: string[]; facts: string[][] }) {
  return (
    <div className="overflow-x-auto rounded-xl border border-line bg-paper">
      <table className="min-w-full text-start text-xs text-ink">
        <thead className="bg-mist text-[11px] uppercase tracking-wide text-ink/60">
          <tr>
            {columns.map((column, index) => (
              <th key={`${column}-${index}`} className="px-3 py-2 text-start font-semibold">
                {column}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {facts.map((row, rowIndex) => (
            <tr key={`${row[0] ?? "fact"}-${rowIndex}`} className="border-t border-line">
              {row.map((value, columnIndex) => (
                <td
                  key={columnIndex}
                  className={`px-3 py-2 align-top ${columnIndex === 0 ? "font-medium text-ink" : "whitespace-nowrap"}`}
                >
                  {emptyDash(value)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function RowsTable({ preview, lang }: { preview: Preview; lang: Lang }) {
  const strings = t(lang);
  const [page, setPage] = useState(1);
  const pageCount = Math.max(1, Math.ceil(preview.rows.length / PAGE_SIZE));
  const start = (page - 1) * PAGE_SIZE;
  const labels: Record<string, string> = {
    Invoice: strings.summaryInvoice,
    Date: strings.summaryDate,
    Customer: strings.summaryCustomer,
    Channel: strings.summaryChannel,
    "Report Type": strings.summaryReportType,
    "Payment Source": strings.summaryPaymentSource,
    "CRM transactions": strings.summaryCrmTransactions,
    "ERP transactions": strings.summaryErpTransactions,
    "CRM amount": strings.summaryCrmAmount,
    "ERP amount": strings.summaryErpAmount,
    "CRM Amount": strings.summaryCrmAmount,
    "ERP Amount": strings.summaryErpAmount,
    "Amount difference": strings.summaryAmountDifference,
    Difference: strings.summaryAmountDifference,
    Differences: strings.summaryDifferences,
    Status: strings.summaryStatus,
    Remark: strings.summaryRemark,
  };
  const pageButton = "rounded-full border border-line bg-paper px-3 py-1 font-semibold text-ink disabled:opacity-40";
  return (
    <div>
      <div className="overflow-x-auto rounded-xl border border-line bg-paper">
        <table className="min-w-full text-start text-xs text-ink">
          <thead className="bg-mist text-[11px] uppercase tracking-wide text-ink/60">
            <tr>
              {preview.columns.map((column) => (
                <th key={column} className="whitespace-nowrap px-3 py-2 text-start font-semibold">
                  {labels[column] ?? column}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {preview.rows.slice(start, start + PAGE_SIZE).map((row, rowIndex) => (
              <tr key={start + rowIndex} className="border-t border-line">
                {preview.columns.map((column, columnIndex) => (
                  <td
                    key={column}
                    className={`px-3 py-2 align-top ${column === "Remark" ? "min-w-48" : "whitespace-nowrap"}`}
                  >
                    {emptyDash(row[columnIndex])}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {pageCount > 1 && (
        <div className="mt-2 flex items-center justify-between gap-3 text-xs text-ink/70">
          <p>{formatPage(lang, page, pageCount, preview.rows.length)}</p>
          <div className="flex gap-2">
            <button type="button" disabled={page <= 1} onClick={() => setPage(page - 1)} className={pageButton}>
              {strings.previous}
            </button>
            <button type="button" disabled={page >= pageCount} onClick={() => setPage(page + 1)} className={pageButton}>
              {strings.next}
            </button>
          </div>
        </div>
      )}
      {preview.truncated && (
        <p className="mt-2 text-xs text-ink/60">{strings.firstRows.replace("{rows}", String(preview.rows.length))}</p>
      )}
    </div>
  );
}

function RankingTable({ preview, lang }: { preview: Preview; lang: Lang }) {
  const strings = t(lang);
  if (preview.columns.length === 0 || preview.rows.length === 0) return null;
  const labels: Record<string, string> = {
    Channel: strings.summaryChannel,
    Customer: strings.summaryCustomer,
    Date: strings.summaryDate,
    "Report Type": strings.summaryReportType,
    "Payment Source": strings.summaryPaymentSource,
    "CRM transactions": strings.summaryCrmTransactions,
    "ERP transactions": strings.summaryErpTransactions,
    "CRM amount": strings.summaryCrmAmount,
    "ERP amount": strings.summaryErpAmount,
    Differences: strings.summaryDifferences,
  };
  return (
    <div className="overflow-x-auto rounded-xl border border-line bg-paper">
      <p className="px-3 pt-3 text-sm font-semibold text-ink">{strings.summaryRanking}</p>
      <table className="mt-2 min-w-full text-left text-xs text-ink">
        <thead className="bg-mist text-[11px] uppercase tracking-wide text-ink/60">
          <tr>
            {preview.columns.map((column) => (
              <th key={column} className="px-3 py-2 font-semibold">
                {labels[column] ?? column}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {preview.rows.map((row, rowIndex) => (
            <tr key={`${row[0] ?? "row"}-${rowIndex}`} className="border-t border-line">
              {preview.columns.map((column, columnIndex) => (
                <td key={`${column}-${rowIndex}`} className="px-3 py-2 align-top">
                  {emptyDash(row[columnIndex])}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function InvoiceDetails({ preview, lang }: { preview: Preview; lang: Lang }) {
  const strings = t(lang);
  const wanted = ["Invoice", "Customer", "Channel", "CRM Amount", "ERP Amount", "Difference", "Status", "Remark", "Details"];
  const columns = wanted.filter((name) => preview.columns.includes(name));
  if (columns.length === 0) return null;
  const indexes = columns.map((name) => preview.columns.indexOf(name));
  const labels: Record<string, string> = {
    Invoice: strings.summaryInvoice,
    Customer: strings.summaryCustomer,
    Channel: strings.summaryChannel,
    "CRM Amount": strings.summaryCrmAmount,
    "ERP Amount": strings.summaryErpAmount,
    Difference: strings.summaryAmountDifference,
    Status: strings.summaryStatus,
    Remark: strings.summaryRemark,
    Details: strings.summaryDetails,
  };
  return (
    <div className="overflow-x-auto rounded-xl border border-line bg-paper">
      <p className="px-3 pt-3 text-sm font-semibold text-ink">{strings.summaryInvoiceDetails}</p>
      <table className="mt-2 min-w-full text-left text-xs text-ink">
        <thead className="bg-mist text-[11px] uppercase tracking-wide text-ink/60">
          <tr>
            {columns.map((column) => (
              <th key={column} className="px-3 py-2 font-semibold">
                {labels[column] ?? column}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {preview.rows.map((row, rowIndex) => (
            <tr key={`${row[0] ?? "row"}-${rowIndex}`} className="border-t border-line">
              {indexes.map((columnIndex, cellIndex) => (
                <td key={`${columns[cellIndex]}-${rowIndex}`} className="px-3 py-2 align-top">
                  {emptyDash(row[columnIndex])}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
