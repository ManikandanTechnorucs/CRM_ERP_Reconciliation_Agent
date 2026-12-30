import type { Preview } from "./api";

export type PreviewRecord = Record<string, string>;

export type PreviewShape =
  | "summary"
  | "rank"
  | "invoice_list"
  | "field_compare"
  | "field_explain"
  | "invoice_compare"
  | "generic";

export interface SummaryFigures {
  crmCount: string;
  crmAmount: string;
  erpCount: string;
  erpAmount: string;
  countVariance: string;
  amountVariance: string;
  remark: string;
}

export interface SummaryDetail extends SummaryFigures {
  description: string;
  channel: string;
}

export interface SummaryChannel extends SummaryFigures {
  date: string;
  channel: string;
  details: SummaryDetail[];
}

export interface SummaryDateGroup {
  date: string;
  channels: SummaryChannel[];
}

export interface GroupedSummary {
  dates: SummaryDateGroup[];
  grand: SummaryFigures | null;
}

const CLEAR_REMARKS = new Set(["matched", "no issues", "successfully reconciled", "subtotal", "grand total"]);
const SUMMARY_COUNT_A = "No. of Enquiries (A)";
const SUMMARY_AMOUNT_B = "Amount (AED) (B)";
const SUMMARY_COUNT_C = "No. of Enquiries (C)";
const SUMMARY_AMOUNT_D = "Amount (AED) (D)";
const SUMMARY_COUNT_E = "No. of Enquiries (E = A-C)";
const SUMMARY_AMOUNT_F = "Amount (AED) (F = B-D)";
const ISSUE_RESULTS = new Set(["differs", "only in crm", "only in erp"]);
const CLEAN_STATUSES = new Set(["matched", "matches"]);

export function recordsFromPreview(preview: Preview): PreviewRecord[] {
  return preview.rows.map((row) => {
    const record: PreviewRecord = {};
    preview.columns.forEach((column, index) => {
      record[column] = row[index] ?? "";
    });
    return record;
  });
}

export function classifyPreview(preview: Preview): PreviewShape {
  const columns = preview.columns;
  const has = (name: string) => columns.includes(name);

  if (
    columns[0] === "Date" &&
    columns[1] === "Description" &&
    columns[2] === "Channel" &&
    has("Remarks") &&
    has(SUMMARY_COUNT_A) &&
    has(SUMMARY_AMOUNT_B) &&
    has(SUMMARY_COUNT_C) &&
    has(SUMMARY_AMOUNT_D)
  ) {
    return "summary";
  }
  if (
    (columns[0] === "Date" ||
      columns[0] === "Channel" ||
      columns[0] === "Customer" ||
      columns[0] === "Report Type" ||
      columns[0] === "Payment Source") &&
    has("CRM transactions") &&
    has("ERP transactions")
  ) {
    return "rank";
  }
  if (has("Field") && has("CRM") && has("ERP") && has("Result")) {
    return "field_compare";
  }
  if (has("Field") && has("CRM") && has("ERP") && !has("Result")) {
    return "field_explain";
  }
  if (has("Invoice") && has("CRM Amount") && has("ERP Amount") && has("Status")) {
    return "invoice_list";
  }
  if (has("Invoice") && has("Status") && (has("CRM Amount") || has("Difference") || has("Details") || has("Remark"))) {
    return "invoice_compare";
  }
  return "generic";
}

export function displayRemark(value: string): string {
  if (CLEAR_REMARKS.has(value.trim().toLowerCase())) {
    return "";
  }
  return value;
}

export function isZeroish(value: string): boolean {
  const normalized = value.trim().replaceAll(",", "");
  return normalized === "" || normalized === "-" || normalized === "0" || normalized === "0.00";
}

export function hasFigureIssue(figures: SummaryFigures): boolean {
  return Boolean(figures.remark) || !isZeroish(figures.countVariance) || !isZeroish(figures.amountVariance);
}

export function hasStatusIssue(status: string): boolean {
  const normalized = status.trim().toLowerCase();
  return Boolean(normalized) && !CLEAN_STATUSES.has(normalized);
}

export function hasResultIssue(result: string): boolean {
  return ISSUE_RESULTS.has(result.trim().toLowerCase());
}

export function dateRangeFromPreview(preview: Preview): string {
  const dates: string[] = [];
  const seen = new Set<string>();
  for (const record of recordsFromPreview(preview)) {
    const value = (record.Date || record["CRM Date"] || "").trim();
    if (!value || seen.has(value)) continue;
    seen.add(value);
    dates.push(value);
  }
  // A shortened list may not hold the first or last date.
  if (dates.length === 0 || preview.truncated) return "";
  if (dates.length === 1) return dates[0];
  // Dates arrive as 28/12/2026 or 28/Dec/2026.
  const sortKey = (value: string) => {
    const [day = "", month = "", year = ""] = value.split("/");
    const named = "janfebmaraprmayjunjulaugsepoctnovdec".indexOf(month.slice(0, 3).toLowerCase());
    const number = /^\d+$/.test(month) ? month : String(named / 3 + 1);
    return `${year}${number.padStart(2, "0")}${day.padStart(2, "0")}`;
  };
  dates.sort((left, right) => sortKey(left).localeCompare(sortKey(right)));
  return `${dates[0]} – ${dates[dates.length - 1]}`;
}

function figuresFromSummary(record: PreviewRecord): SummaryFigures {
  return {
    crmCount: record[SUMMARY_COUNT_A] ?? "",
    crmAmount: record[SUMMARY_AMOUNT_B] ?? "",
    erpCount: record[SUMMARY_COUNT_C] ?? "",
    erpAmount: record[SUMMARY_AMOUNT_D] ?? "",
    countVariance: record[SUMMARY_COUNT_E] ?? "",
    amountVariance: record[SUMMARY_AMOUNT_F] ?? "",
    remark: displayRemark(record.Remarks ?? record.Remark ?? ""),
  };
}

export function groupSummaryRows(preview: Preview): GroupedSummary {
  const dates: SummaryDateGroup[] = [];
  let currentGroup: SummaryDateGroup | null = null;
  let currentChannel: SummaryChannel | null = null;
  let grand: SummaryFigures | null = null;

  for (const record of recordsFromPreview(preview)) {
    const description = (record.Description ?? "").trim();
    const date = (record.Date ?? "").trim();
    const channel = (record.Channel ?? "").trim();

    if (description === "TOTAL") {
      grand = figuresFromSummary(record);
      currentChannel = null;
      continue;
    }

    if (date && !channel) {
      if (!currentGroup || currentGroup.date !== date) {
        currentGroup = { date, channels: [] };
        dates.push(currentGroup);
      }
      currentChannel = {
        date,
        channel: description,
        details: [],
        ...figuresFromSummary(record),
      };
      currentGroup.channels.push(currentChannel);
      continue;
    }

    if (!date && channel) {
      const detail: SummaryDetail = {
        description,
        channel,
        ...figuresFromSummary(record),
      };
      if (currentChannel && currentChannel.channel === channel) {
        currentChannel.details.push(detail);
        continue;
      }
      if (!currentGroup) {
        currentGroup = { date: channel, channels: [] };
        dates.push(currentGroup);
      }
      currentChannel = {
        date: currentGroup.date,
        channel,
        details: [detail],
        ...figuresFromSummary(record),
      };
      currentGroup.channels.push(currentChannel);
    }
  }

  return { dates, grand };
}

export function extraFields(record: PreviewRecord, reserved: Set<string>): Array<[string, string]> {
  return Object.entries(record).filter(([key, value]) => !reserved.has(key) && value.trim() !== "");
}

export interface DifferenceBreakdown {
  channel: number;
  amount: number;
  customer: number;
  reportType: number;
  paymentMethod: number;
  other: number;
}

export interface PaymentSourceCount {
  name: string;
  count: number;
}

export interface OverallSummary {
  shape: PreviewShape;
  crmTransactions: string;
  erpTransactions: string;
  crmAmount: string;
  erpAmount: string;
  amountVariance: string;
  countVariance: string;
  uniqueCustomers: number | null;
  channelCount: number | null;
  reportTypeCount: number | null;
  matched: number | null;
  crmOnly: number | null;
  erpOnly: number | null;
  mismatched: number | null;
  mismatchInvoices: number | null;
  crossDate: number | null;
  duplicate: number | null;
  groupCount: number | null;
  groupKind: "date" | "channel" | "customer" | "report_type" | "payment_source" | null;
  matchedFields: number | null;
  differingFields: number | null;
  differences: DifferenceBreakdown | null;
  paymentSources: PaymentSourceCount[] | null;
}

const PAIRED_STATUSES = new Set(["matched", "difference", "cross-date"]);
const AMOUNT_FIELDS = new Set(["unit price", "total price", "amount", "vat"]);
const PAYMENT_METHOD_FIELDS = new Set(["method of payment", "payment method"]);

function uniqueCount(values: string[]): number {
  const seen = new Set<string>();
  for (const value of values) {
    const normalized = value.trim();
    if (!normalized) continue;
    seen.add(normalized.toLowerCase());
  }
  return seen.size;
}

function formatCountValue(value: number): string {
  return value.toLocaleString("en-US");
}

function totalValue(preview: Preview, keys: string[]): string {
  for (const key of keys) {
    const value = preview.totals[key];
    if (value !== undefined && value !== "") return value;
  }
  return "";
}

function totalCount(preview: Preview, key: string): number | null {
  const raw = preview.totals[key];
  if (raw === undefined || raw === "") return null;
  const value = Number(String(raw).replaceAll(",", ""));
  return Number.isFinite(value) ? value : null;
}

function emptyBreakdown(): DifferenceBreakdown {
  return { channel: 0, amount: 0, customer: 0, reportType: 0, paymentMethod: 0, other: 0 };
}

function fieldLabelsFromText(text: string): string[] {
  const labels: string[] = [];
  for (const part of text.split(";")) {
    const trimmed = part.trim();
    const match = trimmed.match(/^(.*?)\s+differ/i);
    if (!match) continue;
    const names = match[1]
      .replace(/\s+and\s+/gi, ",")
      .split(",")
      .map((item) => item.trim())
      .filter(Boolean);
    labels.push(...names);
  }
  return labels;
}

function categoriesForFields(labels: string[]): Set<keyof DifferenceBreakdown> {
  const categories = new Set<keyof DifferenceBreakdown>();
  for (const label of labels) {
    const normalized = label.trim().toLowerCase();
    if (normalized === "channel") categories.add("channel");
    else if (AMOUNT_FIELDS.has(normalized)) categories.add("amount");
    else if (normalized === "customer") categories.add("customer");
    else if (normalized === "report type") categories.add("reportType");
    else if (PAYMENT_METHOD_FIELDS.has(normalized)) categories.add("paymentMethod");
    else if (normalized) categories.add("other");
  }
  return categories;
}

function addBreakdown(target: DifferenceBreakdown, categories: Set<keyof DifferenceBreakdown>): void {
  for (const category of categories) {
    target[category] += 1;
  }
}

function hasBreakdown(breakdown: DifferenceBreakdown): boolean {
  return Object.values(breakdown).some((count) => count > 0);
}

function paymentSourceCounts(records: PreviewRecord[]): PaymentSourceCount[] | null {
  if (!records.some((record) => "Payment Source" in record)) return null;
  const counts = new Map<string, number>();
  for (const record of records) {
    const name = (record["Payment Source"] ?? "").trim() || "Unspecified";
    counts.set(name, (counts.get(name) ?? 0) + 1);
  }
  return [...counts.entries()]
    .map(([name, count]) => ({ name, count }))
    .sort((left, right) => right.count - left.count || left.name.localeCompare(right.name));
}

function invoiceKey(record: PreviewRecord, index: number): string {
  return (record.Invoice ?? "").trim() || `row-${index}`;
}

export function buildOverallSummary(preview: Preview): OverallSummary {
  const shape = classifyPreview(preview);
  const records = recordsFromPreview(preview);
  const summary: OverallSummary = {
    shape,
    crmTransactions: totalValue(preview, ["crm_enquiries", "CRM transactions"]),
    erpTransactions: totalValue(preview, ["erp_enquiries", "ERP transactions"]),
    crmAmount: totalValue(preview, ["crm_amount", "CRM amount"]),
    erpAmount: totalValue(preview, ["erp_amount", "ERP amount"]),
    amountVariance: totalValue(preview, ["amount_variance", "Amount difference"]),
    countVariance: totalValue(preview, ["enquiry_variance", "Count difference"]),
    uniqueCustomers: null,
    channelCount: null,
    reportTypeCount: null,
    matched: null,
    crmOnly: null,
    erpOnly: null,
    mismatched: null,
    mismatchInvoices: null,
    crossDate: null,
    duplicate: null,
    groupCount: null,
    groupKind: null,
    matchedFields: null,
    differingFields: null,
    differences: null,
    paymentSources: null,
  };

  if (shape === "summary") {
    const grouped = groupSummaryRows(preview);
    const channels = new Set<string>();
    const reportTypes = new Set<string>();
    for (const group of grouped.dates) {
      for (const channel of group.channels) {
        if (channel.channel.trim()) channels.add(channel.channel.trim().toLowerCase());
        for (const detail of channel.details) {
          if (detail.description.trim()) reportTypes.add(detail.description.trim().toLowerCase());
        }
      }
    }
    summary.channelCount = channels.size;
    summary.reportTypeCount = reportTypes.size;
    if (!summary.crmTransactions && grouped.grand) summary.crmTransactions = grouped.grand.crmCount;
    if (!summary.erpTransactions && grouped.grand) summary.erpTransactions = grouped.grand.erpCount;
    if (!summary.crmAmount && grouped.grand) summary.crmAmount = grouped.grand.crmAmount;
    if (!summary.erpAmount && grouped.grand) summary.erpAmount = grouped.grand.erpAmount;
    if (!summary.countVariance && grouped.grand) summary.countVariance = grouped.grand.countVariance;
    if (!summary.amountVariance && grouped.grand) summary.amountVariance = grouped.grand.amountVariance;
    summary.matched = totalCount(preview, "matched");
    summary.crmOnly = totalCount(preview, "crm_only");
    summary.erpOnly = totalCount(preview, "erp_only");
    summary.mismatched = totalCount(preview, "mismatched");
    summary.mismatchInvoices = totalCount(preview, "mismatch_invoices");
    summary.crossDate = totalCount(preview, "cross_date");
    summary.duplicate = totalCount(preview, "duplicate");
    const channelDiffers = totalCount(preview, "channel_differs");
    const amountDiffers = totalCount(preview, "amount_differs");
    const customerDiffers = totalCount(preview, "customer_differs");
    const reportTypeDiffers = totalCount(preview, "report_type_differs");
    const paymentMethodDiffers = totalCount(preview, "payment_method_differs");
    const otherDiffers = totalCount(preview, "other_differs");
    if (
      channelDiffers !== null ||
      amountDiffers !== null ||
      customerDiffers !== null ||
      reportTypeDiffers !== null ||
      paymentMethodDiffers !== null ||
      otherDiffers !== null
    ) {
      summary.differences = {
        channel: channelDiffers ?? 0,
        amount: amountDiffers ?? 0,
        customer: customerDiffers ?? 0,
        reportType: reportTypeDiffers ?? 0,
        paymentMethod: paymentMethodDiffers ?? 0,
        other: otherDiffers ?? 0,
      };
    }
    return summary;
  }

  if (shape === "rank") {
    const first = preview.columns[0];
    summary.groupCount = records.length;
    summary.groupKind =
      first === "Date"
        ? "date"
        : first === "Customer"
          ? "customer"
          : first === "Report Type"
            ? "report_type"
            : first === "Payment Source"
              ? "payment_source"
              : "channel";
    if (summary.groupKind === "channel") summary.channelCount = records.length;
    if (summary.groupKind === "customer") summary.uniqueCustomers = records.length;
    if (summary.groupKind === "report_type") summary.reportTypeCount = records.length;
    return summary;
  }

  if (shape === "field_compare" || shape === "field_explain") {
    const breakdown = emptyBreakdown();
    let matchedFields = 0;
    let differingFields = 0;
    const customers: string[] = [];
    const channels: string[] = [];
    for (const record of records) {
      const field = (record.Field ?? "").trim();
      const result = (record.Result ?? "").trim().toLowerCase();
      const differs =
        shape === "field_compare"
          ? result === "differs" || result === "only in crm" || result === "only in erp"
          : (record.CRM ?? "") !== (record.ERP ?? "");
      if (differs) {
        differingFields += 1;
        addBreakdown(breakdown, categoriesForFields([field]));
      } else {
        matchedFields += 1;
      }
      if (result === "differs") {
        summary.mismatched = 1;
        summary.mismatchInvoices = 1;
      }
      if (field.toLowerCase() === "customer") customers.push(record.CRM || record.ERP || "");
      if (field.toLowerCase() === "channel") channels.push(record.CRM || record.ERP || "");
    }
    summary.uniqueCustomers = uniqueCount(customers) || null;
    summary.channelCount = uniqueCount(channels) || null;
    summary.matchedFields = matchedFields;
    summary.differingFields = differingFields;
    summary.differences = hasBreakdown(breakdown) ? breakdown : null;
    if (summary.mismatched) {
      summary.matched = 0;
    } else {
      summary.matched = 1;
      summary.mismatched = 0;
      summary.mismatchInvoices = 0;
    }
    return summary;
  }

  if (shape === "invoice_list" || shape === "invoice_compare") {
    const customers = records.map((record) => record.Customer ?? "");
    const channels = records.map((record) => record.Channel ?? "");
    const reportTypes = records.map((record) => record["Report Type"] ?? "");
    let matched = 0;
    let crmOnly = 0;
    let erpOnly = 0;
    let mismatched = 0;
    let crossDate = 0;
    let duplicate = 0;
    const mismatchInvoiceIds = new Set<string>();
    const breakdown = emptyBreakdown();

    records.forEach((record, index) => {
      const status = (record.Status ?? "").trim().toLowerCase();
      if (status === "matched") matched += 1;
      else if (status === "missing in erp") crmOnly += 1;
      else if (status === "missing in crm") erpOnly += 1;
      else if (status === "difference") {
        mismatched += 1;
        mismatchInvoiceIds.add(invoiceKey(record, index));
      } else if (status === "cross-date") crossDate += 1;
      else if (status === "duplicate") duplicate += 1;

      const remark = displayRemark(record.Remark ?? record.Details ?? "");
      const categories = categoriesForFields(fieldLabelsFromText(remark));
      const paired = PAIRED_STATUSES.has(status);
      if (paired && !isZeroish(record.Difference ?? "")) categories.add("amount");
      if (categories.size > 0) addBreakdown(breakdown, categories);
    });

    summary.uniqueCustomers = preview.columns.includes("Customer") ? uniqueCount(customers) : null;
    summary.channelCount = preview.columns.includes("Channel") ? uniqueCount(channels) : null;
    summary.reportTypeCount = preview.columns.includes("Report Type") ? uniqueCount(reportTypes) : null;
    summary.matched = matched;
    summary.crmOnly = crmOnly;
    summary.erpOnly = erpOnly;
    summary.mismatched = mismatched;
    summary.mismatchInvoices = mismatchInvoiceIds.size;
    summary.crossDate = crossDate;
    summary.duplicate = duplicate;
    summary.differences = hasBreakdown(breakdown) ? breakdown : null;
    summary.paymentSources = paymentSourceCounts(records);
    return summary;
  }

  summary.uniqueCustomers = preview.columns.includes("Customer")
    ? uniqueCount(records.map((record) => record.Customer ?? ""))
    : null;
  summary.channelCount = preview.columns.includes("Channel")
    ? uniqueCount(records.map((record) => record.Channel ?? ""))
    : null;
  return summary;
}

export function formatMetricCount(value: number): string {
  return formatCountValue(value);
}

export interface SummaryTableRow {
  metric: string;
  crm: string;
  erp: string;
  common: string;
}

function displayCell(value: string): string {
  const normalized = value.trim().toLowerCase();
  if (!normalized || normalized === "blank" || normalized === "—" || normalized === "-") return "";
  return value;
}

function cell(value: string | number | null | undefined): string {
  if (value === null || value === undefined || value === "") return "";
  if (typeof value === "number") return formatCountValue(value);
  return displayCell(value);
}

export function buildSummaryTable(
  preview: Preview,
  labels: {
    transactions: string;
    amount: string;
    countVariance: string;
    amountVariance: string;
    uniqueCustomers: string;
    channels: string;
    customers: string;
    dates: string;
    reportTypes: string;
    matched: string;
    crmOnly: string;
    erpOnly: string;
    mismatched: string;
    mismatchInvoices: string;
    crossDate: string;
    duplicate: string;
    matchedFields: string;
    differingFields: string;
    channelDiffers: string;
    amountDiffers: string;
    customerDiffers: string;
    reportTypeDiffers: string;
    paymentMethodDiffers: string;
    otherDiffers: string;
    topResult: string;
    differences: string;
    crmTransactions: string;
    erpTransactions: string;
    crmAmount: string;
    erpAmount: string;
  },
): SummaryTableRow[] {
  const shape = classifyPreview(preview);
  const records = recordsFromPreview(preview);
  const overall = buildOverallSummary(preview);
  const rows: SummaryTableRow[] = [];
  const add = (metric: string, crm: string | number | null, erp: string | number | null, common: string | number | null) => {
    const next = { metric, crm: cell(crm), erp: cell(erp), common: cell(common) };
    if (!next.crm && !next.erp && !next.common) return;
    rows.push(next);
  };

  if (shape === "field_compare" || shape === "field_explain") {
    for (const record of records) {
      const result = (record.Result ?? "").trim();
      const crm = displayCell(record.CRM ?? "");
      const erp = displayCell(record.ERP ?? "");
      const common = result || (crm && crm === erp ? crm : "");
      add(record.Field || labels.transactions, crm, erp, common);
    }
    return rows;
  }

  if (shape === "rank" || preview.focus === "rank") {
    const top = preview.rows[0] ?? [];
    const valueAt = (column: string) => {
      const index = preview.columns.indexOf(column);
      return index >= 0 ? top[index] || "" : "";
    };
    add(labels.topResult, "", "", top[0] || "");
    add(labels.transactions, valueAt("CRM transactions"), valueAt("ERP transactions"), "");
    add(labels.amount, valueAt("CRM amount"), valueAt("ERP amount"), "");
    add(labels.differences, "", "", valueAt("Differences"));
    return rows;
  }

  const focus = preview.focus || "";
  if (focus === "crm_only") {
    add(labels.crmOnly, overall.crmOnly, "", "");
    add(labels.amount, overall.crmAmount, "", "");
    return rows;
  }
  if (focus === "erp_only") {
    add(labels.erpOnly, "", overall.erpOnly, "");
    add(labels.amount, "", overall.erpAmount, "");
    return rows;
  }
  if (focus === "amount_variance") {
    add(labels.mismatchInvoices, "", "", overall.mismatchInvoices ?? overall.mismatched);
    add(labels.amount, overall.crmAmount, overall.erpAmount, "");
    add(labels.amountVariance, "", "", overall.amountVariance);
    return rows;
  }
  if (focus === "duplicate") {
    add(labels.duplicate, "", "", overall.duplicate);
    add(labels.amount, overall.crmAmount, overall.erpAmount, "");
    return rows;
  }
  if (focus.endsWith("_difference") || focus === "issues") {
    add(labels.mismatchInvoices, "", "", overall.mismatchInvoices ?? overall.mismatched);
    add(labels.amount, overall.crmAmount, overall.erpAmount, "");
    add(labels.amountVariance, "", "", overall.amountVariance);
    return rows;
  }

  add(labels.transactions, overall.crmTransactions, overall.erpTransactions, "");
  add(labels.amount, overall.crmAmount, overall.erpAmount, "");
  add(labels.countVariance, "", "", overall.countVariance);
  add(labels.amountVariance, "", "", overall.amountVariance);
  add(labels.uniqueCustomers, "", "", overall.uniqueCustomers);
  add(labels.channels, "", "", overall.channelCount);
  add(labels.reportTypes, "", "", overall.reportTypeCount);
  add(labels.matched, "", "", overall.matched);
  add(labels.crmOnly, overall.crmOnly, "", "");
  add(labels.erpOnly, "", overall.erpOnly, "");
  add(labels.mismatched, "", "", overall.mismatched);
  add(labels.mismatchInvoices, "", "", overall.mismatchInvoices);
  add(labels.crossDate, "", "", overall.crossDate);
  add(labels.duplicate, "", "", overall.duplicate);
  add(labels.matchedFields, "", "", overall.matchedFields);
  add(labels.differingFields, "", "", overall.differingFields);
  if (overall.differences) {
    add(labels.channelDiffers, "", "", overall.differences.channel || "");
    add(labels.amountDiffers, "", "", overall.differences.amount || "");
    add(labels.customerDiffers, "", "", overall.differences.customer || "");
    add(labels.reportTypeDiffers, "", "", overall.differences.reportType || "");
    add(labels.paymentMethodDiffers, "", "", overall.differences.paymentMethod || "");
    add(labels.otherDiffers, "", "", overall.differences.other || "");
  }
  if (overall.paymentSources) {
    for (const item of overall.paymentSources) {
      add(item.name, "", "", item.count);
    }
  }
  if (rows.length === 0) {
    add(labels.crmTransactions, preview.totals["CRM transactions"] || preview.totals.crm_enquiries || "", "", "");
    add(labels.erpTransactions, "", preview.totals["ERP transactions"] || preview.totals.erp_enquiries || "", "");
    add(labels.crmAmount, preview.totals["CRM amount"] || preview.totals.crm_amount || "", "", "");
    add(labels.erpAmount, "", preview.totals["ERP amount"] || preview.totals.erp_amount || "", "");
  }
  return rows;
}
