import type { Lang } from "./i18n";
import { t } from "./i18n";

export interface Suggestion {
  id: string;
  label: string;
  query: string;
  description?: string;
  action?: "ask" | "download";
}

export interface YesterdayReport {
  download_url: string | null;
  message: string;
}

export interface Preview {
  title: string;
  columns: string[];
  rows: string[][];
  totals: Record<string, string>;
  truncated: boolean;
  focus?: string | null;
  show_details?: boolean;
  question_kind?: string | null;
  fact_columns?: string[];
  facts?: string[][];
  show_rows?: boolean | null;
}

export interface ChatResponse {
  response_type: "reconciliation" | "table" | "clarification" | "out_of_scope" | "greeting" | "error";
  answer: string;
  preview: Preview | null;
  source: "cosmos" | "datalake" | "blob" | "none";
  report_id: string | null;
  download_url: string | null;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  text: string;
  response?: ChatResponse;
}

export async function fetchSuggestions(lang: Lang): Promise<Suggestion[]> {
  const response = await fetch(`/api/suggestions?lang=${lang}`);
  if (!response.ok) {
    throw new Error(t(lang).suggestionsUnavailable);
  }
  const payload = (await response.json()) as { questions: Suggestion[] };
  return payload.questions;
}

export async function prepareYesterdayReport(lang: Lang): Promise<YesterdayReport> {
  const response = await fetch(`/api/reports/yesterday?lang=${lang}`);
  if (!response.ok) {
    throw new Error(t(lang).downloadFailed);
  }
  return (await response.json()) as YesterdayReport;
}

export function startDownload(url: string): void {
  const link = document.createElement("a");
  link.href = url;
  link.download = "";
  document.body.appendChild(link);
  link.click();
  link.remove();
}

export async function sendMessage(sessionId: string, message: string, language: Lang): Promise<ChatResponse> {
  const response = await fetch("/api/chat", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ session_id: sessionId, message, language }),
  });
  if (!response.ok) {
    let detail = t(language).chatFailed;
    try {
      const payload = (await response.json()) as { detail?: unknown; answer?: unknown };
      const answer = typeof payload.answer === "string" ? payload.answer.trim() : "";
      const message = typeof payload.detail === "string" ? payload.detail.trim() : "";
      if (answer) {
        detail = answer;
      } else if (message && message !== "Internal Server Error") {
        detail = message;
      }
    } catch {
      detail = t(language).chatFailed;
    }
    throw new Error(detail);
  }
  return (await response.json()) as ChatResponse;
}

export async function fetchHealth(lang: Lang): Promise<string> {
  const response = await fetch("/api/health");
  if (!response.ok) {
    return t(lang).offline;
  }
  const payload = (await response.json()) as { status: string; data_backend: string };
  if (payload.status !== "ok") {
    return t(lang).checking;
  }
  return t(lang).ready;
}
