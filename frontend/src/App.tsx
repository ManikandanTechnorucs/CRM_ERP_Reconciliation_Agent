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
import { ReportSummary } from "./ReportSummary";
import logo from "./assets/logo.png";

// Set true to restore the AI response datatable.
const SHOW_PREVIEW_DATATABLE = false;

function newSessionId(): string {
  return `finance-${crypto.randomUUID()}`;
}

const DIAMOND_WIDTH = 16;
const DIAMOND_HEIGHT = 12;
const IMAGE_HEIGHT = (223 / 219) * DIAMOND_HEIGHT;
const IMAGE_LEFT = -(3 / 294) * DIAMOND_WIDTH;
const IMAGE_TOP = -(2 / 219) * DIAMOND_HEIGHT;

function AssistantAvatar() {
  return (
    <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-black">
      <span className="relative block overflow-hidden" style={{ width: DIAMOND_WIDTH, height: DIAMOND_HEIGHT }}>
        <img
          src={logo}
          alt=""
          className="absolute max-w-none invert"
          style={{
            height: IMAGE_HEIGHT,
            width: "auto",
            left: IMAGE_LEFT,
            top: IMAGE_TOP,
          }}
        />
      </span>
    </div>
  );
}

function SuggestionIcon({ id }: { id: string }) {
  const common = "h-5 w-5 text-ink";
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
          setConnected(label === t(lang).ready);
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
    <div className="flex h-screen flex-col bg-mist text-ink">
      <header className="h-[68px] shrink-0 bg-black">
        <div className="flex h-full items-center justify-between gap-2 px-3 sm:gap-3 sm:px-6">
          <div className="flex min-w-0 items-center gap-2 sm:gap-3">
            <div className="h-8 w-8 shrink-0 overflow-hidden sm:h-9 sm:w-auto">
              <img
                src={logo}
                alt=""
                className="h-8 w-auto max-w-none object-contain object-left invert sm:h-9"
              />
            </div>
            <div className="min-w-0">
              <h1 className="truncate text-sm font-semibold text-[#F5C400] sm:text-base">{strings.title}</h1>
              <p className="hidden truncate text-xs text-[#A3A3A3] sm:block">{strings.subtitle}</p>
            </div>
          </div>

          <div className="flex shrink-0 items-center gap-1.5 sm:gap-2">
            <span
              className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1.5 text-xs font-medium sm:px-3 ${
                connected
                  ? "border-white/10 bg-[#1A1A1A] text-white"
                  : "border-amber-500/30 bg-[#1A1A1A] text-amber-300"
              }`}
            >
              <span className={`h-1.5 w-1.5 rounded-full ${connected ? "bg-white" : "bg-amber-400"}`} />
              <span>{connected ? strings.ready : healthLabel}</span>
            </span>
            <button
              type="button"
              onClick={startNewChat}
              disabled={messages.length === 0}
              aria-label={strings.newChat}
              className="inline-flex items-center gap-1.5 rounded-full border border-white/10 bg-[#1A1A1A] px-2.5 py-1.5 text-xs font-medium text-white transition hover:border-white/25 hover:bg-[#242424] disabled:cursor-not-allowed disabled:opacity-45 sm:px-3"
            >
              <svg className="h-3.5 w-3.5 shrink-0" viewBox="0 0 24 24" fill="none" aria-hidden="true">
                <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
                <path d="M12 7v6M9 10h6" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />
              </svg>
              <span className="hidden sm:inline">{strings.newChat}</span>
            </button>
            <div role="group" aria-label="Language" className="inline-flex items-center gap-1 text-[11px] font-semibold">
              <button
                type="button"
                onClick={() => changeLang("en")}
                className={`rounded-full px-2 py-1.5 transition sm:px-2.5 ${
                  lang === "en"
                    ? "bg-[#F5C400] text-black"
                    : "border border-white/10 bg-[#1A1A1A] text-white hover:border-white/25"
                }`}
              >
                EN
              </button>
              <button
                type="button"
                onClick={() => changeLang("ar")}
                className={`rounded-full px-2 py-1.5 transition sm:px-2.5 ${
                  lang === "ar"
                    ? "bg-[#F5C400] text-black"
                    : "border border-white/10 bg-[#1A1A1A] text-white hover:border-white/25"
                }`}
              >
                AR
              </button>
            </div>
          </div>
        </div>
      </header>

      <main ref={threadRef} className="mx-auto flex w-full max-w-4xl flex-1 flex-col gap-4 overflow-y-auto px-4 py-6">
        {showWelcome && (
          <section className="mx-auto my-auto w-full max-w-2xl pb-8 text-center">
            <h2 className="text-2xl font-semibold tracking-tight sm:text-3xl">{strings.welcomeTitle}</h2>
            <p className="mx-auto mt-3 max-w-xl text-sm leading-6 text-ink/70">{strings.welcomeBody}</p>
            <div className="mt-8 grid gap-3 text-start sm:grid-cols-2 md:grid-cols-3">
              {suggestions.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => ask(item.query)}
                  className="flex items-center gap-3 rounded-2xl border border-line bg-paper px-4 py-4 text-start transition hover:border-ink"
                >
                  <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-sun">
                    <SuggestionIcon id={item.id} />
                  </span>
                  <span className="text-sm font-medium leading-5">{item.label}</span>
                </button>
              ))}
            </div>
          </section>
        )}

        {messages.map((message) =>
          message.role === "user" ? (
            <article key={message.id} className="flex justify-end">
              <div
                dir="auto"
                className="max-w-[80%] rounded-[28px] rounded-ee-none bg-[#F5C400] px-5 py-3 text-start text-sm font-normal leading-relaxed text-black"
              >
                <p className="whitespace-pre-wrap break-words">{message.text}</p>
              </div>
            </article>
          ) : (
            <article key={message.id} className="flex max-w-full items-start gap-3">
              <AssistantAvatar />
              <div className="min-w-0 max-w-[92%] flex-1 rounded-2xl rounded-ss-sm border border-line bg-paper px-4 py-3.5 text-start text-[15px] leading-[1.7] text-ink shadow-sm sm:max-w-[88%]">
                <p className="whitespace-pre-wrap">{message.text}</p>
                {message.response?.download_url && !hasPreviewRows(message.response.preview) && (
                  <a
                    className="mt-3 inline-flex rounded-full bg-ink px-4 py-2 text-sm font-semibold text-bureau"
                    href={message.response.download_url}
                  >
                    {strings.exportExcel}
                  </a>
                )}
                {hasPreviewRows(message.response?.preview) && message.response?.preview && (
                  SHOW_PREVIEW_DATATABLE ? (
                    <Preview
                      preview={message.response.preview}
                      downloadUrl={message.response.download_url}
                      lang={lang}
                    />
                  ) : (
                    <ReportSummary
                      preview={message.response.preview}
                      downloadUrl={message.response.download_url}
                      lang={lang}
                    />
                  )
                )}
              </div>
            </article>
          ),
        )}
        {busy && (
          <div className="flex items-start gap-3">
            <AssistantAvatar />
            <p className="rounded-2xl rounded-ss-sm border border-line bg-paper px-4 py-3 text-sm text-ink/70 shadow-sm">{strings.busy}</p>
          </div>
        )}
        {error && <p className="text-sm text-red-700">{error}</p>}
      </main>

      <form
        className="px-4 pb-3 pt-1"
        onSubmit={(event) => {
          event.preventDefault();
          void ask(draft);
        }}
      >
        <div className="mx-auto flex w-full max-w-4xl items-end gap-2 rounded-2xl border border-line bg-paper px-4 py-2.5 shadow-sm focus-within:border-ink">
          <input
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            placeholder={strings.placeholder}
            className="min-w-0 flex-1 bg-transparent py-1.5 text-sm text-ink outline-none placeholder:text-ink/40"
            aria-label={strings.ariaQuestion}
          />
          <button
            type="submit"
            disabled={busy || !draft.trim()}
            className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-black text-[#F5C400] transition hover:bg-[#1A1A1A] disabled:cursor-not-allowed disabled:bg-slate-200 disabled:text-slate-400"
            aria-label={strings.send}
          >
            <svg className="h-4 w-4" viewBox="0 0 24 24" fill="none" aria-hidden="true">
              <path d="M12 19V5M5 12l7-7 7 7" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
          </button>
        </div>
      </form>

      <footer className="flex items-center justify-between gap-3 bg-bureau px-4 py-2 text-[11px] font-medium text-ink sm:px-6">
        <span className="shrink-0">{strings.footerProduct}</span>
        <span className="min-w-0 truncate text-center">{strings.footer}</span>
        <span className="shrink-0">{strings.version}</span>
      </footer>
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
  const base = header ? "px-2 py-2 font-semibold" : "px-2 py-2 align-top text-ink";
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
        <h3 className="text-sm font-semibold text-ink">{preview.title}</h3>
        {downloadUrl && (
          <a
            className="inline-flex shrink-0 rounded-full bg-ink px-4 py-2 text-sm font-semibold text-bureau"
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
              <dt className="text-[11px] uppercase tracking-wide text-ink/50">{key.replaceAll("_", " ")}</dt>
              <dd className="text-sm font-semibold text-ink">{value}</dd>
            </div>
          ))}
        </dl>
      )}
      <div className="mt-3 overflow-x-auto">
        <table className="min-w-full border-collapse text-start text-xs">
          <thead>
            <tr className="bg-ink text-bureau">
              {preview.columns.map((column) => (
                <th key={column} className={columnClass(column, true)}>
                  {column}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {visibleRows.map((row, index) => (
              <tr key={`${row[0]}-${start + index}`} className={index % 2 ? "bg-mist" : "bg-paper"}>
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
        <div className="mt-3 flex items-center justify-between gap-3 text-xs text-ink/70">
        <p>{formatPage(lang, currentPage, pageCount, totalRows)}</p>
        <div className="flex gap-2">
          <button
            type="button"
            disabled={currentPage <= 1}
            onClick={() => setPage(currentPage - 1)}
            className="rounded-full border border-line bg-paper px-3 py-1 font-semibold text-ink disabled:opacity-40"
          >
            {strings.previous}
          </button>
          <button
            type="button"
            disabled={currentPage >= pageCount}
            onClick={() => setPage(currentPage + 1)}
            className="rounded-full border border-line bg-paper px-3 py-1 font-semibold text-ink disabled:opacity-40"
          >
            {strings.next}
          </button>
        </div>
      </div>
    </div>
  );
}
