from __future__ import annotations

import asyncio
import xml.etree.ElementTree as ET
from datetime import datetime
from typing import Any
from urllib.parse import quote_plus

import httpx

NSE_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.nseindia.com/",
}


def _to_float(val: Any) -> float | None:
    try:
        if val is None or val == "" or val == "-":
            return None
        return float(str(val).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def _fmt_cr(val_cr: float | None, decimals: int = 0) -> str:
    if val_cr is None:
        return "--"
    if decimals == 0:
        return f"{int(round(val_cr)):,}"
    return f"{val_cr:,.{decimals}f}"


def _parse_nse_date(date_str: str) -> datetime:
    for fmt in ("%d-%b-%Y", "%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(date_str.strip(), fmt)
        except ValueError:
            continue
    return datetime.min


def parse_nse_xbrl_bytes(xml_bytes: bytes) -> dict[str, dict[str, float]]:
    """Parse SEBI IND-AS XBRL XML into OneD (quarter), FourD (annual/YTD), and OneI (balance sheet) dicts."""
    root = ET.fromstring(xml_bytes)
    buckets: dict[str, dict[str, float]] = {"OneD": {}, "FourD": {}, "OneI": {}}
    # Track rounding scale if declared (defaults to Rupees -> divide by 1e7 for Crores)
    for elem in root:
        cid = elem.attrib.get("contextRef", "")
        if cid not in buckets or not elem.text:
            continue
        tag = elem.tag.split("}")[-1]
        num = _to_float(elem.text)
        if num is None:
            continue
        # Keep first non-zero or latest value cleanly
        if tag not in buckets[cid]:
            buckets[cid][tag] = num
    return buckets


def _cr(bucket: dict[str, float], *tags: str, default: float = 0.0) -> float:
    """Return value in INR Crores from XBRL Rupees tag(s)."""
    for t in tags:
        if t in bucket:
            return bucket[t] / 1e7
    return default


def _sum_cr(bucket: dict[str, float], *tags: str) -> float:
    return sum(bucket[t] / 1e7 for t in tags if t in bucket)


def _extract_pnl_column(bucket: dict[str, float]) -> dict[str, float]:
    sales = _cr(bucket, "RevenueFromOperations", "Income")
    other_inc = _cr(bucket, "OtherIncome")
    expenses = _cr(bucket, "Expenses")
    interest = _cr(bucket, "FinanceCosts")
    dep = _cr(bucket, "DepreciationDepletionAndAmortisationExpense")
    op_profit = sales - expenses + interest + dep
    opm = round((op_profit / sales) * 100.0, 1) if sales > 0 else 0.0
    pbt = _cr(bucket, "ProfitBeforeTax", "ProfitBeforeExceptionalItemsAndTax")
    tax = _cr(bucket, "TaxExpense")
    tax_pct = round((tax / pbt) * 100.0, 1) if pbt > 0 else 0.0
    net_profit = _cr(
        bucket,
        "ProfitLossForPeriod",
        "ProfitLossForPeriodFromContinuingOperations",
        "ProfitOrLossAttributableToOwnersOfParent",
    )
    eps = 0.0
    for eps_tag in (
        "BasicEarningsLossPerShareFromContinuingAndDiscontinuedOperations",
        "BasicEarningsLossPerShareFromContinuingOperations",
    ):
        if eps_tag in bucket:
            eps = bucket[eps_tag]
            break

    return {
        "sales": round(sales, 2),
        "expenses": round(expenses - interest - dep, 2),
        "op_profit": round(op_profit, 2),
        "opm_pct": opm,
        "other_income": round(other_inc, 2),
        "interest": round(interest, 2),
        "depreciation": round(dep, 2),
        "pbt": round(pbt, 2),
        "tax_pct": tax_pct,
        "net_profit": round(net_profit, 2),
        "eps": round(eps, 2),
    }


def _extract_bs_column(one_i: dict[str, float], four_d: dict[str, float]) -> dict[str, float]:
    eq_cap = _cr(one_i, "EquityShareCapital") or _cr(four_d, "PaidUpValueOfEquityShareCapital")
    reserves = _cr(one_i, "OtherEquity") or _cr(four_d, "ReserveExcludingRevaluationReserves")
    total_equity = _cr(one_i, "Equity") or (
        _cr(one_i, "EquityAttributableToOwnersOfParent") + _cr(one_i, "NonControllingInterest")
    ) or (eq_cap + reserves)
    eq_owners = _cr(one_i, "EquityAttributableToOwnersOfParent") or (eq_cap + reserves) or total_equity
    borrowings = _sum_cr(one_i, "BorrowingsNoncurrent", "BorrowingsCurrent")
    total_assets = _cr(one_i, "Assets")
    total_liab = _cr(one_i, "Liabilities")
    other_liab = max(0.0, total_liab - borrowings) if total_liab > 0 else max(0.0, total_assets - total_equity - borrowings)
    fixed_assets = _sum_cr(one_i, "PropertyPlantAndEquipment", "OtherIntangibleAssets", "Goodwill", "InvestmentProperty")
    cwip = _sum_cr(one_i, "CapitalWorkInProgress", "IntangibleAssetsUnderDevelopment")
    investments = _sum_cr(one_i, "NoncurrentInvestments", "CurrentInvestments", "InvestmentsAccountedForUsingEquityMethod")
    other_assets = max(0.0, total_assets - fixed_assets - cwip - investments)

    return {
        "eq_cap": round(eq_cap, 2),
        "reserves": round(reserves, 2),
        "total_equity": round(total_equity, 2),
        "eq_owners": round(eq_owners, 2),
        "borrowings": round(borrowings, 2),
        "other_liab": round(other_liab, 2),
        "total_liab_eq": round(total_assets or (total_equity + borrowings + other_liab), 2),
        "fixed_assets": round(fixed_assets, 2),
        "cwip": round(cwip, 2),
        "investments": round(investments, 2),
        "other_assets": round(other_assets, 2),
        "total_assets": round(total_assets, 2),
    }


def _dedup_filings(rows: list[dict[str, Any]], max_count: int) -> list[dict[str, Any]]:
    """Select Consolidated filings preferentially (falling back to Non-Consolidated) per period end date."""
    by_date: dict[str, dict[str, Any]] = {}
    for row in rows:
        xbrl = str(row.get("xbrl") or "").strip()
        to_date = str(row.get("toDate") or "").strip()
        if not xbrl or not to_date or not xbrl.lower().endswith(".xml"):
            continue
        existing = by_date.get(to_date)
        is_cons = str(row.get("consolidated") or "").strip().lower() == "consolidated"
        if existing is None:
            by_date[to_date] = row
        elif is_cons and str(existing.get("consolidated") or "").strip().lower() != "consolidated":
            by_date[to_date] = row

    ordered = sorted(by_date.values(), key=lambda r: _parse_nse_date(str(r.get("toDate") or "")), reverse=True)
    return list(reversed(ordered[:max_count]))


class NSEFundamentalsClient:
    """Fetches equity fundamentals, shareholding, and XBRL financial statements directly from NSE."""

    def __init__(self, timeout: float = 15.0) -> None:
        self.timeout = timeout

    async def fetch_fundamentals(
        self,
        symbol: str,
        *,
        series: str = "EQ",
        close_price: float = 0.0,
    ) -> dict[str, Any]:
        sym = symbol.strip().upper()
        ser = (series or "EQ").strip().upper()
        if ser == "ALL":
            ser = "EQ"
        if not sym:
            return {"available": False}

        headers = {**NSE_HEADERS, "Referer": f"https://www.nseindia.com/get-quotes/equity?symbol={quote_plus(sym)}"}

        async with httpx.AsyncClient(headers=headers, timeout=self.timeout, follow_redirects=True) as client:
            quote_task = client.get(
                f"https://www.nseindia.com/api/NextApi/apiClient/GetQuoteApi"
                f"?functionName=getSymbolData&marketType=N&series={quote_plus(ser)}&symbol={quote_plus(sym)}"
            )
            sh_task = client.get(
                f"https://www.nseindia.com/api/corporate-share-holdings-master?index=equities&symbol={quote_plus(sym)}"
            )
            q_res_task = client.get(
                f"https://www.nseindia.com/api/corporates-financial-results?index=equities&symbol={quote_plus(sym)}&period=Quarterly"
            )
            a_res_task = client.get(
                f"https://www.nseindia.com/api/corporates-financial-results?index=equities&symbol={quote_plus(sym)}&period=Annual"
            )
            quote_resp, sh_resp, q_resp, a_resp = await asyncio.gather(
                quote_task, sh_task, q_res_task, a_res_task, return_exceptions=True
            )

            # Parse GetQuoteApi
            ratios: dict[str, str] = {}
            sector = ""
            industry = ""
            issued_size = 0.0
            mcap_cr: float | None = None
            pe_num: float | None = None
            cmp_val = close_price

            if isinstance(quote_resp, httpx.Response) and quote_resp.status_code == 200:
                try:
                    eq_list = (quote_resp.json() or {}).get("equityResponse") or []
                    if eq_list:
                        q0 = eq_list[0]
                        meta = q0.get("metaData") or {}
                        ti = q0.get("tradeInfo") or {}
                        pi = q0.get("priceInfo") or {}
                        si = q0.get("secInfo") or {}

                        if cmp_val <= 0:
                            cmp_val = _to_float(meta.get("closePrice")) or _to_float(ti.get("lastPrice")) or 0.0
                        total_mcap = _to_float(ti.get("totalMarketCap"))
                        if total_mcap and total_mcap > 0:
                            mcap_cr = total_mcap / 1e7
                            ratios["Market Cap"] = f"₹ {_fmt_cr(mcap_cr)} Cr."
                        if cmp_val > 0:
                            ratios["Current Price"] = f"₹ {_fmt_cr(cmp_val, 2)}"
                        yh = _to_float(pi.get("yearHigh"))
                        yl = _to_float(pi.get("yearLow"))
                        if yh and yl:
                            ratios["High / Low"] = f"₹ {_fmt_cr(yh)} / {_fmt_cr(yl)}"
                        pe_num = _to_float(si.get("pdSymbolPe"))
                        if pe_num and pe_num > 0:
                            ratios["Stock P/E"] = f"{pe_num:.2f}"
                        fv = _to_float(ti.get("faceValue"))
                        if fv and fv > 0:
                            ratios["Face Value"] = f"₹ {fv:g}"
                        issued_size = _to_float(ti.get("issuedSize")) or 0.0
                        sector = str(si.get("industryInfo") or si.get("sector") or "").strip()
                        industry = str(si.get("basicIndustry") or "").strip()
                except Exception:
                    pass

            # Parse Shareholding
            shareholding_quarter = ""
            shareholding: dict[str, str] = {}
            if isinstance(sh_resp, httpx.Response) and sh_resp.status_code == 200:
                try:
                    sh_rows = sh_resp.json()
                    if isinstance(sh_rows, list) and sh_rows:
                        latest_sh = sh_rows[0]
                        shareholding_quarter = str(latest_sh.get("date") or "")
                        pr = _to_float(latest_sh.get("pr_and_prgrp"))
                        pub = _to_float(latest_sh.get("public_val"))
                        if pr is not None:
                            shareholding["Promoters"] = f"{pr:.2f}%"
                        if pub is not None:
                            shareholding["Public"] = f"{pub:.2f}%"
                except Exception:
                    pass

            # Parse Quarterly & Annual filing metadata + fetch XBRL XMLs
            q_filings: list[dict[str, Any]] = []
            a_filings: list[dict[str, Any]] = []
            nse_filings: list[dict[str, str]] = []
            if isinstance(q_resp, httpx.Response) and q_resp.status_code == 200:
                try:
                    q_raw = q_resp.json()
                    if isinstance(q_raw, list):
                        for row in q_raw[:5]:
                            nse_filings.append(
                                {
                                    "filing_date": str(row.get("filingDate") or ""),
                                    "period": f"{row.get('fromDate') or ''} to {row.get('toDate') or ''}".strip(),
                                    "basis": str(row.get("consolidated") or ""),
                                    "quarter": str(row.get("relatingTo") or ""),
                                    "xbrl_url": str(row.get("xbrl") or ""),
                                }
                            )
                        q_filings = _dedup_filings(q_raw, 8)
                except Exception:
                    pass

            if isinstance(a_resp, httpx.Response) and a_resp.status_code == 200:
                try:
                    a_raw = a_resp.json()
                    if isinstance(a_raw, list):
                        a_filings = _dedup_filings(a_raw, 5)
                except Exception:
                    pass

            async def _get_xbrl(url: str) -> dict[str, dict[str, float]] | None:
                try:
                    resp = await client.get(url)
                    if resp.status_code == 200:
                        return parse_nse_xbrl_bytes(resp.content)
                except Exception:
                    pass
                return None

            q_xbrls, a_xbrls = await asyncio.gather(
                asyncio.gather(*[_get_xbrl(str(f["xbrl"])) for f in q_filings]),
                asyncio.gather(*[_get_xbrl(str(f["xbrl"])) for f in a_filings]),
            )

        # Build Quarterly Table (Last 8 Quarters)
        q_cols: list[str] = []
        q_parsed: list[dict[str, float]] = []
        for f, x in zip(q_filings, q_xbrls):
            if x and x.get("OneD"):
                dt = _parse_nse_date(str(f.get("toDate") or ""))
                q_cols.append(dt.strftime("%b %Y") if dt != datetime.min else str(f.get("toDate")))
                q_parsed.append(_extract_pnl_column(x["OneD"]))

        # Build Annual P&L and Balance Sheet Tables (Last 5 Years)
        a_cols: list[str] = []
        a_pnl: list[dict[str, float]] = []
        a_bs: list[dict[str, float]] = []
        for f, x in zip(a_filings, a_xbrls):
            if not x:
                continue
            four_d = x.get("FourD") or x.get("OneD") or {}
            one_i = x.get("OneI") or {}
            if not four_d:
                continue
            dt = _parse_nse_date(str(f.get("toDate") or ""))
            a_cols.append(dt.strftime("%b %Y") if dt != datetime.min else str(f.get("toDate")))
            a_pnl.append(_extract_pnl_column(four_d))
            a_bs.append(_extract_bs_column(one_i, four_d))

        # Compute TTM from latest 4 quarters
        ttm_pnl: dict[str, float] | None = None
        if len(q_parsed) >= 4:
            last4 = q_parsed[-4:]
            ttm_sales = round(sum(p["sales"] for p in last4), 2)
            ttm_exp = round(sum(p["expenses"] for p in last4), 2)
            ttm_op = round(sum(p["op_profit"] for p in last4), 2)
            ttm_oi = round(sum(p["other_income"] for p in last4), 2)
            ttm_int = round(sum(p["interest"] for p in last4), 2)
            ttm_dep = round(sum(p["depreciation"] for p in last4), 2)
            ttm_pbt = round(sum(p["pbt"] for p in last4), 2)
            ttm_np = round(sum(p["net_profit"] for p in last4), 2)
            ttm_eps = round(sum(p["eps"] for p in last4), 2)
            ttm_pnl = {
                "sales": ttm_sales,
                "expenses": ttm_exp,
                "op_profit": ttm_op,
                "opm_pct": round((ttm_op / ttm_sales) * 100.0, 1) if ttm_sales > 0 else 0.0,
                "other_income": ttm_oi,
                "interest": ttm_int,
                "depreciation": ttm_dep,
                "pbt": ttm_pbt,
                "tax_pct": round(((ttm_pbt - ttm_np) / ttm_pbt) * 100.0, 1) if ttm_pbt > 0 else 0.0,
                "net_profit": ttm_np,
                "eps": ttm_eps,
            }

        def _build_pnl_table(cols: list[str], items: list[dict[str, float]]) -> dict[str, Any]:
            if not cols:
                return {"columns": [], "rows": []}
            specs = [
                ("Sales", "sales", 0, ""),
                ("Expenses", "expenses", 0, ""),
                ("Operating Profit", "op_profit", 0, ""),
                ("OPM %", "opm_pct", 1, "%"),
                ("Other Income", "other_income", 0, ""),
                ("Interest", "interest", 0, ""),
                ("Depreciation", "depreciation", 0, ""),
                ("Profit before tax", "pbt", 0, ""),
                ("Tax %", "tax_pct", 1, "%"),
                ("Net Profit", "net_profit", 0, ""),
                ("EPS in Rs", "eps", 2, ""),
            ]
            rows = []
            for label, key, dec, suffix in specs:
                rows.append({"label": label, "values": [f"{_fmt_cr(p[key], dec)}{suffix}" for p in items]})
            return {"columns": cols, "rows": rows}

        def _build_bs_table(cols: list[str], items: list[dict[str, float]]) -> dict[str, Any]:
            if not cols:
                return {"columns": [], "rows": []}
            specs = [
                ("Equity Capital", "eq_cap"),
                ("Reserves", "reserves"),
                ("Total Equity", "total_equity"),
                ("Borrowings", "borrowings"),
                ("Other Liabilities", "other_liab"),
                ("Total Liabilities", "total_liab_eq"),
                ("Fixed Assets", "fixed_assets"),
                ("CWIP", "cwip"),
                ("Investments", "investments"),
                ("Other Assets", "other_assets"),
                ("Total Assets", "total_assets"),
            ]
            return {
                "columns": cols,
                "rows": [{"label": label, "values": [_fmt_cr(b[key]) for b in items]} for label, key in specs],
            }

        quarterly_table = _build_pnl_table(q_cols, q_parsed)
        pl_cols = list(a_cols) + (["TTM"] if ttm_pnl else [])
        pl_items = list(a_pnl) + ([ttm_pnl] if ttm_pnl else [])
        pl_table = _build_pnl_table(pl_cols, pl_items)
        bs_table = _build_bs_table(a_cols, a_bs)

        # Compute Book Value, P/B, ROE, ROE 3Y, ROCE, EPS TTM, Trailing P/E, 1Y Fwd P/E, PEG, MCap/Sales
        price_to_book: float | None = None
        if a_bs and issued_size > 0 and a_bs[-1]["eq_owners"] > 0:
            bv = (a_bs[-1]["eq_owners"] * 1e7) / issued_size
            if bv > 0:
                ratios["Book Value"] = f"₹ {_fmt_cr(bv)}"
                if cmp_val > 0:
                    price_to_book = round(cmp_val / bv, 2)

        roe_vals: list[float] = []
        for pnl_row, bs_row in zip(a_pnl, a_bs):
            if bs_row["total_equity"] > 0 and pnl_row["net_profit"] != 0:
                roe_vals.append((pnl_row["net_profit"] / bs_row["total_equity"]) * 100.0)
        if roe_vals:
            ratios["ROE"] = f"{roe_vals[-1]:.2f} %"
        roe_3y_str = f"{sum(roe_vals[-3:]) / len(roe_vals[-3:]):.2f}%" if roe_vals else None

        if a_pnl and a_bs:
            cap_emp = a_bs[-1]["total_equity"] + a_bs[-1]["borrowings"]
            ebit = a_pnl[-1]["pbt"] + a_pnl[-1]["interest"]
            if cap_emp > 0:
                ratios["ROCE"] = f"{(ebit / cap_emp) * 100.0:.2f} %"

        eps_ttm = ttm_pnl["eps"] if ttm_pnl else (a_pnl[-1]["eps"] if a_pnl else None)
        trailing_pe = round(cmp_val / eps_ttm, 2) if (cmp_val > 0 and eps_ttm and eps_ttm > 0) else pe_num

        # Profit growth CAGR (3Y or available span) & TTM growth
        g_cagr: float | None = None
        if len(a_pnl) >= 2:
            lookback = min(3, len(a_pnl) - 1)
            np_start = a_pnl[-1 - lookback]["net_profit"]
            np_end = a_pnl[-1]["net_profit"]
            if np_start > 0 and np_end > 0:
                g_cagr = (((np_end / np_start) ** (1.0 / lookback)) - 1.0) * 100.0

        g_ttm: float | None = None
        if ttm_pnl and a_pnl and a_pnl[-1]["net_profit"] > 0 and ttm_pnl["net_profit"] > 0:
            g_ttm = ((ttm_pnl["net_profit"] / a_pnl[-1]["net_profit"]) - 1.0) * 100.0

        peg = round(trailing_pe / g_cagr, 2) if (trailing_pe and trailing_pe > 0 and g_cagr and g_cagr > 0) else None
        fwd_growth = g_ttm if (g_ttm is not None and g_ttm > -90) else g_cagr
        fwd_pe_1y = (
            round(trailing_pe / (1.0 + fwd_growth / 100.0), 2)
            if (trailing_pe and trailing_pe > 0 and fwd_growth is not None and (1.0 + fwd_growth / 100.0) > 0)
            else None
        )
        ttm_sales = ttm_pnl["sales"] if ttm_pnl else (a_pnl[-1]["sales"] if a_pnl else None)
        mcap_to_sales = round(mcap_cr / ttm_sales, 2) if (mcap_cr and ttm_sales and ttm_sales > 0) else None

        available = bool(ratios or quarterly_table["columns"] or pl_table["columns"])
        return {
            "available": available,
            "source": "Official NSE",
            "source_url": f"https://www.nseindia.com/get-quotes/equity?symbol={sym}",
            "nse_url": f"https://www.nseindia.com/get-quotes/equity?symbol={sym}",
            "bse_url": "",
            "ratios": ratios,
            "price_to_book": price_to_book,
            "sector": sector,
            "industry": industry,
            "about": "",
            "shareholding_quarter": shareholding_quarter,
            "shareholding": shareholding,
            "pros": [],
            "cons": [],
            "nse_filings": nse_filings,
            "detailed": {
                "metrics": {
                    "cmp": round(cmp_val, 2) if cmp_val > 0 else None,
                    "pe": pe_num or trailing_pe,
                    "market_cap": ratios.get("Market Cap", ""),
                    "roe_3y": roe_3y_str,
                    "eps_ttm": round(eps_ttm, 2) if eps_ttm is not None else None,
                    "trailing_pe": trailing_pe,
                    "fwd_pe_1y": fwd_pe_1y,
                    "fwd_pe_growth_basis": (
                        f"{fwd_growth:.0f}% TTM" if fwd_growth == g_ttm and g_ttm is not None
                        else (f"{fwd_growth:.0f}% {min(3, len(a_pnl) - 1)}Y CAGR" if fwd_growth is not None else None)
                    ),
                    "peg": peg,
                    "mcap_to_sales": mcap_to_sales,
                },
                "quarterly_results": quarterly_table,
                "profit_loss": pl_table,
                "balance_sheet": bs_table,
            },
        }
