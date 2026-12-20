from __future__ import annotations

import asyncio
import hmac
import os
import time
from contextlib import asynccontextmanager
from datetime import date

from fastapi import FastAPI, Header, HTTPException, Query
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .bse_eod import BSEEODClient
from .config import BASE_DIR, DEFAULT_EXCHANGE, default_series_for, normalize_exchange
from .fundamentals import ExchangeFirstFundamentalsOrchestrator, ScreenerFundamentalsClient
from .nse_eod import (
    NSEEODClient,
    NSEEODError,
    compute_pivot_levels,
    latest_weekday_on_or_before,
)
from .pdf_export import build_eod_pdf
from .storage import EODStorage

STATIC_DIR = BASE_DIR / "static"


class FetchDateRequest(BaseModel):
    exchange: str = DEFAULT_EXCHANGE
    trade_date: str | None = None  # YYYY-MM-DD or None for latest


def _verify_admin_pin(required_pin: str, provided_pin: str | None) -> None:
    if not required_pin:
        return
    if not provided_pin or not hmac.compare_digest(provided_pin.strip(), required_pin):
        raise HTTPException(
            status_code=401,
            detail="Admin PIN required to fetch a new date from exchange archives.",
        )


def create_app(
    storage: EODStorage | None = None,
    eod_client: NSEEODClient | None = None,
    bse_client: BSEEODClient | None = None,
    fundamentals_client: ExchangeFirstFundamentalsOrchestrator | ScreenerFundamentalsClient | None = None,
    auto_fetch_on_startup: bool = True,
    admin_pin: str | None = None,
) -> FastAPI:
    """Application factory for the Multi-Exchange (NSE & BSE) End-of-Day Equity Monitor."""
    app_storage = storage or EODStorage()
    nse_eod_client = eod_client or NSEEODClient()
    bse_eod_client = bse_client or BSEEODClient()
    fund_client = fundamentals_client or ExchangeFirstFundamentalsOrchestrator()
    clients = {"NSE": nse_eod_client, "BSE": bse_eod_client}

    fetch_locks = {"NSE": asyncio.Lock(), "BSE": asyncio.Lock()}
    last_refresh_checks = {"NSE": 0.0, "BSE": 0.0}
    resolved_pin = (
        os.environ.get("ADMIN_PIN", "").strip() if admin_pin is None else admin_pin.strip()
    )
    nifty_synced = False

    async def sync_nifty50_if_needed() -> None:
        nonlocal nifty_synced
        if nifty_synced:
            return
        nifty_synced = True
        symbols = await nse_eod_client.fetch_nifty50_symbols()
        app_storage.save_index_constituents("NIFTY50", symbols)

    async def ensure_latest_loaded(exchange: str = DEFAULT_EXCHANGE) -> str | None:
        ex = normalize_exchange(exchange)
        if ex == "NSE":
            await sync_nifty50_if_needed()
        expected_latest = latest_weekday_on_or_before().isoformat()
        dates = app_storage.get_available_dates(ex)
        newest_stored = dates[0]["trade_date"] if dates else None

        if newest_stored and newest_stored >= expected_latest:
            return newest_stored

        now_mono = time.monotonic()
        if newest_stored and (now_mono - last_refresh_checks[ex]) < 300.0:
            return newest_stored

        async with fetch_locks[ex]:
            dates = app_storage.get_available_dates(ex)
            newest_stored = dates[0]["trade_date"] if dates else None
            if newest_stored and newest_stored >= expected_latest:
                return newest_stored
            try:
                last_refresh_checks[ex] = time.monotonic()
                td, records, src_url = await clients[ex].fetch_latest_eod()
                app_storage.save_eod_batch(td.isoformat(), records, src_url, exchange=ex)
                return td.isoformat()
            except NSEEODError:
                return newest_stored

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        if auto_fetch_on_startup and not app_storage.get_available_dates("NSE"):
            asyncio.create_task(ensure_latest_loaded("NSE"))
        yield

    app = FastAPI(
        title="Indian Exchanges Monitor",
        version="3.0.0",
        lifespan=lifespan,
    )
    app.state.storage = app_storage
    app.state.eod_client = nse_eod_client
    app.state.bse_client = bse_eod_client

    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.middleware("http")
    async def disable_static_cache(request, call_next):
        response = await call_next(request)
        if request.url.path == "/" or request.url.path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        return response

    @app.get("/", include_in_schema=False)
    async def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/api/eod/dates")
    async def list_dates(exchange: str = Query(default=DEFAULT_EXCHANGE)) -> dict:
        ex = normalize_exchange(exchange)
        dates = app_storage.get_available_dates(ex)
        return {
            "exchange": ex,
            "dates": dates,
            "latest_date": dates[0]["trade_date"] if dates else None,
            "admin_pin_required": bool(resolved_pin),
        }

    @app.post("/api/eod/fetch")
    async def fetch_eod_date(
        body: FetchDateRequest | None = None,
        x_admin_pin: str | None = Header(default=None),
    ) -> dict:
        _verify_admin_pin(resolved_pin, x_admin_pin)
        ex = normalize_exchange(body.exchange if body else DEFAULT_EXCHANGE)
        requested_date = body.trade_date.strip() if body and body.trade_date else None

        async with fetch_locks[ex]:
            if ex == "NSE":
                await sync_nifty50_if_needed()
            try:
                if requested_date:
                    parsed_date = date.fromisoformat(requested_date)
                    td, records, src_url = await clients[ex].fetch_eod_for_date(parsed_date)
                else:
                    td, records, src_url = await clients[ex].fetch_latest_eod()
            except ValueError as exc:
                raise HTTPException(status_code=400, detail="Invalid date format. Use YYYY-MM-DD.") from exc
            except NSEEODError as exc:
                raise HTTPException(status_code=404, detail=str(exc)) from exc

            saved_count = app_storage.save_eod_batch(td.isoformat(), records, src_url, exchange=ex)
            return {
                "exchange": ex,
                "trade_date": td.isoformat(),
                "row_count": saved_count,
                "source_url": src_url,
                "dates": app_storage.get_available_dates(ex),
            }

    @app.get("/api/eod/summary")
    async def get_summary(
        exchange: str = Query(default=DEFAULT_EXCHANGE),
        trade_date: str | None = Query(default=None),
        series: str | None = Query(default=None),
    ) -> dict:
        ex = normalize_exchange(exchange)
        resolved_series = (series or default_series_for(ex)).upper().strip()
        target_date = trade_date or await ensure_latest_loaded(ex)
        if not target_date:
            raise HTTPException(
                status_code=503,
                detail=f"No {ex} EOD trading data is loaded yet. Click 'Load Latest EOD' to download.",
            )
        if not app_storage.has_date(target_date, ex):
            raise HTTPException(status_code=404, detail=f"{ex} data for {target_date} is not loaded yet.")

        summary = app_storage.get_exchange_summary(target_date, series=resolved_series, exchange=ex)
        summary["series_breakdown"] = app_storage.get_series_breakdown(target_date, exchange=ex)
        return summary

    @app.get("/api/eod/equities")
    async def get_equities(
        exchange: str = Query(default=DEFAULT_EXCHANGE),
        trade_date: str | None = Query(default=None),
        series: str | None = Query(default=None),
        search: str = Query(default=""),
        sort_by: str = Query(default="total_traded_qty"),
        sort_dir: str = Query(default="desc"),
        page: int = Query(default=1, ge=1),
        page_size: int = Query(default=50, ge=10, le=500),
    ) -> dict:
        ex = normalize_exchange(exchange)
        resolved_series = (series or default_series_for(ex)).upper().strip()
        target_date = trade_date or await ensure_latest_loaded(ex)
        if not target_date:
            return {"exchange": ex, "trade_date": None, "total": 0, "page": page, "page_size": page_size, "rows": []}
        return app_storage.query_eod(
            target_date,
            exchange=ex,
            series=resolved_series,
            search=search,
            sort_by=sort_by,
            sort_dir=sort_dir,
            page=page,
            page_size=page_size,
        )

    @app.get("/api/eod/symbol/{symbol}")
    async def get_symbol_detail(
        symbol: str,
        exchange: str = Query(default=DEFAULT_EXCHANGE),
        series: str | None = Query(default=None),
        limit: int = Query(default=30, ge=1, le=365),
    ) -> dict:
        ex = normalize_exchange(exchange)
        resolved_series = (series or default_series_for(ex)).upper().strip()
        history = app_storage.get_symbol_history(symbol, series=resolved_series, limit=limit, exchange=ex)
        if not history:
            raise HTTPException(
                status_code=404,
                detail=f"No {ex} EOD records found for {symbol.upper()} ({resolved_series}).",
            )
        for item in history:
            item["pivot_levels"] = compute_pivot_levels(
                item["high_price"],
                item["low_price"],
                item["close_price"],
            )
        return {"exchange": ex, "symbol": symbol.upper(), "series": resolved_series, "history": history}

    @app.get("/api/eod/fundamentals/{symbol}")
    async def get_symbol_fundamentals(
        symbol: str,
        exchange: str = Query(default=DEFAULT_EXCHANGE),
        series: str = Query(default="EQ"),
        security_name: str = Query(default=""),
        close_price: float = Query(default=0.0),
    ) -> dict:
        ex = normalize_exchange(exchange)
        sym = symbol.strip().upper()
        result = app_storage.get_cached_fundamentals(sym, exchange=ex)
        if result is None:
            if isinstance(fund_client, ExchangeFirstFundamentalsOrchestrator):
                result = await fund_client.fetch_fundamentals(
                    sym,
                    exchange=ex,
                    series=series,
                    security_name=security_name,
                    close_price=close_price,
                )
            else:
                result = await fund_client.fetch_fundamentals(
                    sym,
                    security_name=security_name,
                    close_price=close_price,
                )
            if result.get("available"):
                app_storage.save_cached_fundamentals(sym, result, exchange=ex)

        payload = dict(result)
        payload["exchange"] = ex
        if ex == "NSE":
            payload["exchange_url"] = payload.get("nse_url") or f"https://www.nseindia.com/get-quotes/equity?symbol={sym}"
            if "nse_filings" not in payload:
                payload["nse_filings"] = await fund_client.screener_client.fetch_nse_recent_filings(sym, limit=5) if isinstance(fund_client, ExchangeFirstFundamentalsOrchestrator) else await fund_client.fetch_nse_recent_filings(sym, limit=5)
        else:
            payload["exchange_url"] = payload.get("bse_url") or "https://www.bseindia.com/"
            payload["nse_filings"] = []
        return payload

    @app.get("/api/eod/export/csv")
    async def export_eod_csv(
        exchange: str = Query(default=DEFAULT_EXCHANGE),
        trade_date: str | None = Query(default=None),
        series: str | None = Query(default=None),
        search: str = Query(default=""),
        sort_by: str = Query(default="total_traded_qty"),
        sort_dir: str = Query(default="desc"),
    ) -> Response:
        ex = normalize_exchange(exchange)
        resolved_series = (series or default_series_for(ex)).upper().strip()
        target_date = trade_date or await ensure_latest_loaded(ex)
        if not target_date:
            raise HTTPException(status_code=404, detail="No trading date loaded for export.")
        csv_text = app_storage.export_csv_text(
            target_date,
            exchange=ex,
            series=resolved_series,
            search=search,
            sort_by=sort_by,
            sort_dir=sort_dir,
        )
        tag = f"{ex.lower()}_eod_{target_date}_{resolved_series}"
        return Response(
            content=csv_text,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{tag}.csv"'},
        )

    @app.get("/api/eod/export/pdf")
    async def export_eod_pdf(
        exchange: str = Query(default=DEFAULT_EXCHANGE),
        trade_date: str | None = Query(default=None),
        series: str | None = Query(default=None),
        search: str = Query(default=""),
        sort_by: str = Query(default="total_traded_qty"),
        sort_dir: str = Query(default="desc"),
    ) -> Response:
        ex = normalize_exchange(exchange)
        resolved_series = (series or default_series_for(ex)).upper().strip()
        target_date = trade_date or await ensure_latest_loaded(ex)
        if not target_date:
            raise HTTPException(status_code=404, detail="No trading date loaded for export.")
        if not app_storage.has_date(target_date, ex):
            raise HTTPException(status_code=404, detail=f"{ex} data for {target_date} is not loaded.")

        summary = app_storage.get_exchange_summary(target_date, series=resolved_series, exchange=ex)
        rows = app_storage.get_all_filtered_eod(
            target_date,
            exchange=ex,
            series=resolved_series,
            search=search,
            sort_by=sort_by,
            sort_dir=sort_dir,
        )
        pdf_bytes = build_eod_pdf(summary, rows, search=search)
        tag = f"{ex.lower()}_eod_{target_date}_{resolved_series}"
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="{tag}.pdf"'},
        )

    return app


app = create_app()
