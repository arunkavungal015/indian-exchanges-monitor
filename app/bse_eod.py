from __future__ import annotations

import csv
import io
import zipfile
from datetime import date, timedelta

import httpx

from .models import EquityEODRecord
from .nse_eod import NSEEODError, _to_float, _to_int, parse_udiff_csv_text, today_ist

BSE_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "*/*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.bseindia.com/",
}


def bse_bhavcopy_url(trade_date: date) -> str:
    """Official BSE UDiFF Common Bhavcopy CSV URL."""
    return f"https://www.bseindia.com/download/BhavCopy/Equity/BhavCopy_BSE_CM_0_0_0_{trade_date.strftime('%Y%m%d')}_F_0000.CSV"


def bse_delivery_url(trade_date: date) -> str:
    """Official BSE Security-Wise Gross Deliverables ZIP URL."""
    return f"https://www.bseindia.com/BSEDATA/gross/{trade_date.strftime('%Y')}/SCBSEALL{trade_date.strftime('%d%m')}.zip"


def parse_bse_delivery_zip(zip_bytes: bytes) -> dict[str, tuple[int, float]]:
    """Parse pipe-delimited BSE delivery file into {scrip_code: (deliv_qty, deliv_pct)}."""
    result: dict[str, tuple[int, float]] = {}
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        txt_names = [n for n in zf.namelist() if n.lower().endswith((".txt", ".csv"))]
        if not txt_names:
            return result
        raw_text = zf.read(txt_names[0]).decode("utf-8", errors="replace")

    reader = csv.DictReader(io.StringIO(raw_text), delimiter="|")
    for raw_row in reader:
        row = {str(k).strip(): str(v).strip() for k, v in raw_row.items() if k is not None}
        code = row.get("SCRIP CODE", "").strip()
        if not code:
            continue
        deliv_qty = _to_int(row.get("DELIVERY QTY"))
        deliv_pct = round(_to_float(row.get("DELV. PER.")), 2)
        result[code] = (deliv_qty, deliv_pct)
    return result


class BSEEODClient:
    """Fetches real BSE End-of-Day Equity Bhavcopy & Delivery archives."""

    def __init__(self, timeout: float = 25.0) -> None:
        self.timeout = timeout

    async def fetch_eod_for_date(self, trade_date: date) -> tuple[date, list[EquityEODRecord], str]:
        """Fetch and merge BSE EOD Bhavcopy + Delivery stats for a specific trading date."""
        bhav_url = bse_bhavcopy_url(trade_date)
        deliv_url = bse_delivery_url(trade_date)

        async with httpx.AsyncClient(
            headers=BSE_HEADERS,
            timeout=self.timeout,
            follow_redirects=True,
        ) as client:
            bhav_resp = await client.get(bhav_url)
            deliv_resp = await client.get(deliv_url)

        if bhav_resp.status_code == 404:
            raise NSEEODError(
                f"No BSE EOD report published for {trade_date.isoformat()} (weekend, market holiday, or report not yet published)."
            )
        if bhav_resp.status_code != 200 or "TckrSymb" not in bhav_resp.text[:400]:
            raise NSEEODError(
                f"Unable to fetch BSE EOD archive for {trade_date.isoformat()} (HTTP {bhav_resp.status_code})."
            )

        delivery_map: dict[str, tuple[int, float]] = {}
        if deliv_resp.status_code == 200:
            try:
                delivery_map = parse_bse_delivery_zip(deliv_resp.content)
            except zipfile.BadZipFile:
                delivery_map = {}

        _, records = parse_udiff_csv_text(
            bhav_resp.text,
            trade_date,
            exchange="BSE",
            delivery_by_code=delivery_map,
        )
        if not records:
            raise NSEEODError(f"BSE Bhavcopy CSV for {trade_date.isoformat()} contained 0 equity rows.")
        return trade_date, records, bhav_url

    async def fetch_latest_eod(self, max_lookback_days: int = 12) -> tuple[date, list[EquityEODRecord], str]:
        """Walk backward from today (IST) to fetch the latest published BSE trading day."""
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
            f"Could not find a published BSE EOD report in the past {max_lookback_days} days. "
            f"Last error: {last_err}"
        )
