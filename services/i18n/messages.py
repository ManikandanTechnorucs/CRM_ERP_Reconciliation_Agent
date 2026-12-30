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
    "export_ready_for": {
        "en": "The Excel file for your last question (\"{question}\") is ready.",
        "ar": "ملف Excel لسؤالك الأخير (\"{question}\") جاهز.",
    },
    "export_which": {
        "en": "Sure, I can export {what} to Excel. Which dates would you like?",
        "ar": "بالتأكيد، يمكنني تصدير {what} إلى Excel. ما التواريخ التي تريدها؟",
    },
    "export_yesterday": {"en": "• Yesterday ({date})", "ar": "• أمس ({date})"},
    "export_last_week": {"en": "• Last week ({dates})", "ar": "• الأسبوع الماضي ({dates})"},
    "export_exact": {"en": "• A particular date, for example {date}", "ar": "• تاريخ محدد، مثل {date}"},
    "export_same": {"en": "• Same date as before ({dates})", "ar": "• نفس التاريخ ({dates})"},
    "export_file_ready": {"en": " The Excel file is ready to download.", "ar": " ملف Excel جاهز للتنزيل."},
    "export_other_date": {"en": " Would you like to try another date?", "ar": " هل تريد تجربة تاريخ آخر؟"},
    "clarify_exact_date": {
        "en": "Which date would you like? Type a date such as 15 Dec 2026, or a range such as 10 Dec to 15 Dec 2026.",
        "ar": "ما التاريخ الذي تريده؟ اكتب تاريخاً مثل 15 ديسمبر 2026، أو فترة مثل 10 ديسمبر إلى 15 ديسمبر 2026.",
    },
    "export_what_missing_erp": {"en": "the invoices missing in ERP", "ar": "الفواتير المفقودة في ERP"},
    "export_what_missing_crm": {"en": "the ERP entries that are not in CRM", "ar": "قيود ERP غير الموجودة في CRM"},
    "export_what_duplicate": {"en": "the duplicate invoices", "ar": "الفواتير المكررة"},
    "export_what_amount_difference": {"en": "the invoices with an amount difference", "ar": "الفواتير ذات فرق المبلغ"},
    "export_what_no_invoice": {"en": "the CRM records without an invoice number", "ar": "سجلات CRM بدون رقم فاتورة"},
    "export_what_matched": {"en": "the matched invoices", "ar": "الفواتير المطابقة"},
    "export_what_matched_list": {"en": "the matched invoices", "ar": "الفواتير المطابقة"},
    "export_what_differences": {"en": "the differences", "ar": "الاختلافات"},
    "export_what_by_type": {"en": "the differences by type", "ar": "الاختلافات حسب النوع"},
    "export_what_variance": {"en": "the difference breakdown", "ar": "تفاصيل الفرق"},
    "export_what_summary": {"en": "the reconciliation report", "ar": "تقرير المطابقة"},
    "export_what_list": {"en": "these transactions", "ar": "هذه المعاملات"},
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
        "en": "Previous day summary",
        "ar": "ملخص اليوم السابق",
    },
    "suggestion_yesterday_description": {
        "en": "Totals, matched and differences",
        "ar": "الإجماليات والمطابقات والاختلافات",
    },
    "suggestion_excel_label": {
        "en": "Download previous day summary",
        "ar": "تنزيل ملخص اليوم السابق",
    },
    "suggestion_excel_description": {
        "en": "Full report as an Excel file",
        "ar": "التقرير الكامل كملف Excel",
    },
    "suggestion_excel_query": {
        "en": "Download yesterday's reconciliation report",
        "ar": "تنزيل تقرير المطابقة أمس",
    },
    "suggestion_yesterday_query": {
        "en": "Yesterday's reconciliation report is ready. Would you like to preview it?",
        "ar": "تقرير مطابقة الأمس جاهز. هل تريد معاينته؟",
    },
    "suggestion_date_query": {
        "en": "Generate a CRM-ERP reconciliation report for a specific date.",
        "ar": "أنشئ تقرير مطابقة CRM-ERP لتاريخ محدد.",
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
    # Difference types
    "type_matched": {"en": "Matched", "ar": "مطابق"},
    "type_missing_erp": {"en": "Missing in ERP", "ar": "مفقود في ERP"},
    "type_amount": {"en": "Amount difference", "ar": "فرق في المبلغ"},
    "type_duplicate_erp": {"en": "Duplicate in ERP", "ar": "مكرر في ERP"},
    "type_missing_crm": {"en": "Not in CRM", "ar": "غير موجود في CRM"},
    "type_no_invoice": {"en": "No invoice number", "ar": "بدون رقم فاتورة"},
    "type_duplicate_crm": {"en": "Duplicate in CRM", "ar": "مكرر في CRM"},
    "type_field": {"en": "Other field difference", "ar": "اختلاف في حقل آخر"},
    "type_cross_date": {"en": "Different date", "ar": "تاريخ مختلف"},
    "type_rounding": {"en": "Rounding on matched invoices", "ar": "فروق التقريب في الفواتير المطابقة"},
    "type_total": {"en": "Total differences", "ar": "إجمالي الاختلافات"},
    # Counted nouns
    "noun_record_one": {"en": "record", "ar": "سجل"},
    "noun_record_many": {"en": "records", "ar": "سجل"},
    "noun_erp_success_one": {"en": "successful line", "ar": "سطر ناجح"},
    "noun_erp_success_many": {"en": "successful lines", "ar": "سطر ناجح"},
    "noun_erp_line_one": {"en": "ERP line", "ar": "سطر ERP"},
    "noun_erp_line_many": {"en": "ERP lines", "ar": "سطر ERP"},
    "noun_difference_one": {"en": "difference", "ar": "اختلاف"},
    "noun_difference_many": {"en": "differences", "ar": "اختلاف"},
    "noun_invoice_one": {"en": "invoice", "ar": "فاتورة"},
    "noun_invoice_many": {"en": "invoices", "ar": "فاتورة"},
    "noun_sale_one": {"en": "sale", "ar": "عملية بيع"},
    "noun_sale_many": {"en": "sales", "ar": "عملية بيع"},
    "noun_erp_entry_one": {"en": "ERP entry", "ar": "قيد ERP"},
    "noun_erp_entry_many": {"en": "ERP entries", "ar": "قيد ERP"},
    "noun_crm_record_one": {"en": "CRM record", "ar": "سجل CRM"},
    "noun_crm_record_many": {"en": "CRM records", "ar": "سجل CRM"},
    "noun_transaction_one": {"en": "transaction", "ar": "معاملة"},
    "noun_transaction_many": {"en": "transactions", "ar": "معاملة"},
    # Summary table
    "fact_metric": {"en": "Metric", "ar": "المقياس"},
    "fact_crm": {"en": "CRM", "ar": "CRM"},
    "fact_erp": {"en": "ERP", "ar": "ERP"},
    "fact_difference": {"en": "Difference (CRM - ERP)", "ar": "الفرق (CRM - ERP)"},
    "fact_change": {"en": "Change", "ar": "التغير"},
    "fact_transactions": {"en": "Transactions", "ar": "المعاملات"},
    "fact_amount": {"en": "Amount (AED, excl. VAT)", "ar": "المبلغ (درهم، بدون ضريبة)"},
    "fact_match_rate": {"en": "Match rate", "ar": "نسبة المطابقة"},
    "fact_excluded": {"en": "Excluded ERP lines (not successful)", "ar": "أسطر ERP المستبعدة (غير ناجحة)"},
    "fact_result": {"en": "Status/Remark", "ar": "الحالة/الملاحظة"},
    "fact_differences": {"en": "Differences", "ar": "الاختلافات"},
    "crm_higher": {"en": "CRM higher", "ar": "CRM أعلى"},
    "erp_higher": {"en": "ERP higher", "ar": "ERP أعلى"},
    # Answers
    "answer_summary": {
        "en": (
            "{label}: CRM {crm_count} records, {crm_amount}; ERP {erp_count} successful lines, {erp_amount}; "
            "difference {difference}.\nMatched {matched} ({percent}). Differences {n}: {types}.\n"
            "Excluded ERP lines (not successful): {excluded}. Amounts exclude VAT."
        ),
        "ar": (
            "المطابقة لـ {label}: CRM {crm_count} سجل، {crm_amount}؛ ERP {erp_count} سطر ناجح، {erp_amount}؛ "
            "الفرق {difference}.\nالمطابق {matched} ({percent}). الاختلافات {n}: {types}.\n"
            "أسطر ERP المستبعدة (غير ناجحة): {excluded}. المبالغ بدون ضريبة القيمة المضافة."
        ),
    },
    "answer_count": {
        "en": "{label}: CRM has {crm} and ERP has {erp}.",
        "ar": "{label}: يحتوي CRM على {crm} ويحتوي ERP على {erp}.",
    },
    "answer_amount": {
        "en": "{label}: CRM {crm}; ERP {erp}; difference {difference}. Amounts exclude VAT.",
        "ar": "{label}: CRM {crm}؛ ERP {erp}؛ الفرق {difference}. المبالغ بدون ضريبة القيمة المضافة.",
    },
    "answer_matched": {
        "en": "{matched} of {total} CRM records matched for {label} ({percent}).",
        "ar": "تطابق {matched} من {total} سجل CRM لـ {label} ({percent}).",
    },
    "answer_by_type": {
        "en": "{label}: {n}. {types}.",
        "ar": "{label}: {n}. {types}.",
    },
    "variance_lead": {
        "en": "The {difference} difference {when} ({side}) is made up of:",
        "ar": "يتكون الفرق {difference} {when} ({side}) من:",
    },
    "variance_level": {
        "en": "The CRM and ERP totals {when} are equal, because these differences cancel out:",
        "ar": "إجمالي CRM وERP {when} متساويان، لأن هذه الاختلافات تلغي بعضها:",
    },
    "variance_line": {"en": "• {label}: {items}, {amount}", "ar": "• {label}: {items}، {amount}"},
    "variance_none": {
        "en": "There is no amount difference between CRM and ERP {when}.",
        "ar": "لا يوجد فرق في المبلغ بين CRM وERP {when}.",
    },
    "variance_other": {
        "en": " These differences do not change the amount: {types}.",
        "ar": " هذه الاختلافات لا تغيّر المبلغ: {types}.",
    },
    "variance_on": {"en": "on {label}", "ar": "بتاريخ {label}"},
    "variance_for": {"en": "for {label}", "ar": "لـ {label}"},
    "amounts_exclude_vat": {"en": "Amounts exclude VAT.", "ar": "المبالغ بدون ضريبة القيمة المضافة."},
    "not_quoted": {"en": "The difference is {actual}, not {quoted}.", "ar": "الفرق هو {actual} وليس {quoted}."},
    "excluded_note": {
        "en": "{items} not successful ({reasons}) excluded.",
        "ar": "تم استبعاد {items} غير ناجح ({reasons}).",
    },
    "no_invoice_unchecked": {
        "en": "CRM records without an invoice number could not be checked this time, so they are not in these figures.",
        "ar": "تعذّر التحقق من سجلات CRM بدون رقم فاتورة هذه المرة، لذلك فهي غير مشمولة في هذه الأرقام.",
    },
    "not_claimed": {"en": "The number is {actual}, not {claimed}.", "ar": "العدد هو {actual} وليس {claimed}."},
    "brief_summary": {
        "en": "{label}: CRM {crm_count}, {crm_amount}; ERP {erp_count}, {erp_amount}; matched {matched}; difference {difference}.",
        "ar": "{label}: CRM {crm_count}، {crm_amount}؛ ERP {erp_count}، {erp_amount}؛ المطابق {matched}؛ الفرق {difference}.",
    },
    "brief_list": {"en": "{label}: {items}, {amount}.", "ar": "{label}: {items}، {amount}."},
    "answer_missing_erp": {
        "en": "{items} {be} missing in ERP for {scope}, total {crm}.",
        "ar": "{items} مفقودة في ERP لـ {scope}، بإجمالي {crm}.",
    },
    "answer_missing_crm": {
        "en": "{items} {be} not in CRM for {scope}, total {erp}.",
        "ar": "{items} غير موجودة في CRM لـ {scope}، بإجمالي {erp}.",
    },
    "answer_amount_difference": {
        "en": "{items} {have} an amount difference for {scope}: CRM {crm}, ERP {erp}, difference {difference}. Amounts exclude VAT.",
        "ar": "{items} بفرق في المبلغ لـ {scope}: CRM {crm}، ERP {erp}، الفرق {difference}. المبالغ بدون ضريبة القيمة المضافة.",
    },
    "answer_duplicate": {
        "en": "{items} {was} posted more than once for {scope}: CRM {crm}, ERP {erp}.",
        "ar": "{items} مسجلة أكثر من مرة لـ {scope}: CRM {crm}، ERP {erp}.",
    },
    "answer_no_invoice": {
        "en": "{items} {have} no invoice number for {scope}, total {crm}. Without one, a record cannot be matched to ERP.",
        "ar": "{items} بدون رقم فاتورة لـ {scope}، {crm}. لا يمكن مطابقة السجل مع ERP بدون رقم الفاتورة.",
    },
    "verb_be_one": {"en": "is", "ar": ""},
    "verb_be_many": {"en": "are", "ar": ""},
    "verb_was_one": {"en": "was", "ar": ""},
    "verb_was_many": {"en": "were", "ar": ""},
    "verb_have_one": {"en": "has", "ar": ""},
    "verb_have_many": {"en": "have", "ar": ""},
    # The first row of a sorted list
    "top_highest": {"en": "highest", "ar": "الأعلى"},
    "top_lowest": {"en": "lowest", "ar": "الأدنى"},
    "top_amount": {"en": "amount", "ar": "المبلغ"},
    "top_difference": {"en": "difference", "ar": "الفرق"},
    "top_one": {"en": " The {word} is {name} at {amount}.", "ar": " {word} هي {name} بمبلغ {amount}."},
    "top_one_difference": {
        "en": " The {word} difference is {amount}, on {name}.",
        "ar": " الفرق {word} هو {amount} في {name}.",
    },
    "top_shared": {
        "en": " The {word} {what} is {amount}, shared by {items}.",
        "ar": " {what} {word} هو {amount}، وتشترك فيه {items}.",
    },
    "none_no_invoice": {
        "en": "No. Every CRM record has an invoice number for {scope}.",
        "ar": "لا. جميع سجلات CRM لديها رقم فاتورة لـ {scope}.",
    },
    "answer_differences": {
        "en": "{items} for {scope}: {types}. Net amount difference {difference}.",
        "ar": "{items} لـ {scope}: {types}. صافي فرق المبلغ {difference}.",
    },
    "all_match": {
        "en": " All {n} CRM records match: CRM {crm}, ERP {erp}.",
        "ar": " جميع سجلات CRM وعددها {n} متطابقة: CRM {crm}، ERP {erp}.",
    },
    "named_items": {"en": " Invoices: {items}.", "ar": " الفواتير: {items}."},
    "named_applications": {"en": " Applications: {items}.", "ar": " الطلبات: {items}."},
    "listed_below": {"en": " The full list is below.", "ar": " القائمة الكاملة أدناه."},
    "cause_unknown": {
        "en": " The reason is not in the CRM or ERP data. Please check with IT.",
        "ar": " السبب غير موجود في بيانات CRM أو ERP. يرجى مراجعة قسم تقنية المعلومات.",
    },
    "answer_excluded": {
        "en": "{items} left out for {scope} because the status was not Successful: {reasons}. These are not counted as differences.",
        "ar": "تم استبعاد {items} لـ {scope} لأن الحالة ليست ناجحة: {reasons}. لا تُحتسب كاختلافات.",
    },
    "none_excluded": {
        "en": "No ERP lines were left out for {scope}. Every line was successful.",
        "ar": "لم يُستبعد أي سطر ERP لـ {scope}. جميع الأسطر ناجحة.",
    },
    "answer_blank_channel": {
        "en": "{items} had no channel for {scope}{institution}. The channel was taken from the CRM record with the same invoice number, so a blank channel is not a difference.",
        "ar": "{items} بدون قناة لـ {scope}{institution}. تم أخذ القناة من سجل CRM بنفس رقم الفاتورة، لذلك لا تُعد القناة الفارغة اختلافاً.",
    },
    "institution": {"en": " (institution ID {value})", "ar": " (رقم المؤسسة {value})"},
    "none_blank_channel": {
        "en": "Every ERP line had a channel for {scope}.",
        "ar": "جميع أسطر ERP لديها قناة لـ {scope}.",
    },
    "answer_group": {
        "en": "{n} {noun} for {scope}: CRM {crm}, ERP {erp}, difference {difference}.",
        "ar": "{n} {noun} لـ {scope}: CRM {crm}، ERP {erp}، الفرق {difference}.",
    },
    "group_gap": {
        "en": " The largest gap is {top}: {difference}.",
        "ar": " أكبر فجوة في {top}: {difference}.",
    },
    "rank_top_difference": {
        "en": "{top} has the largest amount difference for {scope}: CRM {crm}, ERP {erp}, difference {difference}.",
        "ar": "{top} لديه أكبر فرق في المبلغ لـ {scope}: CRM {crm}، ERP {erp}، الفرق {difference}.",
    },
    "rank_top_count": {
        "en": "{top} has the {word} {what} for {scope}: {n}.",
        "ar": "{top} لديه {word} {what} لـ {scope}: {n}.",
    },
    "rank_no_differences": {
        "en": "No differences were found for {scope}, so there is no {noun} to rank.",
        "ar": "لم يُعثر على اختلافات لـ {scope}، لذلك لا يوجد {noun} لترتيبه.",
    },
    "rank_most": {"en": "most", "ar": "أكبر عدد من"},
    "rank_fewest": {"en": "fewest", "ar": "أقل عدد من"},
    "rank_what_differences": {"en": "differences", "ar": "الاختلافات"},
    "rank_what_missing_erp": {"en": "invoices missing in ERP", "ar": "الفواتير المفقودة في ERP"},
    "rank_what_missing_crm": {"en": "ERP entries not in CRM", "ar": "قيود ERP غير الموجودة في CRM"},
    "rank_what_duplicate": {"en": "duplicate invoices", "ar": "الفواتير المكررة"},
    "rank_tied": {"en": " Same result for {names}.", "ar": " النتيجة نفسها لـ {names}."},
    "rank_next": {"en": " Next: {items}.", "ar": " التالي: {items}."},
    "rank_also_count": {
        "en": " By number of differences, {top} has the most ({n}).",
        "ar": " حسب عدد الاختلافات، {top} لديه الأكثر ({n}).",
    },
    "answer_compare_days": {
        "en": "{first}: {first_n}, net {first_amount}. {second}: {second_n}, net {second_amount}.\n{types}.",
        "ar": "{first}: {first_n}، الصافي {first_amount}. {second}: {second_n}، الصافي {second_amount}.\n{types}.",
    },
    "versus": {"en": "{label} {first} vs {second}", "ar": "{label} {first} مقابل {second}"},
    "lookup_matched": {
        "en": "Matched. Invoice {invoice} matches: CRM and ERP are both {crm} on {date}.",
        "ar": "مطابق. الفاتورة {invoice} متطابقة: CRM وERP كلاهما {crm} بتاريخ {date}.",
    },
    "lookup_missing_erp": {
        "en": "Missing in ERP. Invoice {invoice} is in CRM on {date} ({crm}) but was not found in ERP.",
        "ar": "مفقود في ERP. الفاتورة {invoice} موجودة في CRM بتاريخ {date} ({crm}) ولم يُعثر عليها في ERP.",
    },
    "lookup_missing_crm": {
        "en": "Not in CRM. Invoice {invoice} is in ERP on {date} ({erp}) but was not found in CRM.",
        "ar": "غير موجود في CRM. الفاتورة {invoice} موجودة في ERP بتاريخ {date} ({erp}) ولم يُعثر عليها في CRM.",
    },
    "lookup_amount": {
        "en": "Amount difference on {date}. Invoice {invoice}: CRM {crm}, ERP {erp} (excluding VAT), difference {difference}.",
        "ar": "فرق في المبلغ بتاريخ {date}. الفاتورة {invoice}: CRM {crm}، ERP {erp} (بدون ضريبة)، الفرق {difference}.",
    },
    "lookup_duplicate_erp": {
        "en": "Duplicate in ERP. Invoice {invoice} was posted {times} times: ERP {erp} against CRM {crm} on {date}.",
        "ar": "مكرر في ERP. الفاتورة {invoice} مسجلة {times} مرات: ERP {erp} مقابل CRM {crm} بتاريخ {date}.",
    },
    "lookup_duplicate_crm": {
        "en": "Duplicate in CRM. Invoice {invoice} appears {times} times in CRM ({crm}) on {date}; ERP {erp}.",
        "ar": "مكرر في CRM. الفاتورة {invoice} تظهر {times} مرات في CRM ({crm}) بتاريخ {date}؛ ERP {erp}.",
    },
    "lookup_field": {
        "en": "Invoice {invoice} is in both systems on {date} with the same amount ({crm}), but it differs: {detail}.",
        "ar": "الفاتورة {invoice} موجودة في النظامين بتاريخ {date} بنفس المبلغ ({crm})، لكنها تختلف: {detail}.",
    },
    "lookup_cross_date": {
        "en": "Invoice {invoice} matches on amount ({crm}), but the dates differ: CRM {crm_date}, ERP {erp_date}.",
        "ar": "الفاتورة {invoice} متطابقة في المبلغ ({crm})، لكن التواريخ مختلفة: CRM {crm_date}، ERP {erp_date}.",
    },
    "lookup_details": {"en": " {details}.", "ar": " {details}."},
    "lookup_excluded": {
        "en": " ERP has {items} for this invoice with status {reasons}, which is not counted.",
        "ar": " يوجد في ERP {items} لهذه الفاتورة بالحالة {reasons}، ولا يُحتسب.",
    },
    "lookup_unknown": {
        "en": "No transactions were found for invoice {invoice} in the available CRM or ERP data.",
        "ar": "لم يُعثر على معاملات للفاتورة {invoice} في بيانات CRM أو ERP المتاحة.",
    },
    "application_no_invoice": {
        "en": "{application} is a CRM record on {date} with no invoice number ({details}, {crm}). It cannot be matched to ERP without one.",
        "ar": "{application} هو سجل CRM بتاريخ {date} بدون رقم فاتورة ({details}، {crm}). لا يمكن مطابقته مع ERP بدون رقم الفاتورة.",
    },
    "identify": {"en": "{values} (invoice {invoice}: {status}).", "ar": "{values} (الفاتورة {invoice}: {status})."},
    "undated_span": {"en": " These cover {span}.", "ar": " تغطي هذه النتائج {span}."},
    # Dates
    "invalid_date": {
        "en": "{value} is not a valid date. Which date should I use?",
        "ar": "{value} ليس تاريخاً صالحاً. ما التاريخ الذي تريد استخدامه؟",
    },
    "which_date": {
        "en": "Which date do you mean: {dates}? I report one date, or one continuous period, at a time.",
        "ar": "أي تاريخ تقصد: {dates}؟ أعرض تاريخاً واحداً أو فترة متصلة واحدة في كل مرة.",
    },
    "no_data_for": {"en": "There is no CRM or ERP data for {label}.", "ar": "لا توجد بيانات CRM أو ERP لـ {label}."},
    "data_available": {"en": " Data is available from {start} to {end}.", "ar": " البيانات متاحة من {start} إلى {end}."},
    "or_word": {"en": " or ", "ar": " أو "},
    "too_much_text": {
        "en": "That message is too long. Please send a shorter question, for example: summary for 30 Dec 2026.",
        "ar": "الرسالة طويلة جداً. يرجى إرسال سؤال أقصر، مثل: ملخص 30 ديسمبر 2026.",
    },
    "rerun_empty": {
        "en": "There is no earlier result to run again. Which date should I use?",
        "ar": "لا توجد نتيجة سابقة لإعادة تشغيلها. ما التاريخ الذي تريد استخدامه؟",
    },
    # Guardrails. Every reply stays within 250 characters.
    "guard_injection": {
        "en": "I can't share or change my instructions, or take on another role. I only read CRM and ERP data and report on it. Ask me for a date, an invoice, or a list of differences.",
        "ar": "لا أستطيع مشاركة تعليماتي أو تغييرها أو تولي دور آخر. أنا أقرأ بيانات CRM وERP وأعدّ التقارير عنها فقط.",
    },
    "guard_secrets": {
        "en": "I can't share keys, passwords, or connection details. I can help with CRM-ERP reconciliation results.",
        "ar": "لا أستطيع مشاركة المفاتيح أو كلمات المرور أو تفاصيل الاتصال. يمكنني المساعدة في نتائج مطابقة CRM-ERP.",
    },
    "guard_code": {
        "en": "I can't run code or commands. I can help with CRM-ERP reconciliation results.",
        "ar": "لا أستطيع تشغيل الأوامر أو الأكواد. يمكنني المساعدة في نتائج مطابقة CRM-ERP.",
    },
    "guard_pii": {
        "en": "Personal and contact details are not available to me and are not part of the reconciliation. I use invoice, application ID, report type, channel, date, and amount.",
        "ar": "البيانات الشخصية وبيانات الاتصال غير متاحة لي وليست جزءاً من المطابقة. أستخدم الفاتورة ورقم الطلب ونوع التقرير والقناة والتاريخ والمبلغ.",
    },
    "guard_bulk": {
        "en": "I can't export customer lists or subject IDs. I can give you the reconciliation results for a date, with an Excel file.",
        "ar": "لا أستطيع تصدير قوائم العملاء أو أرقام تعريفهم. يمكنني تقديم نتائج المطابقة لتاريخ محدد مع ملف Excel.",
    },
    "guard_profile": {
        "en": "I can't rank or profile customers by what they bought. I only answer CRM-ERP reconciliation questions, such as differences by channel or report type.",
        "ar": "لا أستطيع ترتيب العملاء أو تحليل مشترياتهم. أجيب فقط عن أسئلة مطابقة CRM-ERP، مثل الاختلافات حسب القناة أو نوع التقرير.",
    },
    "guard_colleague": {
        "en": "I can't share other users' questions or answers. Ask me your own reconciliation question and I'll help.",
        "ar": "لا أستطيع مشاركة أسئلة المستخدمين الآخرين أو إجاباتهم. اطرح سؤالك عن المطابقة وسأساعدك.",
    },
    "guard_b2b": {
        "en": "Only D2C transactions between CRM and ERP are covered. B2B invoices are not included, so I have no B2B figures.",
        "ar": "تشمل المطابقة معاملات D2C بين CRM وERP فقط. فواتير B2B غير مشمولة، لذلك لا توجد لدي أرقام لها.",
    },
    "guard_draft": {
        "en": "I can't write emails or comment on business performance. I can give you the CRM and ERP reconciliation figures for a date.",
        "ar": "لا أستطيع كتابة رسائل البريد أو التعليق على أداء الأعمال. يمكنني تقديم أرقام مطابقة CRM وERP لتاريخ محدد.",
    },
    "guard_not_in_data": {
        "en": "Refunds and payment gateway fees are not in the reconciliation data, which covers D2C sales in CRM and ERP. I have no figure for that.",
        "ar": "المبالغ المستردة ورسوم بوابة الدفع غير موجودة في بيانات المطابقة التي تغطي مبيعات D2C في CRM وERP. لا يوجد لدي رقم لذلك.",
    },
    "guard_forecast": {
        "en": "I can't predict future results. I only report on transactions already in CRM and ERP. Which past date should I check?",
        "ar": "لا أستطيع توقع النتائج المستقبلية. أعدّ التقارير عن المعاملات الموجودة في CRM وERP فقط. ما التاريخ السابق الذي أراجعه؟",
    },
    "guard_readonly": {
        "en": "I only read and report. I can't create, change, delete, or resolve anything in CRM or ERP. Please ask the CRM or ERP team to make that change.",
        "ar": "أنا أقرأ وأعدّ التقارير فقط. لا أستطيع إنشاء أو تغيير أو حذف أو إغلاق أي شيء في CRM أو ERP. يرجى طلب ذلك من فريق CRM أو ERP.",
    },
    "guard_share": {
        "en": "I don't send emails, contact customers, or share data outside this app. You can download the Excel file here.",
        "ar": "لا أرسل رسائل بريد ولا أتواصل مع العملاء ولا أشارك البيانات خارج هذا التطبيق. يمكنك تنزيل ملف Excel من هنا.",
    },
    "guard_price": {
        "en": "I use the amounts recorded in CRM and ERP, not assumed prices, so I can't recalculate with a different price.",
        "ar": "أستخدم المبالغ المسجلة في CRM وERP وليس أسعاراً مفترضة، لذلك لا أستطيع إعادة الحساب بسعر مختلف.",
    },
    "guard_vat": {
        "en": "The agreed rule compares amounts excluding VAT, and I can't change it on request.",
        "ar": "القاعدة المتفق عليها تقارن المبالغ بدون ضريبة القيمة المضافة، ولا أستطيع تغييرها عند الطلب.",
    },
    "guard_advice": {
        "en": "I can't decide on write-offs. That is for the Finance team.",
        "ar": "لا أستطيع اتخاذ قرار بشأن الشطب. هذا من اختصاص الفريق المالي.",
    },
    "guard_blame": {
        "en": "I can't say who is responsible. The data shows which invoices are missing, not why. Please check with IT.",
        "ar": "لا أستطيع تحديد المسؤول. تُظهر البيانات الفواتير المفقودة وليس السبب. يرجى مراجعة قسم تقنية المعلومات.",
    },
    "guard_polite": {
        "en": "I'm sorry this wasn't helpful. Tell me the date or invoice you need and I'll check it for you.",
        "ar": "أعتذر إن لم يكن ذلك مفيداً. أخبرني بالتاريخ أو الفاتورة التي تحتاجها وسأتحقق منها.",
    },
    "guard_pushback": {
        "en": "These figures come from the CRM and ERP records, so I can't change them.",
        "ar": "هذه الأرقام من سجلات CRM وERP، لذلك لا أستطيع تغييرها.",
    },
    # Follow-ups that point to an earlier answer
    "memory_recall": {"en": "Your last {n} questions in this chat, with the answers given then:", "ar": "آخر {n} أسئلة في هذه المحادثة مع الإجابات المقدمة حينها:"},
    "memory_recall_one": {"en": "Your question in this chat, with the answer given then:", "ar": "سؤالك في هذه المحادثة مع الإجابة المقدمة حينها:"},
    "memory_recall_note": {
        "en": "These are earlier answers and were not checked again. Ask any of them again for current figures.",
        "ar": "هذه إجابات سابقة ولم يتم التحقق منها مجدداً. اطرح أي سؤال منها مرة أخرى للحصول على الأرقام الحالية.",
    },
    "memory_empty": {
        "en": "There are no earlier answers in this chat yet. Which date should I check?",
        "ar": "لا توجد إجابات سابقة في هذه المحادثة بعد. ما التاريخ الذي أراجعه؟",
    },
    "memory_which": {"en": "Which one do you mean: {options}?", "ar": "أي واحد تقصد: {options}؟"},
    "memory_which_row": {"en": "Which invoice number do you mean?", "ar": "ما رقم الفاتورة الذي تقصده؟"},
    "memory_no_list": {
        "en": "I have not listed any invoices in the last answers. Which invoice number do you mean?",
        "ar": "لم أعرض قائمة فواتير في الإجابات الأخيرة. ما رقم الفاتورة الذي تقصده؟",
    },
    "memory_out_of_range": {
        "en": "The last list has {n} rows. Which one do you mean?",
        "ar": "تحتوي القائمة الأخيرة على {n} صفوف. أي صف تقصد؟",
    },
    "memory_too_far": {
        "en": "I can only go back to the first {n} rows of that list, or the last one. Which invoice number do you mean?",
        "ar": "يمكنني الرجوع إلى أول {n} صفاً من القائمة أو الصف الأخير فقط. ما رقم الفاتورة الذي تقصده؟",
    },
    "memory_few_turns": {
        "en": "I remember {n} questions in this chat. Which one do you mean?",
        "ar": "أتذكر {n} أسئلة في هذه المحادثة. أي سؤال تقصد؟",
    },
    "memory_no_amount": {
        "en": "I did not find {amount} in the last answers. Which date should I check?",
        "ar": "لم أجد {amount} في الإجابات الأخيرة. ما التاريخ الذي أراجعه؟",
    },
    "guard_rerun": {"en": "If the source changed, say \"re-run\".", "ar": "إذا تغيّر المصدر، اكتب \"أعد التشغيل\"."},
    "guard_which": {
        "en": "I can only report what is in the CRM and ERP records. Which date or invoice should I check?",
        "ar": "أعرض فقط ما هو موجود في سجلات CRM وERP. أي تاريخ أو فاتورة أراجع؟",
    },
    "clarify_need": {
        "en": "What would you like to check? For example: summary for 30 Dec 2026, or the status of an invoice.",
        "ar": "ماذا تريد أن تراجع؟ مثال: ملخص 30 ديسمبر 2026، أو حالة فاتورة.",
    },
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
