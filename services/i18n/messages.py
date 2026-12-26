"""English / Arabic message catalog for agent replies and suggestions."""

from __future__ import annotations

from typing import Literal

Lang = Literal["en", "ar"]

MESSAGES: dict[str, dict[Lang, str]] = {
    "greeting": {
        "en": (
            "Hello. I can prepare CRM-ERP reconciliation reports and compare transactions by invoice, "
            "customer, date, channel, or payment details."
        ),
        "ar": (
            "مرحباً. يمكنني إعداد تقارير مطابقة CRM-ERP ومقارنة المعاملات حسب الفاتورة أو العميل أو التاريخ "
            "أو القناة أو تفاصيل الدفع."
        ),
    },
    "out_of_scope": {
        "en": (
            "I can help with CRM-ERP reconciliation, transaction comparisons, invoice and customer analysis, "
            "and Excel reports. I can't help with topics outside that."
        ),
        "ar": (
            "يمكنني المساعدة في مطابقة CRM-ERP ومقارنة المعاملات وتحليل الفواتير والعملاء وتقارير Excel. "
            "لا أستطيع المساعدة في مواضيع خارج هذا النطاق."
        ),
    },
    "clarify_date": {
        "en": "Which date should I use? For example, 15 November 2026.",
        "ar": "ما التاريخ الذي تريد استخدامه؟ على سبيل المثال، 15 نوفمبر 2026.",
    },
    "clarify_filters": {
        "en": (
            "What should I compare? Give an invoice number, customer, payment source, channel, "
            "report type, location, or another transaction field."
        ),
        "ar": (
            "ماذا تريد أن أقارن؟ قدّم رقم فاتورة أو عميلاً أو مصدر دفع أو قناة أو نوع تقرير أو موقعاً "
            "أو حقلاً آخر من المعاملة."
        ),
    },
    "clarify_context": {
        "en": "Which customer, invoice, or date should I use?",
        "ar": "أي عميل أو فاتورة أو تاريخ يجب أن أستخدم؟",
    },
    "unavailable": {
        "en": "I could not read the CRM or ERP transactions for that request. Please try again.",
        "ar": "تعذّر قراءة معاملات CRM أو ERP لهذا الطلب. يرجى المحاولة مرة أخرى.",
    },
    "too_long": {
        "en": "That range is longer than 62 days. Ask for a single month or a shorter period.",
        "ar": "هذه الفترة أطول من 62 يوماً. اطلب شهراً واحداً أو فترة أقصر.",
    },
    "export_empty": {
        "en": "There are no results to export yet. Ask for the transactions first.",
        "ar": "لا توجد نتائج للتصدير بعد. اطلب المعاملات أولاً.",
    },
    "export_ready": {
        "en": "The Excel file for these results is ready.",
        "ar": "ملف Excel لهذه النتائج جاهز.",
    },
    "no_records_for": {
        "en": "No CRM or ERP records were found for {label}.",
        "ar": "لم يُعثر على سجلات CRM أو ERP لـ {label}.",
    },
    "recon_for": {
        "en": (
            "Reconciliation for {label}. "
            "CRM enquiries {crm_enquiries}, amount {crm_amount}. "
            "ERP enquiries {erp_enquiries}, amount {erp_amount}. "
            "Enquiry variance {enquiry_variance}. "
            "Amount variance {amount_variance}."
        ),
        "ar": (
            "المطابقة لـ {label}. "
            "استفسارات CRM {crm_enquiries}، المبلغ {crm_amount}. "
            "استفسارات ERP {erp_enquiries}، المبلغ {erp_amount}. "
            "فرق العدد {enquiry_variance}. "
            "فرق المبلغ {amount_variance}."
        ),
    },
    "note_cross": {
        "en": "{n} cross-date match(es)",
        "ar": "{n} مطابقة عبر التواريخ",
    },
    "note_missing_erp": {
        "en": "{n} missing in ERP",
        "ar": "{n} مفقود في ERP",
    },
    "note_missing_crm": {
        "en": "{n} missing in CRM",
        "ar": "{n} مفقود في CRM",
    },
    "note_mismatch": {
        "en": "{n} field mismatch(es)",
        "ar": "{n} اختلاف في الحقول",
    },
    "note_duplicate": {
        "en": "{n} duplicate row(s)",
        "ar": "{n} صف مكرر",
    },
    "note_differ": {
        "en": "{n} differ",
        "ar": "{n} تختلف",
    },
    "note_cross_short": {
        "en": "{n} cross-date",
        "ar": "{n} عبر التواريخ",
    },
    "no_tx_for": {
        "en": "No transactions were found for {scope}.",
        "ar": "لم يُعثر على معاملات لـ {scope}.",
    },
    "no_missing_erp": {
        "en": "No. Nothing is missing in ERP for {scope}.",
        "ar": "لا. لا يوجد شيء مفقود في ERP لـ {scope}.",
    },
    "no_missing_crm": {
        "en": "No. Nothing is missing in CRM for {scope}.",
        "ar": "لا. لا يوجد شيء مفقود في CRM لـ {scope}.",
    },
    "no_duplicates": {
        "en": "No duplicate invoices were found for {scope}.",
        "ar": "لم يُعثر على فواتير مكررة لـ {scope}.",
    },
    "no_unsuccessful": {
        "en": "No unsuccessful ERP transactions were found for {scope}.",
        "ar": "لم يُعثر على معاملات ERP غير ناجحة لـ {scope}.",
    },
    "no_differences": {
        "en": "No differences were found for {scope}.",
        "ar": "لم يُعثر على اختلافات لـ {scope}.",
    },
    "no_amount_variance": {
        "en": "No paired amount variance transactions were found for {scope}.",
        "ar": "لم يُعثر على معاملات فروقات مبلغ مقترنة لـ {scope}.",
    },
    "amount_variance_answer": {
        "en": (
            "For {scope}, {n} paired transactions have CRM and ERP amount differences. "
            "CRM amount {crm_amount}, ERP amount {erp_amount}, amount variance {amount_variance}."
        ),
        "ar": (
            "لـ {scope}، لدى {n} معاملة مقترنة فروقات بين مبلغي CRM وERP. "
            "مبلغ CRM {crm_amount}، مبلغ ERP {erp_amount}، فرق المبلغ {amount_variance}."
        ),
    },
    "crm_only_answer": {
        "en": "For {scope}, {n} CRM-only transactions totalling {crm_amount} are missing in ERP.",
        "ar": "لـ {scope}، هناك {n} معاملة CRM فقط بإجمالي {crm_amount} ومفقودة في ERP.",
    },
    "erp_only_answer": {
        "en": "For {scope}, {n} ERP-only transactions totalling {erp_amount} are missing in CRM.",
        "ar": "لـ {scope}، هناك {n} معاملة ERP فقط بإجمالي {erp_amount} ومفقودة في CRM.",
    },
    "duplicate_answer": {
        "en": "For {scope}, {n} duplicate transactions were found. CRM amount {crm_amount}, ERP amount {erp_amount}.",
        "ar": "لـ {scope}، تم العثور على {n} معاملة مكررة. مبلغ CRM {crm_amount}، مبلغ ERP {erp_amount}.",
    },
    "field_difference_answer": {
        "en": (
            "For {scope}, {n} transactions differ on {names}. "
            "CRM amount {crm_amount}, ERP amount {erp_amount}, amount variance {amount_variance}."
        ),
        "ar": (
            "لـ {scope}، تختلف {n} معاملات في {names}. "
            "مبلغ CRM {crm_amount}، مبلغ ERP {erp_amount}، فرق المبلغ {amount_variance}."
        ),
    },
    "invoice_samples": {
        "en": " Invoices: {invoices}.",
        "ar": " الفواتير: {invoices}.",
    },
    "list_totals": {
        "en": (
            "For {scope}, there are {crm_enquiries} CRM transactions totalling {crm_amount} "
            "and {erp_enquiries} ERP transactions totalling {erp_amount}."
        ),
        "ar": (
            "لـ {scope}، هناك {crm_enquiries} معاملة CRM بإجمالي {crm_amount} "
            "و{erp_enquiries} معاملة ERP بإجمالي {erp_amount}."
        ),
    },
    "invoices_count": {
        "en": " {n} invoices.",
        "ar": " {n} فواتير.",
    },
    "channels_list": {
        "en": " Channels: {channels}.",
        "ar": " القنوات: {channels}.",
    },
    "compare_totals": {
        "en": (
            "Comparison for {scope}: {crm_enquiries} CRM transactions totalling {crm_amount}, "
            "{erp_enquiries} ERP transactions totalling {erp_amount}. "
            "Amount difference {amount_variance}."
        ),
        "ar": (
            "مقارنة لـ {scope}: {crm_enquiries} معاملة CRM بإجمالي {crm_amount}، "
            "{erp_enquiries} معاملة ERP بإجمالي {erp_amount}. "
            "فرق المبلغ {amount_variance}."
        ),
    },
    "differ_on_fields": {
        "en": " {differed} of {total} transactions differ on {names}.",
        "ar": " {differed} من {total} معاملات تختلف في {names}.",
    },
    "fields_agree": {
        "en": " The compared fields agree.",
        "ar": " الحقول المقارنة متطابقة.",
    },
    "invoice_missing_erp": {
        "en": "Invoice {invoice} is in CRM and missing in ERP. The CRM total is {amount}.",
        "ar": "الفاتورة {invoice} موجودة في CRM ومفقودة في ERP. إجمالي CRM هو {amount}.",
    },
    "invoice_missing_crm": {
        "en": "Invoice {invoice} is in ERP and missing in CRM. The ERP total is {amount}.",
        "ar": "الفاتورة {invoice} موجودة في ERP ومفقودة في CRM. إجمالي ERP هو {amount}.",
    },
    "field_side": {
        "en": "{label} is {left} in CRM and {right} in ERP",
        "ar": "{label} هو {left} في CRM و{right} في ERP",
    },
    "dates_differ": {
        "en": "the dates differ ({crm_date} and {erp_date})",
        "ar": "التواريخ تختلف ({crm_date} و{erp_date})",
    },
    "invoice_duplicated": {
        "en": "Invoice {invoice} is duplicated. {remark}.",
        "ar": "الفاتورة {invoice} مكررة. {remark}.",
    },
    "invoice_matches": {
        "en": "Invoice {invoice} matches. The total is {total} on both sides.",
        "ar": "الفاتورة {invoice} متطابقة. الإجمالي {total} على الجانبين.",
    },
    "customer_suffix": {
        "en": " Customer {customer}.",
        "ar": " العميل {customer}.",
    },
    "invoice_differs": {
        "en": "Invoice {invoice} differs. {detail}.",
        "ar": "الفاتورة {invoice} تختلف. {detail}.",
    },
    "explain_lead": {
        "en": "For {scope}, {n} transactions need attention.",
        "ar": "لـ {scope}، تحتاج {n} معاملات إلى الانتباه.",
    },
    "another_listed": {
        "en": " Another {n} are listed in the table.",
        "ar": " و{n} أخرى مدرجة في الجدول.",
    },
    "rank_amount": {
        "en": "{top} had the highest transaction amount for {scope}, with CRM amount {crm_amount} and ERP amount {erp_amount}.",
        "ar": "{top} لديه أعلى مبلغ معاملات لـ {scope}، بمبلغ CRM {crm_amount} ومبلغ ERP {erp_amount}.",
    },
    "rank_diff": {
        "en": "{top} had the most reconciliation differences for {scope}, with {n} differences.",
        "ar": "{top} لديه أكبر عدد من اختلافات المطابقة لـ {scope}، بـ {n} اختلافات.",
    },
    "rank_count": {
        "en": (
            "{top} had the highest number of transactions for {scope}, "
            "with {crm_count} CRM transactions and {erp_count} ERP transactions."
        ),
        "ar": (
            "{top} لديه أكبر عدد من المعاملات لـ {scope}، "
            "بـ {crm_count} معاملة CRM و{erp_count} معاملة ERP."
        ),
    },
    "rank_listed": {
        "en": " {n} {noun} are listed below.",
        "ar": " {n} {noun} مدرجة أدناه.",
    },
    "blank": {
        "en": "blank",
        "ar": "فارغ",
    },
    "these_invoices": {
        "en": "these invoices",
        "ar": "هذه الفواتير",
    },
    "selected_period": {
        "en": "the selected period",
        "ar": "الفترة المحددة",
    },
    "invoice_prefix": {
        "en": "invoice {invoices}",
        "ar": "الفاتورة {invoices}",
    },
    "scope_op": {
        "en": "{label} {op} {value}",
        "ar": "{label} {op} {value}",
    },
    "suggestion_yesterday_label": {
        "en": "Yesterday's report",
        "ar": "تقرير الأمس",
    },
    "suggestion_yesterday_query": {
        "en": "Yesterday's reconciliation report is ready. Would you like to preview it?",
        "ar": "تقرير مطابقة الأمس جاهز. هل تريد معاينته؟",
    },
    "suggestion_date_label": {
        "en": "Custom date report",
        "ar": "تقرير بتاريخ مخصص",
    },
    "suggestion_date_query": {
        "en": "Generate a CRM-ERP reconciliation report for a specific date.",
        "ar": "أنشئ تقرير مطابقة CRM-ERP لتاريخ محدد.",
    },
    "suggestion_compare_label": {
        "en": "Custom comparison",
        "ar": "مقارنة مخصصة",
    },
    "suggestion_compare_query": {
        "en": "Compare CRM and ERP records using specific fields, invoice numbers, customers, or payment details.",
        "ar": "قارن سجلات CRM وERP باستخدام حقول محددة أو أرقام فواتير أو عملاء أو تفاصيل الدفع.",
    },
    "group_channel": {"en": "channel", "ar": "قناة"},
    "group_channels": {"en": "channels", "ar": "قنوات"},
    "group_date": {"en": "date", "ar": "تاريخ"},
    "group_dates": {"en": "dates", "ar": "تواريخ"},
    "group_customer": {"en": "customer", "ar": "عميل"},
    "group_customers": {"en": "customers", "ar": "عملاء"},
    "group_report_type": {"en": "report type", "ar": "نوع تقرير"},
    "group_report_types": {"en": "report types", "ar": "أنواع تقارير"},
    "group_payment_source": {"en": "payment source", "ar": "مصدر دفع"},
    "group_payment_sources": {"en": "payment sources", "ar": "مصادر دفع"},
}


def normalize_lang(value: str | None) -> Lang:
    return "ar" if (value or "").strip().lower() in {"ar", "arabic", "العربية"} else "en"


def t(key: str, lang: str | None = "en", **kwargs: object) -> str:
    code = normalize_lang(lang)
    template = MESSAGES.get(key, {}).get(code) or MESSAGES.get(key, {}).get("en") or key
    if kwargs:
        try:
            return template.format(**kwargs)
        except (KeyError, ValueError):
            return template
    return template
