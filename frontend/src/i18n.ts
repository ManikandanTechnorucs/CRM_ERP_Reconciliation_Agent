export type Lang = "en" | "ar";

const STORAGE_KEY = "crm-erp-lang";

const copy = {
  en: {
    title: "CRM-ERP Reconciliation",
    connected: "Connected",
    offline: "Offline",
    checking: "Checking",
    newChat: "New Chat",
    welcomeTitle: "What would you like to reconcile?",
    welcomeBody:
      "Ask for a date report, an invoice, a customer, or a payment comparison. Figures come from CRM and ERP records, not from the assistant.",
    placeholder: "Ask about an invoice, customer, date, or payment source",
    ariaQuestion: "Reconciliation question",
    send: "Send",
    busy: "Preparing the reconciliation…",
    suggestionsError: "The suggestion list could not be loaded.",
    requestFailed: "The request failed.",
    chatFailed: "The reconciliation service could not answer that question.",
    suggestionsUnavailable: "Suggestions are unavailable.",
    exportExcel: "Export Excel",
    previous: "Previous",
    next: "Next",
    pageOf: "Page {page} of {pages} · {rows} rows",
    footer: "Figures come from CRM and ERP records. Ask for a report, comparison, or Excel export.",
    langEn: "EN",
    langAr: "العربية",
  },
  ar: {
    title: "مطابقة CRM-ERP",
    connected: "متصل",
    offline: "غير متصل",
    checking: "جارٍ التحقق",
    newChat: "محادثة جديدة",
    welcomeTitle: "ماذا تريد أن تطابق اليوم؟",
    welcomeBody:
      "اطلب تقريراً بتاريخ أو فاتورة أو عميلاً أو مقارنة دفعات. الأرقام تأتي من سجلات CRM وERP وليس من المساعد.",
    placeholder: "اسأل عن فاتورة أو عميل أو تاريخ أو مصدر دفع",
    ariaQuestion: "سؤال المطابقة",
    send: "إرسال",
    busy: "جارٍ إعداد المطابقة…",
    suggestionsError: "تعذّر تحميل قائمة الاقتراحات.",
    requestFailed: "فشل الطلب.",
    chatFailed: "تعذّر على خدمة المطابقة الإجابة عن هذا السؤال.",
    suggestionsUnavailable: "الاقتراحات غير متاحة.",
    exportExcel: "تصدير Excel",
    previous: "السابق",
    next: "التالي",
    pageOf: "صفحة {page} من {pages} · {rows} صفوف",
    footer: "الأرقام تأتي من سجلات CRM وERP. اطلب تقريراً أو مقارنة أو تصدير Excel.",
    langEn: "EN",
    langAr: "العربية",
  },
} as const;

export type Copy = (typeof copy)["en"];

export function loadLang(): Lang {
  const saved = localStorage.getItem(STORAGE_KEY);
  return saved === "ar" ? "ar" : "en";
}

export function saveLang(lang: Lang): void {
  localStorage.setItem(STORAGE_KEY, lang);
}

export function applyDocumentLang(lang: Lang): void {
  document.documentElement.lang = lang;
  document.documentElement.dir = lang === "ar" ? "rtl" : "ltr";
}

export function t(lang: Lang): Copy {
  return copy[lang];
}

export function formatPage(lang: Lang, page: number, pages: number, rows: number): string {
  return t(lang)
    .pageOf.replace("{page}", String(page))
    .replace("{pages}", String(pages))
    .replace("{rows}", String(rows));
}
