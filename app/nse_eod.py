from __future__ import annotations

import csv
import io
import zipfile
from datetime import date, datetime, timedelta, timezone
from typing import Any

import httpx

from .models import EquityEODRecord

IST = timezone(timedelta(hours=5, minutes=30))

ARCHIVE_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "*/*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.nseindia.com/",
}

NIFTY50_LIST_URL = "https://nsearchives.nseindia.com/content/indices/ind_nifty50list.csv"

# Verified snapshot of NSE ind_nifty50list.csv (used as fallback if offline)
FALLBACK_NIFTY50_SYMBOLS: tuple[str, ...] = (
    "ADANIENT", "ADANIPORTS", "APOLLOHOSP", "ASIANPAINT", "AXISBANK",
    "BSE", "BAJAJ-AUTO", "BAJFINANCE", "BAJAJFINSV", "BEL",
    "BHARTIARTL", "CIPLA", "COALINDIA", "DRREDDY", "EICHERMOT",
    "ETERNAL", "GRASIM", "HCLTECH", "HDFCBANK", "HDFCLIFE",
    "HINDALCO", "HINDUNILVR", "ICICIBANK", "ITC", "INFY",
    "INDIGO", "JSWSTEEL", "JIOFIN", "KOTAKBANK", "LT",
    "M&M", "MARUTI", "MAXHEALTH", "NTPC", "NESTLEIND",
    "ONGC", "POWERGRID", "RELIANCE", "SBILIFE", "SHRIRAMFIN",
    "SBIN", "SUNPHARMA", "TCS", "TATACONSUM", "TMPV",
    "TATASTEEL", "TECHM", "TITAN", "TRENT", "ULTRACEMCO",
)


class NSEEODError(RuntimeError):
    """Raised when NSE EOD archive files cannot be fetched or parsed."""


def today_ist() -> date:
    """Return current calendar date in IST."""
    return datetime.now(IST).date()


def latest_weekday_on_or_before(ref_date: date | None = None) -> date:
    """Return the most recent Monday-Friday business date on or before ref_date."""
    cursor = ref_date or today_ist()
    while cursor.weekday() >= 5:
        cursor -= timedelta(days=1)
    return cursor


def compute_pivot_levels(
    high_price: float,
    low_price: float,
    close_price: float,
) -> dict[str, Any]:
    """Compute Classic Floor Pivot Point, S1-S3 supports, and R1-R3 resistances."""
    h = float(high_price or 0.0)
    l = float(low_price or 0.0)
    c = float(close_price or 0.0)
    if h <= 0 or l <= 0 or c <= 0:
        return {"pivot": 0.0, "supports": [], "resistances": []}

    pp = (h + l + c) / 3.0
    span = h - l
    s1 = (2.0 * pp) - h
    s2 = pp - span
    s3 = l - 2.0 * (h - pp)

    r1 = (2.0 * pp) - l
    r2 = pp + span
    r3 = h + 2.0 * (pp - l)

    def _entry(label: str, level: float) -> dict[str, Any]:
        pct = ((level - c) / c) * 100.0 if c > 0 else 0.0
        return {
            "label": label,
            "price": round(level, 2),
            "pct_from_close": round(pct, 2),
        }

    return {
        "pivot": round(pp, 2),
        "supports": [_entry("S1", s1), _entry("S2", s2), _entry("S3", s3)],
        "resistances": [_entry("R1", r1), _entry("R2", r2), _entry("R3", r3)],
    }


def _to_float(value: Any, default: float = 0.0) -> float:
    try:
        if value is None:
            return default
        text = str(value).replace(",", "").strip()
        if not text or text == "-":
            return default
        return float(text)
    except (TypeError, ValueError):
        return default


def _to_int(value: Any, default: int = 0) -> int:
    return int(round(_to_float(value, float(default))))


def sec_bhavdata_url(trade_date: date) -> str:
    """Full NSE equity bhavcopy + delivery CSV URL for a trading date."""
    return f"https://nsearchives.nseindia.com/products/content/sec_bhavdata_full_{trade_date.strftime('%d%m%Y')}.csv"


def udiff_bhavcopy_url(trade_date: date) -> str:
    """UDiFF Common Bhavcopy ZIP URL (contains ISIN and full FinInstrmNm)."""
    return f"https://nsearchives.nseindia.com/content/cm/BhavCopy_NSE_CM_0_0_0_{trade_date.strftime('%Y%m%d')}_F_0000.csv.zip"


def parse_udiff_csv_text(
    raw_text: str,
    trade_date: date,
    *,
    exchange: str = "NSE",
    delivery_by_code: dict[str, tuple[int, float]] | None = None,
) -> tuple[dict[tuple[str, str], tuple[str, str]], list[EquityEODRecord]]:
    """Parse UDiFF CM Bhavcopy CSV text (shared by NSE and BSE)."""
    meta_lookup: dict[tuple[str, str], tuple[str, str]] = {}
    records: list[EquityEODRecord] = []
    date_iso = trade_date.isoformat()
    deliv_map = delivery_by_code or {}

    reader = csv.DictReader(io.StringIO(raw_text))
    for raw_row in reader:
        row = {str(k).strip(): str(v).strip() for k, v in raw_row.items() if k is not None}
        symbol = row.get("TckrSymb", "").upper()
        series = row.get("SctySrs", "").upper()
        if not symbol:
            continue
        isin = row.get("ISIN", "")
        sec_name = row.get("FinInstrmNm", "") or symbol
        meta_lookup[(symbol, series)] = (sec_name, isin)

        prev_close = _to_float(row.get("PrvsClsgPric"))
        close_price = _to_float(row.get("ClsPric"))
        change = round(close_price - prev_close, 2)
        pct_change = round((change / prev_close) * 100.0, 2) if prev_close > 0 else 0.0
        vol = _to_int(row.get("TtlTradgVol"))
        val_rupees = _to_float(row.get("TtlTrfVal"))
        turnover_lacs = round(val_rupees / 100_000.0, 2)
        avg_price = round(val_rupees / vol, 2) if vol > 0 and val_rupees > 0 else close_price

        instrm_id = row.get("FinInstrmId", "").strip()
        deliv_qty, deliv_pct = deliv_map.get(instrm_id, (0, 0.0))

        records.append(
            EquityEODRecord(
                exchange=exchange,
                trade_date=date_iso,
                symbol=symbol,
                series=series,
                security_name=sec_name,
                isin=isin,
                prev_close=round(prev_close, 2),
                open_price=round(_to_float(row.get("OpnPric")), 2),
                high_price=round(_to_float(row.get("HghPric")), 2),
                low_price=round(_to_float(row.get("LwPric")), 2),
                last_price=round(_to_float(row.get("LastPric"), close_price), 2),
                close_price=round(close_price, 2),
                avg_price=avg_price,
                change=change,
                pct_change=pct_change,
                total_traded_qty=vol,
                turnover_lacs=turnover_lacs,
                no_of_trades=_to_int(row.get("TtlNbOfTxsExctd")),
                delivery_qty=deliv_qty,
                delivery_pct=deliv_pct,
            )
        )

    return meta_lookup, records


def parse_udiff_bhavcopy_zip(
    zip_bytes: bytes,
    trade_date: date,
    *,
    exchange: str = "NSE",
) -> tuple[dict[tuple[str, str], tuple[str, str]], list[EquityEODRecord]]:
    """Parse UDiFF CM Bhavcopy ZIP into metadata lookup + fallback EOD records."""
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        csv_names = [n for n in zf.namelist() if n.lower().endswith(".csv")]
        if not csv_names:
            raise NSEEODError("UDiFF Bhavcopy ZIP archive did not contain a CSV file.")
        raw_text = zf.read(csv_names[0]).decode("utf-8", errors="replace")

    return parse_udiff_csv_text(raw_text, trade_date, exchange=exchange)


def parse_sec_bhavdata_csv(
    csv_text: str,
    trade_date: date,
    meta_lookup: dict[tuple[str, str], tuple[str, str]] | None = None,
) -> list[EquityEODRecord]:
    """Parse NSE sec_bhavdata_full CSV into normalized EquityEODRecord rows."""
    records: list[EquityEODRecord] = []
    date_iso = trade_date.isoformat()
    lookup = meta_lookup or {}

    reader = csv.DictReader(io.StringIO(csv_text))
    for raw_row in reader:
        row = {str(k).strip(): str(v).strip() for k, v in raw_row.items() if k is not None}
        symbol = row.get("SYMBOL", "").upper()
        series = row.get("SERIES", "").upper()
        if not symbol:
            continue

        prev_close = _to_float(row.get("PREV_CLOSE"))
        close_price = _to_float(row.get("CLOSE_PRICE"))
        change = round(close_price - prev_close, 2)
        pct_change = round((change / prev_close) * 100.0, 2) if prev_close > 0 else 0.0
        sec_name, isin = lookup.get((symbol, series), (symbol, ""))

        records.append(
            EquityEODRecord(
                exchange="NSE",
                trade_date=date_iso,
                symbol=symbol,
                series=series,
                security_name=sec_name,
                isin=isin,
                prev_close=round(prev_close, 2),
                open_price=round(_to_float(row.get("OPEN_PRICE")), 2),
                high_price=round(_to_float(row.get("HIGH_PRICE")), 2),
                low_price=round(_to_float(row.get("LOW_PRICE")), 2),
                last_price=round(_to_float(row.get("LAST_PRICE"), close_price), 2),
                close_price=round(close_price, 2),
                avg_price=round(_to_float(row.get("AVG_PRICE"), close_price), 2),
                change=change,
                pct_change=pct_change,
                total_traded_qty=_to_int(row.get("TTL_TRD_QNTY")),
                turnover_lacs=round(_to_float(row.get("TURNOVER_LACS")), 2),
                no_of_trades=_to_int(row.get("NO_OF_TRADES")),
                delivery_qty=_to_int(row.get("DELIV_QTY")),
                delivery_pct=round(_to_float(row.get("DELIV_PER")), 2),
            )
        )

    if not records:
        raise NSEEODError(f"NSE Bhavcopy CSV for {date_iso} contained 0 equity rows.")
    return records


class NSEEODClient:
    """Fetches real NSE End-of-Day Equity Bhavcopy & Delivery archives."""

    def __init__(self, timeout: float = 25.0) -> None:
        self.timeout = timeout

    async def fetch_eod_for_date(self, trade_date: date) -> tuple[date, list[EquityEODRecord], str]:
        """Fetch and merge NSE EOD statistics for a specific trading date."""
        sec_url = sec_bhavdata_url(trade_date)
        udiff_url = udiff_bhavcopy_url(trade_date)

        async with httpx.AsyncClient(
            headers=ARCHIVE_HEADERS,
            timeout=self.timeout,
            follow_redirects=True,
        ) as client:
            sec_resp = await client.get(sec_url)
            udiff_resp = await client.get(udiff_url)

        meta_lookup: dict[tuple[str, str], tuple[str, str]] = {}
        udiff_records: list[EquityEODRecord] = []
        if udiff_resp.status_code == 200:
            try:
                meta_lookup, udiff_records = parse_udiff_bhavcopy_zip(udiff_resp.content, trade_date)
            except (zipfile.BadZipFile, NSEEODError):
                meta_lookup = {}
                udiff_records = []

        if sec_resp.status_code == 200 and "SYMBOL" in sec_resp.text[:300]:
            records = parse_sec_bhavdata_csv(sec_resp.text, trade_date, meta_lookup=meta_lookup)
            return trade_date, records, sec_url

        if udiff_records:
            return trade_date, udiff_records, udiff_url

        if sec_resp.status_code == 404 and udiff_resp.status_code == 404:
            raise NSEEODError(
                f"No NSE EOD report published for {trade_date.isoformat()} (weekend, market holiday, or report not yet published)."
            )
        raise NSEEODError(
            f"Unable to fetch NSE EOD archive for {trade_date.isoformat()} "
            f"(sec_bhavdata HTTP {sec_resp.status_code}, udidd_bhavcopy HTTP {udiff_resp.status_code})."
        )

    async def fetch_nifty50_symbols(self) -> list[str]:
        """Fetch current Nifty 50 constituent symbols from NSE Archives."""
        try:
            async with httpx.AsyncClient(
                headers=ARCHIVE_HEADERS,
                timeout=self.timeout,
                follow_redirects=True,
            ) as client:
                resp = await client.get(NIFTY50_LIST_URL)
            if resp.status_code == 200 and "Symbol" in resp.text[:200]:
                symbols = [
                    str(row.get("Symbol", "")).strip().upper()
                    for row in csv.DictReader(io.StringIO(resp.text))
                    if str(row.get("Symbol", "")).strip()
                ]
                if len(symbols) >= 40:
                    return symbols
        except Exception:
            pass
        return list(FALLBACK_NIFTY50_SYMBOLS)

    async def fetch_latest_eod(self, max_lookback_days: int = 12) -> tuple[date, list[EquityEODRecord], str]:
        """Walk backward from today (IST) to fetch the latest published NSE trading day."""
        cursor = today_ist()
        last_err: Exception | None = None
        for offset in range(max_lookback_days):
            candidate = cursor - timedelta(days=offset)
            if candidate.weekday() >= 5:
                continue
            try:
                return await self.fetch_eod_for_date(candidate)
            except NSEEODError as exc:
                last_err = exc
                continue
        raise NSEEODError(
            f"Could not find a published NSE EOD report in the past {max_lookback_days} days. "
            f"Last error: {last_err}"
        )
