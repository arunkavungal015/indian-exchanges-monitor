from __future__ import annotations

import io
from typing import Any

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from .config import format_series_label


def _fmt_num(value: Any, decimals: int = 2) -> str:
    try:
        return f"{float(value):,.{decimals}f}"
    except (TypeError, ValueError):
        return "--"


def _fmt_int(value: Any) -> str:
    try:
        return f"{int(round(float(value))):,}"
    except (TypeError, ValueError):
        return "--"


def build_eod_pdf(
    summary: dict[str, Any],
    rows: list[dict[str, Any]],
    *,
    search: str = "",
) -> bytes:
    """Generate a landscape A4 PDF report for NSE EOD equity statistics."""
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=landscape(A4),
        leftMargin=10 * mm,
        rightMargin=10 * mm,
        topMargin=10 * mm,
        bottomMargin=10 * mm,
        title=f"NSE EOD Equities - {summary.get('trade_date', '')}",
    )

    styles = getSampleStyleSheet()
    title_style = styles["Heading2"]
    meta_style = styles["Normal"]
    meta_style.fontSize = 8.5
    meta_style.leading = 11

    exchange = summary.get("exchange", "NSE")
    trade_date = summary.get("trade_date", "--")
    series = summary.get("series", "EQ")
    series_label = format_series_label(exchange, series)
    filter_note = f" | Search: {search}" if search else ""

    elements = [
        Paragraph(
            f"Indian Exchanges Monitor — {exchange} EOD Report ({trade_date}, Product: {series_label}{filter_note})",
            title_style,
        ),
        Paragraph(
            (
                f"<b>Matched Securities:</b> {_fmt_int(len(rows))} &nbsp;|&nbsp; "
                f"<b>Market Breadth (Adv/Dec/Unch):</b> "
                f"{_fmt_int(summary.get('advances'))} / {_fmt_int(summary.get('declines'))} / {_fmt_int(summary.get('unchanged'))} &nbsp;|&nbsp; "
                f"<b>Turnover:</b> INR {_fmt_num(summary.get('total_turnover_crores'))} Cr &nbsp;|&nbsp; "
                f"<b>Avg Delivery:</b> {_fmt_num(summary.get('avg_delivery_pct'))}%"
            ),
            meta_style,
        ),
        Spacer(1, 4 * mm),
    ]

    table_data: list[list[str]] = [
        [
            "Symbol",
            "Open",
            "High",
            "Low",
            "Prev Close",
            "Close",
            "Chg %",
            "VWAP",
            "Volume",
            "Turnover (L)",
            "Trades",
            "Deliv %",
        ]
    ]

    for r in rows:
        pct = float(r.get("pct_change") or 0.0)
        sign = "+" if pct > 0 else ""
        table_data.append(
            [
                str(r.get("symbol", "")),
                _fmt_num(r.get("open_price")),
                _fmt_num(r.get("high_price")),
                _fmt_num(r.get("low_price")),
                _fmt_num(r.get("prev_close")),
                _fmt_num(r.get("close_price")),
                f"{sign}{_fmt_num(pct)}%",
                _fmt_num(r.get("avg_price")),
                _fmt_int(r.get("total_traded_qty")),
                _fmt_num(r.get("turnover_lacs")),
                _fmt_int(r.get("no_of_trades")),
                f"{_fmt_num(r.get('delivery_pct'), 1)}%",
            ]
        )

    col_widths = [
        30 * mm,
        20 * mm,
        20 * mm,
        20 * mm,
        21 * mm,
        21 * mm,
        18 * mm,
        20 * mm,
        28 * mm,
        27 * mm,
        22 * mm,
        18 * mm,
    ]

    table = Table(table_data, colWidths=col_widths, repeatRows=1)
    style_cmds: list[tuple[Any, ...]] = [
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#182235")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, 0), 7.5),
        ("FONTSIZE", (0, 1), (-1, -1), 7),
        ("ALIGN", (0, 0), (0, -1), "LEFT"),
        ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#cbd5e1")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
        ("TOPPADDING", (0, 0), (-1, -1), 2.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
        ("LEFTPADDING", (0, 0), (-1, -1), 3),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3),
    ]

    for idx, r in enumerate(rows, start=1):
        pct = float(r.get("pct_change") or 0.0)
        if pct > 0:
            style_cmds.append(("TEXTCOLOR", (6, idx), (6, idx), colors.HexColor("#047857")))
        elif pct < 0:
            style_cmds.append(("TEXTCOLOR", (6, idx), (6, idx), colors.HexColor("#b91c1c")))

    table.setStyle(TableStyle(style_cmds))
    elements.append(table)
    doc.build(elements)
    return buf.getvalue()
