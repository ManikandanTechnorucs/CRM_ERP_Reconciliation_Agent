import type { Lang } from "./i18n";
import { t } from "./i18n";

export interface Suggestion {
  id: string;
  label: string;
  query: string;
}

export interface Preview {
  title: string;
  columns: string[];
  rows: string[][];
  totals: Record<string, string>;
  truncated: boolean;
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

export async function sendMessage(sessionId: string, message: string, language: Lang): Promise<ChatResponse> {
  const response = await fetch("/api/chat", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ session_id: sessionId, message, language }),
  });
  if (!response.ok) {
    throw new Error(t(language).chatFailed);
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
  return `${t(lang).connected}`;
}
