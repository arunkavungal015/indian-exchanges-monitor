from __future__ import annotations

import html as html_lib
import re
from typing import Any
from urllib.parse import quote_plus

import httpx

from .nse_fundamentals import NSEFundamentalsClient

SCREENER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.screener.in/",
}


def _strip_tags(fragment: str) -> str:
    text = re.sub(r"<[^>]+>", " ", fragment)
    text = html_lib.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def _parse_indian_number(text: str) -> float | None:
    cleaned = re.sub(r"[^\d.\-]", "", text or "")
    if not cleaned or cleaned in {"-", "."}:
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


def _parse_financial_table(
    html_text: str,
    section_id: str,
    *,
    last_n_cols: int,
    skip_rows: set[str] | None = None,
    keep_ttm: bool = False,
) -> dict[str, Any]:
    """Parse the primary financial table inside a Screener.in section."""
    sec_m = re.search(rf'<section id="{section_id}"[^>]*>(.*?)</section>', html_text, re.S)
    if not sec_m:
        return {"columns": [], "rows": []}

    tbl_m = re.search(r"<table[^>]*>(.*?)</table>", sec_m.group(1), re.S)
    if not tbl_m:
        return {"columns": [], "rows": []}

    raw_rows = re.findall(r"<tr[^>]*>(.*?)</tr>", tbl_m.group(1), re.S)
    if not raw_rows:
        return {"columns": [], "rows": []}

    header_cells = [
        _strip_tags(c) for c in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", raw_rows[0], re.S)
    ]
    if len(header_cells) <= 1:
        return {"columns": [], "rows": []}

    all_cols = header_cells[1:]
    # Choose column indices: last N fiscal periods (plus TTM if requested & present)
    if keep_ttm and all_cols and all_cols[-1].upper() == "TTM":
        base_indices = list(range(max(0, len(all_cols) - 1 - last_n_cols), len(all_cols) - 1))
        selected_indices = base_indices + [len(all_cols) - 1]
    elif section_id == "balance-sheet":
        # Prefer annual Mar columns for the 5-year Balance Sheet (plus latest interim if only column after Mar)
        annual_idx = [i for i, col in enumerate(all_cols) if col.startswith("Mar ")]
        if len(annual_idx) >= last_n_cols:
            selected_indices = annual_idx[-last_n_cols:]
        else:
            selected_indices = list(range(max(0, len(all_cols) - last_n_cols), len(all_cols)))
    else:
        selected_indices = list(range(max(0, len(all_cols) - last_n_cols), len(all_cols)))

    selected_cols = [all_cols[i] for i in selected_indices]
    skip = {s.lower() for s in (skip_rows or set())}
    parsed_rows: list[dict[str, Any]] = []

    for row_html in raw_rows[1:]:
        cells = [_strip_tags(c) for c in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", row_html, re.S)]
        if len(cells) <= 1:
            continue
        label = re.sub(r"\s*\+$", "", cells[0]).strip()
        if not label or label.lower() in skip:
            continue
        data_cells = cells[1:]
        values = [data_cells[i] if i < len(data_cells) else "" for i in selected_indices]
        parsed_rows.append({"label": label, "values": values})

    return {"columns": selected_cols, "rows": parsed_rows}


def _parse_summary_boxes(html_text: str) -> dict[str, dict[str, str]]:
    """Parse Screener's Compounded Sales/Profit Growth and Return on Equity mini tables."""
    sec_m = re.search(r'<section id="profit-loss"[^>]*>(.*?)</section>', html_text, re.S)
    if not sec_m:
        return {}

    tables = re.findall(r"<table[^>]*>(.*?)</table>", sec_m.group(1), re.S)
    boxes: dict[str, dict[str, str]] = {}
    for tbl in tables[1:]:
        rows = re.findall(r"<tr[^>]*>(.*?)</tr>", tbl, re.S)
        if not rows:
            continue
        title = _strip_tags(rows[0])
        if not title:
            continue
        entries: dict[str, str] = {}
        for r in rows[1:]:
            cells = [_strip_tags(c) for c in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", r, re.S)]
            if len(cells) >= 2:
                entries[cells[0].rstrip(":").strip()] = cells[1].strip()
        boxes[title] = entries
    return boxes


def _find_metric_in_table(table: dict[str, Any], label_prefix: str, col_name: str | None = None) -> float | None:
    cols = table.get("columns") or []
    target_idx = -1
    if col_name and col_name in cols:
        target_idx = cols.index(col_name)
    for row in table.get("rows") or []:
        if row["label"].lower().startswith(label_prefix.lower()):
            vals = row.get("values") or []
            if vals:
                return _parse_indian_number(vals[target_idx])
    return None


def parse_screener_html(
    html_text: str,
    source_url: str,
    *,
    close_price: float = 0.0,
) -> dict[str, Any]:
    """Extract short and detailed company fundamentals from Screener.in HTML."""
    ratios: dict[str, str] = {}
    ratios_match = re.search(r'<ul id="top-ratios"[^>]*>(.*?)</ul>', html_text, re.S)
    if ratios_match:
        for li in re.findall(r"<li[^>]*>(.*?)</li>", ratios_match.group(1), re.S):
            m = re.search(r'<span class="name"[^>]*>(.*?)</span>(.*)$', li, re.S)
            if m:
                k = _strip_tags(m.group(1))
                v = _strip_tags(m.group(2))
                v = re.sub(r"\s*/\s*", " / ", v)
                if k and v:
                    ratios[k] = v

    book_val = _parse_indian_number(ratios.get("Book Value", ""))
    screener_cmp = _parse_indian_number(ratios.get("Current Price", "")) or 0.0
    cmp_val = close_price if close_price > 0 else screener_cmp
    price_to_book = round(cmp_val / book_val, 2) if (book_val and book_val > 0 and cmp_val > 0) else None

    sector_matches = re.findall(
        r'title="(Broad Industry|Industry|Sector)"[^>]*>(.*?)</a>',
        html_text,
        re.S,
    )
    sector = ""
    industry = ""
    for title, val in sector_matches:
        clean_val = _strip_tags(val)
        if title in {"Sector", "Broad Industry"} and not sector:
            sector = clean_val
        elif title == "Industry" and not industry:
            industry = clean_val

    about = ""
    about_m = re.search(r'<div class="sub show-more-box about"[^>]*>(.*?)</div>', html_text, re.S)
    if about_m:
        about = _strip_tags(about_m.group(1))

    shareholding_quarter = ""
    shareholding: dict[str, str] = {}
    sh_m = re.search(r'<section id="shareholding"[^>]*>(.*?)</section>', html_text, re.S)
    if sh_m:
        rows = re.findall(r"<tr[^>]*>(.*?)</tr>", sh_m.group(1), re.S)
        for idx, row in enumerate(rows):
            cells = [_strip_tags(c) for c in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", row, re.S)]
            if not cells:
                continue
            if idx == 0 and len(cells) >= 2:
                shareholding_quarter = cells[-1]
                continue
            label = cells[0].rstrip("+").strip()
            if label in {"Promoters", "FIIs", "DIIs", "Government", "Public"} and len(cells) >= 2:
                shareholding[label] = cells[-1]

    pros: list[str] = []
    cons: list[str] = []
    pros_m = re.search(r'<div class="pros"[^>]*>.*?<ul[^>]*>(.*?)</ul>', html_text, re.S)
    if pros_m:
        pros = [_strip_tags(li) for li in re.findall(r"<li[^>]*>(.*?)</li>", pros_m.group(1), re.S)][:3]
    cons_m = re.search(r'<div class="cons"[^>]*>.*?<ul[^>]*>(.*?)</ul>', html_text, re.S)
    if cons_m:
        cons = [_strip_tags(li) for li in re.findall(r"<li[^>]*>(.*?)</li>", cons_m.group(1), re.S)][:3]

    nse_m = re.search(r'href="(https?://(?:www\.)?nseindia\.com/get-quotes/equity\?[^"]+)"', html_text)
    bse_m = re.search(r'href="(https?://(?:www\.)?bseindia\.com/stock-share-price/[^"]+/)"', html_text)
    nse_url = html_lib.unescape(nse_m.group(1)) if nse_m else ""
    bse_url = html_lib.unescape(bse_m.group(1)) if bse_m else ""

    # Detailed financial tables
    quarterly = _parse_financial_table(
        html_text,
        "quarters",
        last_n_cols=8,
        skip_rows={"Raw PDF"},
    )
    profit_loss = _parse_financial_table(
        html_text,
        "profit-loss",
        last_n_cols=5,
        keep_ttm=True,
    )
    balance_sheet = _parse_financial_table(
        html_text,
        "balance-sheet",
        last_n_cols=5,
    )
    boxes = _parse_summary_boxes(html_text)

    # Detailed Valuation & Growth Metrics
    mcap_num = _parse_indian_number(ratios.get("Market Cap", ""))
    pe_num = _parse_indian_number(ratios.get("Stock P/E", ""))
    roe_3y_str = boxes.get("Return on Equity", {}).get("3 Years", "")

    ttm_eps = _find_metric_in_table(profit_loss, "EPS in Rs", col_name="TTM")
    if ttm_eps is None:
        # Fallback: sum of last 4 quarters' EPS
        for row in quarterly.get("rows") or []:
            if row["label"].lower().startswith("eps"):
                last4 = [_parse_indian_number(v) for v in row["values"][-4:]]
                nums = [x for x in last4 if x is not None]
                if len(nums) == 4:
                    ttm_eps = round(sum(nums), 2)
                break

    trailing_pe = (
        round(cmp_val / ttm_eps, 2)
        if (cmp_val > 0 and ttm_eps is not None and ttm_eps > 0)
        else pe_num
    )

    profit_growth_box = boxes.get("Compounded Profit Growth", {})
    g_3y = _parse_indian_number(profit_growth_box.get("3 Years", ""))
    g_5y = _parse_indian_number(profit_growth_box.get("5 Years", ""))
    g_ttm = _parse_indian_number(profit_growth_box.get("TTM", ""))

    peg = None
    growth_for_peg = g_3y if (g_3y is not None and g_3y > 0) else g_5y
    if trailing_pe is not None and trailing_pe > 0 and growth_for_peg is not None and growth_for_peg > 0:
        peg = round(trailing_pe / growth_for_peg, 2)

    fwd_pe_1y = None
    fwd_growth = g_ttm if (g_ttm is not None and g_ttm > -90) else g_3y
    if trailing_pe is not None and trailing_pe > 0 and fwd_growth is not None and (1.0 + fwd_growth / 100.0) > 0:
        fwd_pe_1y = round(trailing_pe / (1.0 + fwd_growth / 100.0), 2)

    ttm_sales = _find_metric_in_table(profit_loss, "Sales", col_name="TTM")
    if ttm_sales is None:
        for row in quarterly.get("rows") or []:
            if row["label"].lower().startswith("sales"):
                last4 = [_parse_indian_number(v) for v in row["values"][-4:]]
                nums = [x for x in last4 if x is not None]
                if len(nums) == 4:
                    ttm_sales = round(sum(nums), 2)
                break

    mcap_to_sales = (
        round(mcap_num / ttm_sales, 2)
        if (mcap_num is not None and mcap_num > 0 and ttm_sales is not None and ttm_sales > 0)
        else None
    )

    detailed = {
        "metrics": {
            "cmp": round(cmp_val, 2) if cmp_val > 0 else None,
            "pe": pe_num,
            "market_cap": ratios.get("Market Cap", ""),
            "roe_3y": roe_3y_str or None,
            "eps_ttm": round(ttm_eps, 2) if ttm_eps is not None else None,
            "trailing_pe": trailing_pe,
            "fwd_pe_1y": fwd_pe_1y,
            "fwd_pe_growth_basis": (
                f"{fwd_growth:.0f}% TTM" if fwd_growth == g_ttm and g_ttm is not None
                else (f"{fwd_growth:.0f}% 3Y CAGR" if fwd_growth is not None else None)
            ),
            "peg": peg,
            "mcap_to_sales": mcap_to_sales,
        },
        "quarterly_results": quarterly,
        "profit_loss": profit_loss,
        "balance_sheet": balance_sheet,
    }

    return {
        "available": bool(ratios),
        "source": "Screener.in",
        "source_url": source_url,
        "screener_url": source_url,
        "nse_url": nse_url,
        "bse_url": bse_url,
        "ratios": ratios,
        "price_to_book": price_to_book,
        "sector": sector,
        "industry": industry,
        "about": about,
        "shareholding_quarter": shareholding_quarter,
        "shareholding": shareholding,
        "pros": [p for p in pros if p],
        "cons": [c for c in cons if c],
        "detailed": detailed,
    }


class ScreenerFundamentalsClient:
    """Fetches public equity fundamentals from Screener.in."""

    def __init__(self, timeout: float = 12.0) -> None:
        self.timeout = timeout

    async def fetch_fundamentals(
        self,
        symbol: str,
        *,
        security_name: str = "",
        close_price: float = 0.0,
    ) -> dict[str, Any]:
        sym = symbol.strip().upper()
        if not sym:
            return {"available": False, "message": "Invalid symbol."}

        candidate_paths: list[str] = []
        async with httpx.AsyncClient(
            headers=SCREENER_HEADERS,
            timeout=self.timeout,
            follow_redirects=True,
        ) as client:
            for query in [sym, security_name.strip()]:
                if not query:
                    continue
                try:
                    sr = await client.get(
                        f"https://www.screener.in/api/company/search/?q={quote_plus(query)}"
                    )
                    if sr.status_code == 200:
                        matches = sr.json()
                        if isinstance(matches, list) and matches:
                            exact = next(
                                (
                                    m
                                    for m in matches
                                    if f"/company/{sym}/" in str(m.get("url", "")).upper()
                                ),
                                None,
                            )
                            picked = exact or (matches[0] if query == sym else None)
                            if picked and picked.get("url"):
                                candidate_paths.append(str(picked["url"]))
                                break
                except Exception:
                    pass

            for default_path in (f"/company/{sym}/consolidated/", f"/company/{sym}/"):
                if default_path not in candidate_paths:
                    candidate_paths.append(default_path)

            for path in candidate_paths:
                url = path if path.startswith("http") else f"https://www.screener.in{path}"
                try:
                    resp = await client.get(url)
                except Exception:
                    continue
                if resp.status_code != 200:
                    continue
                parsed = parse_screener_html(
                    resp.text,
                    str(resp.url),
                    close_price=close_price,
                )
                if parsed["available"] and parsed["ratios"].get("Market Cap"):
                    return parsed

        return {
            "available": False,
            "source": "Screener.in",
            "message": f"Fundamentals are not available on Screener.in for {sym}.",
        }

    async def fetch_nse_recent_filings(self, symbol: str, limit: int = 5) -> list[dict[str, str]]:
        """Fetch latest official NSE quarterly financial filing metadata."""
        sym = symbol.strip().upper()
        if not sym:
            return []
        url = (
            "https://www.nseindia.com/api/corporates-financial-results"
            f"?index=equities&symbol={quote_plus(sym)}&period=Quarterly"
        )
        headers = {
            "User-Agent": SCREENER_HEADERS["User-Agent"],
            "Accept": "application/json, text/plain, */*",
            "Referer": f"https://www.nseindia.com/get-quotes/equity?symbol={quote_plus(sym)}",
        }
        try:
            async with httpx.AsyncClient(headers=headers, timeout=10.0, follow_redirects=True) as client:
                resp = await client.get(url)
            if resp.status_code != 200:
                return []
            rows = resp.json()
            if not isinstance(rows, list):
                return []
            filings: list[dict[str, str]] = []
            for row in rows[:limit]:
                filings.append(
                    {
                        "filing_date": str(row.get("filingDate") or ""),
                        "period": f"{row.get('fromDate') or ''} to {row.get('toDate') or ''}".strip(),
                        "basis": str(row.get("consolidated") or ""),
                        "quarter": str(row.get("relatingTo") or ""),
                        "xbrl_url": str(row.get("xbrl") or ""),
                    }
                )
            return filings
        except Exception:
            return []


def merge_exchange_and_fallback(
    primary: dict[str, Any],
    fallback: dict[str, Any],
    *,
    primary_label: str,
) -> dict[str, Any]:
    """Keep all values from the official exchange and fill only missing fields from Screener.in."""
    if not primary.get("available"):
        if not fallback.get("available"):
            return primary
        merged = dict(fallback)
        merged["source"] = f"Screener.in ({primary_label} unavailable)"
        merged["screener_url"] = fallback.get("source_url", "")
        return merged

    if not fallback.get("available"):
        res = dict(primary)
        res["screener_url"] = ""
        return res

    used_fallback = False
    merged = dict(primary)

    # Merge top ratios (keep primary values intact)
    ratios = dict(primary.get("ratios") or {})
    for k, v in (fallback.get("ratios") or {}).items():
        if not ratios.get(k) and v:
            ratios[k] = v
            used_fallback = True
    merged["ratios"] = ratios

    for simple_key in ("price_to_book", "sector", "industry", "about", "bse_url", "nse_url"):
        if not merged.get(simple_key) and fallback.get(simple_key):
            merged[simple_key] = fallback[simple_key]
            used_fallback = True

    sh = dict(primary.get("shareholding") or {})
    for k, v in (fallback.get("shareholding") or {}).items():
        if not sh.get(k) and v:
            sh[k] = v
            used_fallback = True
    merged["shareholding"] = sh
    if not merged.get("shareholding_quarter") and fallback.get("shareholding_quarter"):
        merged["shareholding_quarter"] = fallback["shareholding_quarter"]

    for list_key in ("pros", "cons"):
        if not merged.get(list_key) and fallback.get(list_key):
            merged[list_key] = fallback[list_key]
            used_fallback = True

    # Merge detailed metrics & tables only where missing
    p_det = dict(primary.get("detailed") or {})
    f_det = fallback.get("detailed") or {}
    p_metrics = dict(p_det.get("metrics") or {})
    for mk, mv in (f_det.get("metrics") or {}).items():
        if (p_metrics.get(mk) is None or p_metrics.get(mk) == "") and mv is not None and mv != "":
            p_metrics[mk] = mv
            used_fallback = True
    p_det["metrics"] = p_metrics

    for tbl_key in ("quarterly_results", "profit_loss", "balance_sheet"):
        p_tbl = p_det.get(tbl_key) or {}
        f_tbl = f_det.get(tbl_key) or {}
        if not (p_tbl.get("columns") and p_tbl.get("rows")) and (f_tbl.get("columns") and f_tbl.get("rows")):
            p_det[tbl_key] = f_tbl
            used_fallback = True
    merged["detailed"] = p_det

    merged["screener_url"] = fallback.get("source_url", "") if used_fallback else ""
    merged["source"] = (
        f"{primary_label} + Screener.in (missing fields)"
        if used_fallback
        else primary_label
    )
    return merged


class ExchangeFirstFundamentalsOrchestrator:
    """Fetches fundamentals from the active exchange first, filling only missing info from Screener.in."""

    def __init__(
        self,
        nse_client: NSEFundamentalsClient | None = None,
        screener_client: ScreenerFundamentalsClient | None = None,
    ) -> None:
        self.nse_client = nse_client or NSEFundamentalsClient()
        self.screener_client = screener_client or ScreenerFundamentalsClient()

    @staticmethod
    def _has_gaps(data: dict[str, Any]) -> bool:
        if not data.get("available"):
            return True
        ratios = data.get("ratios") or {}
        for req in ("Market Cap", "Stock P/E", "Book Value", "Dividend Yield", "ROCE", "ROE"):
            if not ratios.get(req):
                return True
        if not data.get("about"):
            return True
        det = data.get("detailed") or {}
        for tbl in ("quarterly_results", "profit_loss", "balance_sheet"):
            if not (det.get(tbl) or {}).get("columns"):
                return True
        return False

    async def _try_official_bse(self, symbol: str) -> dict[str, Any]:
        """Attempt official BSE quote/header API (gracefully handles 403/timeout)."""
        # Currently api.bseindia.com enforces Akamai 403 for automated clients; keep clean probe.
        return {"available": False, "source": "Official BSE"}

    async def fetch_fundamentals(
        self,
        symbol: str,
        *,
        exchange: str = "NSE",
        series: str = "EQ",
        security_name: str = "",
        close_price: float = 0.0,
    ) -> dict[str, Any]:
        ex = exchange.strip().upper()
        if ex == "NSE":
            primary = await self.nse_client.fetch_fundamentals(
                symbol,
                series=series,
                close_price=close_price,
            )
            if not self._has_gaps(primary):
                primary["screener_url"] = ""
                return primary
            fallback = await self.screener_client.fetch_fundamentals(
                symbol,
                security_name=security_name,
                close_price=close_price,
            )
            return merge_exchange_and_fallback(primary, fallback, primary_label="Official NSE")

        # BSE selected: try official BSE first, fallback to Screener.in for unavailable info
        bse_primary = await self._try_official_bse(symbol)
        fallback = await self.screener_client.fetch_fundamentals(
            symbol,
            security_name=security_name,
            close_price=close_price,
        )
        return merge_exchange_and_fallback(bse_primary, fallback, primary_label="Official BSE")
