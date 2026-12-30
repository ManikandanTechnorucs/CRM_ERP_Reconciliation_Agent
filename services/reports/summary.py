"""Group matched lines into the default reconciliation summary."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from services.reconciliation.compare import field_labels, join_field_names
from services.reconciliation.models import Contribution

SUMMARY_HEADERS: tuple[str, ...] = (
    "Date",
    "Description",
    "Channel",
    "No. of Enquiries (A)",
    "Amount (AED) (B)",
    "No. of Enquiries (C)",
    "Amount (AED) (D)",
    "No. of Enquiries (E = A-C)",
    "Amount (AED) (F = B-D)",
    "Remarks",
)

_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def format_money(value: Decimal) -> str:
    quantized = value.quantize(Decimal("0.01"))
    return f"{quantized:,.2f}"


def format_count(value: int) -> str:
    return f"{value:,}"


def format_report_date(value: date) -> str:
    return f"{value.day:02d}/{_MONTHS[value.month - 1]}/{value.year}"


def format_variance_count(value: int) -> str:
    if value == 0:
        return "-"
    return format_count(value)


def format_variance_money(value: Decimal) -> str:
    if value == 0:
        return "-"
    return format_money(value)


@dataclass
class SummaryLine:
    kind: str
    date_label: str
    description: str
    channel: str
    crm_count: int
    crm_amount: Decimal
    erp_count: int
    erp_amount: Decimal
    remark: str
    sort_date: date | None = None

    @property
    def enquiry_variance(self) -> int:
        return self.crm_count - self.erp_count

    @property
    def amount_variance(self) -> Decimal:
        return (self.crm_amount - self.erp_amount).quantize(Decimal("0.01"))

    def as_row(self) -> list[str]:
        return [
            self.date_label,
            self.description,
            self.channel,
            format_count(self.crm_count),
            format_money(self.crm_amount),
            format_count(self.erp_count),
            format_money(self.erp_amount),
            format_variance_count(self.enquiry_variance),
            format_variance_money(self.amount_variance),
            self.remark,
        ]


@dataclass
class SummaryReport:
    title: str
    lines: list[SummaryLine] = field(default_factory=list)

    @property
    def grand(self) -> SummaryLine | None:
        for line in self.lines:
            if line.kind == "grand":
                return line
        return None

    def preview_rows(self, limit: int = 50) -> tuple[list[list[str]], bool]:
        rows = [line.as_row() for line in self.lines]
        if len(rows) <= limit:
            return rows, False
        return rows[:limit], True


def _blank_bucket() -> dict[str, object]:
    return {
        "crm_count": 0,
        "crm_amount": Decimal("0.00"),
        "erp_count": 0,
        "erp_amount": Decimal("0.00"),
        "items": [],
        "description": "",
        "channel": "",
        "sort_date": None,
    }


def group_remark(items: list[Contribution]) -> str:
    """One phrase for every distinct issue in the group. Clean groups stay blank."""
    labels: set[str] = set()
    missing_erp = False
    missing_crm = False
    duplicate = False
    cross_date = False
    no_invoice = False
    for item in items:
        labels.update(field_labels(item.differences))
        if item.status == "missing_in_erp":
            missing_erp = True
        elif item.status == "missing_in_crm":
            missing_crm = True
        elif item.status == "duplicate":
            duplicate = True
        elif item.status == "no_invoice":
            no_invoice = True
        if item.day_delta not in (None, 0):
            cross_date = True
    parts: list[str] = []
    field_text = join_field_names(field_labels([f"{label} differs" for label in labels]))
    if field_text:
        parts.append(field_text)
    if missing_erp:
        parts.append("Missing in ERP")
    if missing_crm:
        parts.append("Missing in CRM")
    if duplicate:
        parts.append("Duplicate invoice")
    if no_invoice:
        parts.append("No invoice number")
    if cross_date:
        parts.append("Cross-date")
    return "; ".join(parts)


def _add_counts(target: dict[str, object], source: dict[str, object]) -> None:
    for name in ("crm_count", "erp_count"):
        target[name] = int(target[name]) + int(source[name])
    for name in ("crm_amount", "erp_amount"):
        target[name] = Decimal(target[name]) + Decimal(source[name])


def _line_from_bucket(
    bucket: dict[str, object],
    *,
    kind: str,
    date_label: str,
    description: str,
    channel: str,
    items: list[Contribution],
    sort_date: date | None,
) -> SummaryLine:
    return SummaryLine(
        kind=kind,
        date_label=date_label,
        description=description,
        channel=channel,
        crm_count=int(bucket["crm_count"]),
        crm_amount=Decimal(bucket["crm_amount"]),
        erp_count=int(bucket["erp_count"]),
        erp_amount=Decimal(bucket["erp_amount"]),
        remark=group_remark(items),
        sort_date=sort_date,
    )


def located_channel(item: Contribution) -> str:
    """The channel with its location in front, such as "Dubai - AECB Website"."""
    return f"{item.location} - {item.channel}" if item.location else item.channel


def build_summary(contributions: list[Contribution]) -> SummaryReport:
    """Build a summary per location and channel, the report descriptions under it, and one total."""
    groups: dict[tuple[date, str, str, str], dict[str, object]] = {}
    for item in contributions:
        key = (item.group_date, item.location_key, item.channel_key, item.description_key)
        bucket = groups.setdefault(key, _blank_bucket())
        bucket["crm_count"] = int(bucket["crm_count"]) + item.crm_count
        bucket["erp_count"] = int(bucket["erp_count"]) + item.erp_count
        bucket["crm_amount"] = Decimal(bucket["crm_amount"]) + item.crm_amount
        bucket["erp_amount"] = Decimal(bucket["erp_amount"]) + item.erp_amount
        bucket["description"] = item.description
        bucket["channel"] = located_channel(item)
        bucket["sort_date"] = item.group_date
        items = bucket["items"]
        assert isinstance(items, list)
        items.append(item)

    channels: dict[tuple[date, str, str], dict[str, object]] = {}
    for (day, location_key, channel_key, _description_key), bucket in groups.items():
        channel_bucket = channels.setdefault(
            (day, location_key, channel_key),
            {"channel": bucket["channel"], "descriptions": []},
        )
        descriptions = channel_bucket["descriptions"]
        assert isinstance(descriptions, list)
        descriptions.append(bucket)

    lines: list[SummaryLine] = []
    grand = _blank_bucket()
    ordered_channels = sorted(
        channels.items(),
        key=lambda pair: (pair[0][0], str(pair[1]["channel"]).casefold()),
    )
    for (day, _location_key, _channel_key), channel_bucket in ordered_channels:
        descriptions = channel_bucket["descriptions"]
        assert isinstance(descriptions, list)
        descriptions.sort(key=lambda bucket: str(bucket["description"]).casefold())
        channel_name = str(channel_bucket["channel"])
        channel_totals = _blank_bucket()
        channel_items: list[Contribution] = []
        detail_lines: list[SummaryLine] = []
        for bucket in descriptions:
            items = bucket["items"]
            assert isinstance(items, list)
            channel_items.extend(items)
            _add_counts(channel_totals, bucket)
            detail_lines.append(
                _line_from_bucket(
                    bucket,
                    kind="detail",
                    date_label="",
                    description=str(bucket["description"]),
                    channel=channel_name,
                    items=items,
                    sort_date=day,
                )
            )
        lines.append(
            _line_from_bucket(
                channel_totals,
                kind="channel",
                date_label=format_report_date(day),
                description=channel_name,
                channel="",
                items=channel_items,
                sort_date=day,
            )
        )
        lines.extend(detail_lines)
        _add_counts(grand, channel_totals)

    lines.append(
        SummaryLine(
            kind="grand",
            date_label="",
            description="TOTAL",
            channel="",
            crm_count=int(grand["crm_count"]),
            crm_amount=Decimal(grand["crm_amount"]),
            erp_count=int(grand["erp_count"]),
            erp_amount=Decimal(grand["erp_amount"]),
            remark="",
        )
    )
    return SummaryReport(title="Reconciliation Summary – CRM vs ERP", lines=lines)
