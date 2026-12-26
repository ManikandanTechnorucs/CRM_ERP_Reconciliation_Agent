import type { Preview } from "./api";
import { t, type Lang } from "./i18n";
import {
  buildSummaryTable,
  classifyPreview,
  dateRangeFromPreview,
} from "./previewLayout";

function emptyDash(value: string | undefined): string {
  const text = (value ?? "").trim();
  if (!text || text.toLowerCase() === "blank" || text === "—" || text === "-") return "-";
  return text;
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
  const ranking = classifyPreview(preview) === "rank" || preview.focus === "rank";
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

      {rows.length > 0 && (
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

      {ranking && <RankingTable preview={preview} lang={lang} />}

      {preview.show_details && preview.columns.includes("Invoice") && (
        <InvoiceDetails preview={preview} lang={lang} />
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
