import { useEffect, useRef, useState } from "react";
import {
  fetchHealth,
  fetchSuggestions,
  sendMessage,
  type ChatMessage,
  type Preview as PreviewData,
  type Suggestion,
} from "./api";
import { applyDocumentLang, formatPage, loadLang, saveLang, t, type Lang } from "./i18n";

function newSessionId(): string {
  return `finance-${crypto.randomUUID()}`;
}

function BrandIcon({ className = "h-5 w-5" }: { className?: string }) {
  return (
    <svg className={className} viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <path
        d="M7 8.5V7a5 5 0 0 1 10 0v1.5"
        stroke="currentColor"
        strokeWidth="1.8"
        strokeLinecap="round"
      />
      <path
        d="M5.5 10.5h2.2A1.3 1.3 0 0 1 9 11.8v2.4A1.3 1.3 0 0 1 7.7 15.5H5.5A1.5 1.5 0 0 1 4 14V12a1.5 1.5 0 0 1 1.5-1.5Zm13 0h-2.2A1.3 1.3 0 0 0 15 11.8v2.4a1.3 1.3 0 0 0 1.3 1.3h2.2A1.5 1.5 0 0 0 20 14v-2a1.5 1.5 0 0 0-1.5-1.5Z"
        stroke="currentColor"
        strokeWidth="1.8"
        strokeLinejoin="round"
      />
      <path d="M9 15.5v.7a3 3 0 0 0 6 0v-.7" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />
    </svg>
  );
}

function SuggestionIcon({ id }: { id: string }) {
  const common = "h-5 w-5 text-brand";
  if (id === "yesterday") {
    return (
      <svg className={common} viewBox="0 0 24 24" fill="none" aria-hidden="true">
        <path d="M8 7h8M8 11h8M8 15h5" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />
        <rect x="4.5" y="3.5" width="15" height="17" rx="2.5" stroke="currentColor" strokeWidth="1.8" />
      </svg>
    );
  }
  if (id === "custom-date") {
    return (
      <svg className={common} viewBox="0 0 24 24" fill="none" aria-hidden="true">
        <rect x="3.5" y="5" width="17" height="15" rx="2.5" stroke="currentColor" strokeWidth="1.8" />
        <path d="M8 3.5V7M16 3.5V7M3.5 10h17" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />
      </svg>
    );
  }
  return (
    <svg className={common} viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <path
        d="M8 8H6.5A2.5 2.5 0 0 0 4 10.5v3A2.5 2.5 0 0 0 6.5 16H8M16 8h1.5A2.5 2.5 0 0 1 20 10.5v3A2.5 2.5 0 0 1 17.5 16H16"
        stroke="currentColor"
        strokeWidth="1.8"
        strokeLinecap="round"
      />
      <path d="M9 12h6" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />
    </svg>
  );
}

export default function App() {
  const [lang, setLang] = useState<Lang>(() => loadLang());
  const [sessionId, setSessionId] = useState(newSessionId);
  const [suggestions, setSuggestions] = useState<Suggestion[]>([]);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [connected, setConnected] = useState(false);
  const [healthLabel, setHealthLabel] = useState(() => t(loadLang()).checking);
  const [error, setError] = useState("");
  const threadRef = useRef<HTMLDivElement>(null);
  const strings = t(lang);

  useEffect(() => {
    applyDocumentLang(lang);
    saveLang(lang);
  }, [lang]);

  useEffect(() => {
    let cancelled = false;
    setError("");
    fetchSuggestions(lang)
      .then((items) => {
        if (!cancelled) setSuggestions(items);
      })
      .catch(() => {
        if (!cancelled) setError(t(lang).suggestionsError);
      });
    fetchHealth(lang)
      .then((label) => {
        if (!cancelled) {
          setHealthLabel(label);
          setConnected(label === t(lang).connected);
        }
      })
      .catch(() => {
        if (!cancelled) {
          setHealthLabel(t(lang).offline);
          setConnected(false);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [lang]);

  useEffect(() => {
    threadRef.current?.scrollTo({ top: threadRef.current.scrollHeight, behavior: "smooth" });
  }, [messages, busy]);

  function changeLang(next: Lang) {
    if (next === lang) return;
    setLang(next);
  }

  function startNewChat() {
    setSessionId(newSessionId());
    setMessages([]);
    setDraft("");
    setError("");
    setBusy(false);
  }

  async function ask(text: string) {
    const message = text.trim();
    if (!message || busy) return;
    setError("");
    setDraft("");
    setMessages((current) => [...current, { id: crypto.randomUUID(), role: "user", text: message }]);
    setBusy(true);
    try {
      const response = await sendMessage(sessionId, message, lang);
      setMessages((current) => [
        ...current,
        { id: crypto.randomUUID(), role: "assistant", text: response.answer, response },
      ]);
    } catch (caught) {
      const detail = caught instanceof Error ? caught.message : strings.requestFailed;
      setError(detail);
    } finally {
      setBusy(false);
    }
  }

  const showWelcome = messages.length === 0;

  return (
    <div className="flex h-screen flex-col bg-mist">
      <header className="flex items-center justify-between gap-4 border-b border-line bg-white px-4 py-3 sm:px-6">
        <div className="flex min-w-0 items-center gap-3">
          <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-brand text-white shadow-soft">
            <BrandIcon className="h-5 w-5" />
          </div>
          <div className="min-w-0">
            <h1 className="truncate text-base font-semibold text-slate-900 sm:text-lg">{strings.title}</h1>
            <p className="mt-0.5 flex items-center gap-1.5 text-xs text-slate-500">
              <span
                className={`inline-block h-2 w-2 rounded-full ${connected ? "bg-emerald-500" : "bg-rose-500"}`}
              />
              {healthLabel}
            </p>
          </div>
        </div>

        <div className="flex shrink-0 items-center gap-2 sm:gap-3">
          <div className="flex rounded-full border border-line bg-mist p-0.5 text-xs font-semibold">
            <button
              type="button"
              onClick={() => changeLang("en")}
              className={`rounded-full px-3 py-1.5 transition ${
                lang === "en" ? "bg-white text-slate-900 shadow-sm" : "text-slate-500 hover:text-slate-800"
              }`}
            >
              {strings.langEn}
            </button>
            <button
              type="button"
              onClick={() => changeLang("ar")}
              className={`rounded-full px-3 py-1.5 transition ${
                lang === "ar" ? "bg-white text-slate-900 shadow-sm" : "text-slate-500 hover:text-slate-800"
              }`}
            >
              {strings.langAr}
            </button>
          </div>
          <button
            type="button"
            onClick={startNewChat}
            className="inline-flex items-center gap-2 rounded-full border border-line bg-white px-3 py-2 text-xs font-semibold text-slate-700 transition hover:border-brand hover:text-brand sm:px-4"
          >
            <svg className="h-4 w-4" viewBox="0 0 24 24" fill="none" aria-hidden="true">
              <path
                d="M12 5v14M5 12h14"
                stroke="currentColor"
                strokeWidth="1.8"
                strokeLinecap="round"
              />
              <path
                d="M20 12a8 8 0 1 1-3.2-6.4"
                stroke="currentColor"
                strokeWidth="1.8"
                strokeLinecap="round"
              />
            </svg>
            <span className="hidden sm:inline">{strings.newChat}</span>
          </button>
        </div>
      </header>

      <main ref={threadRef} className="mx-auto flex w-full max-w-4xl flex-1 flex-col gap-4 overflow-y-auto px-4 py-6">
        {showWelcome && (
          <section className="mx-auto my-auto w-full max-w-2xl pb-8 text-center">
            <div className="mx-auto mb-5 flex h-16 w-16 items-center justify-center rounded-2xl bg-brand-soft text-brand">
              <BrandIcon className="h-8 w-8 opacity-80" />
            </div>
            <h2 className="text-2xl font-semibold tracking-tight text-slate-900 sm:text-3xl">{strings.welcomeTitle}</h2>
            <p className="mx-auto mt-3 max-w-xl text-sm leading-6 text-slate-500">{strings.welcomeBody}</p>
            <div className="mt-8 grid gap-3 text-start sm:grid-cols-2 md:grid-cols-3">
              {suggestions.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => ask(item.query)}
                  className="flex items-center gap-3 rounded-2xl border border-line bg-white px-4 py-4 text-start shadow-soft transition hover:border-brand/40 hover:shadow"
                >
                  <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-brand-soft">
                    <SuggestionIcon id={item.id} />
                  </span>
                  <span className="text-sm font-medium leading-5 text-slate-800">{item.label}</span>
                </button>
              ))}
            </div>
          </section>
        )}

        {messages.map((message) => (
          <article
            key={message.id}
            className={message.role === "user" ? "ms-auto max-w-2xl" : "max-w-full"}
          >
            <div
              className={
                message.role === "user"
                  ? "rounded-2xl bg-brand px-4 py-3 text-sm text-white"
                  : "rounded-2xl border border-line bg-white px-4 py-3 text-sm leading-6 text-slate-800 shadow-soft"
              }
            >
              <p className="whitespace-pre-wrap">{message.text}</p>
              {message.response?.download_url && !hasPreviewRows(message.response.preview) && (
                <a
                  className="mt-3 inline-flex rounded-full bg-brand px-4 py-2 text-sm font-semibold text-white"
                  href={message.response.download_url}
                >
                  {strings.exportExcel}
                </a>
              )}
              {hasPreviewRows(message.response?.preview) && message.response?.preview && (
                <Preview
                  preview={message.response.preview}
                  downloadUrl={message.response.download_url}
                  lang={lang}
                />
              )}
            </div>
          </article>
        ))}
        {busy && <p className="text-sm text-slate-500">{strings.busy}</p>}
        {error && <p className="text-sm text-red-700">{error}</p>}
      </main>

      <form
        className="px-4 pb-4 pt-2"
        onSubmit={(event) => {
          event.preventDefault();
          void ask(draft);
        }}
      >
        <div className="mx-auto w-full max-w-4xl">
          <div className="flex items-center gap-2 rounded-full border border-line bg-white px-3 py-2 shadow-soft focus-within:border-brand/50 focus-within:ring-2 focus-within:ring-brand/20">
            <input
              value={draft}
              onChange={(event) => setDraft(event.target.value)}
              placeholder={strings.placeholder}
              className="min-w-0 flex-1 bg-transparent px-2 py-2 text-sm text-slate-800 outline-none placeholder:text-slate-400"
              aria-label={strings.ariaQuestion}
            />
            <button
              type="submit"
              disabled={busy || !draft.trim()}
              className="inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-brand text-white transition disabled:opacity-40"
              aria-label={strings.send}
            >
              <svg className="h-4 w-4" viewBox="0 0 24 24" fill="none" aria-hidden="true">
                <path d="M12 19V5M5 12l7-7 7 7" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
              </svg>
            </button>
          </div>
          <p className="mt-2 text-center text-[11px] text-slate-400">{strings.footer}</p>
        </div>
      </form>
    </div>
  );
}

function hasPreviewRows(preview: PreviewData | null | undefined): boolean {
  return Boolean(preview && preview.rows.length > 0);
}

const PAGE_SIZE = 10;
const CLEAR_REMARKS = new Set(["matched", "no issues", "successfully reconciled", "subtotal", "grand total"]);
const WIDE_TEXT_COLUMNS = new Set(["Description", "Channel", "Report Type"]);

function columnClass(column: string | undefined, header: boolean): string {
  const base = header ? "px-2 py-2 font-semibold" : "px-2 py-2 align-top text-slate-700";
  if (column === "Remark" || column === "Remarks") {
    return `w-72 min-w-72 whitespace-normal ${base}`;
  }
  if (column && WIDE_TEXT_COLUMNS.has(column)) {
    return `w-60 min-w-60 whitespace-normal ${base}`;
  }
  return `whitespace-nowrap ${base}`;
}

function visibleRemark(column: string, value: string): string {
  if ((column === "Remark" || column === "Remarks") && CLEAR_REMARKS.has(value.trim().toLowerCase())) {
    return "";
  }
  return value;
}

function Preview({
  preview,
  downloadUrl,
  lang,
}: {
  preview: NonNullable<ChatMessage["response"]>["preview"];
  downloadUrl?: string | null;
  lang: Lang;
}) {
  const strings = t(lang);
  const [page, setPage] = useState(1);
  const previewKey = preview
    ? `${preview.title}|${preview.rows.length}|${preview.rows[0]?.join("\u001f") ?? ""}`
    : "";

  useEffect(() => {
    setPage(1);
  }, [previewKey]);

  if (!preview || preview.rows.length === 0) return null;
  const totals = Object.entries(preview.totals);
  const totalRows = preview.rows.length;
  const pageCount = Math.max(1, Math.ceil(totalRows / PAGE_SIZE));
  const currentPage = Math.min(page, pageCount);
  const start = (currentPage - 1) * PAGE_SIZE;
  const visibleRows = preview.rows.slice(start, start + PAGE_SIZE);

  return (
    <div className="mt-4">
      <div className="flex items-start justify-between gap-3">
        <h3 className="text-sm font-semibold text-slate-900">{preview.title}</h3>
        {downloadUrl && (
          <a
            className="inline-flex shrink-0 rounded-full bg-brand px-4 py-2 text-sm font-semibold text-white"
            href={downloadUrl}
          >
            {strings.exportExcel}
          </a>
        )}
      </div>
      {totals.length > 0 && (
        <dl className="mt-2 grid grid-cols-2 gap-2 md:grid-cols-3">
          {totals.map(([key, value]) => (
            <div key={key} className="rounded-lg bg-mist px-3 py-2">
              <dt className="text-[11px] uppercase tracking-wide text-slate-500">{key.replaceAll("_", " ")}</dt>
              <dd className="text-sm font-semibold text-slate-900">{value}</dd>
            </div>
          ))}
        </dl>
      )}
      <div className="mt-3 overflow-x-auto">
        <table className="min-w-full border-collapse text-start text-xs">
          <thead>
            <tr className="bg-brand text-white">
              {preview.columns.map((column) => (
                <th key={column} className={columnClass(column, true)}>
                  {column}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {visibleRows.map((row, index) => (
              <tr key={`${row[0]}-${start + index}`} className={index % 2 ? "bg-mist" : "bg-white"}>
                {row.map((cell, cellIndex) => (
                  <td
                    key={`${start + index}-${cellIndex}`}
                    className={columnClass(preview.columns[cellIndex], false)}
                  >
                    {visibleRemark(preview.columns[cellIndex] ?? "", cell)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="mt-3 flex items-center justify-between gap-3 text-xs text-slate-600">
        <p>{formatPage(lang, currentPage, pageCount, totalRows)}</p>
        <div className="flex gap-2">
          <button
            type="button"
            disabled={currentPage <= 1}
            onClick={() => setPage(currentPage - 1)}
            className="rounded-full border border-line bg-white px-3 py-1 font-semibold text-slate-800 disabled:opacity-40"
          >
            {strings.previous}
          </button>
          <button
            type="button"
            disabled={currentPage >= pageCount}
            onClick={() => setPage(currentPage + 1)}
            className="rounded-full border border-line bg-white px-3 py-1 font-semibold text-slate-800 disabled:opacity-40"
          >
            {strings.next}
          </button>
        </div>
      </div>
    </div>
  );
}
