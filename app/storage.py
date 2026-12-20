from __future__ import annotations

import csv
import io
import json
import sqlite3
import threading
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from .config import DB_PATH, normalize_exchange
from .models import EquityEODRecord
from .nse_eod import FALLBACK_NIFTY50_SYMBOLS, IST

SORTABLE_COLUMNS = {
    "symbol",
    "series",
    "prev_close",
    "open_price",
    "high_price",
    "low_price",
    "close_price",
    "avg_price",
    "change",
    "pct_change",
    "total_traded_qty",
    "turnover_lacs",
    "no_of_trades",
    "delivery_qty",
    "delivery_pct",
}

CSV_COLUMNS = [
    "exchange",
    "trade_date",
    "symbol",
    "series",
    "security_name",
    "isin",
    "prev_close",
    "open_price",
    "high_price",
    "low_price",
    "last_price",
    "close_price",
    "avg_price",
    "change",
    "pct_change",
    "total_traded_qty",
    "turnover_lacs",
    "no_of_trades",
    "delivery_qty",
    "delivery_pct",
]


class EODStorage:
    """SQLite storage and query engine for NSE & BSE End-of-Day Equity statistics."""

    def __init__(self, db_path: Path = DB_PATH) -> None:
        self.db_path = db_path
        self._lock = threading.Lock()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._lock, self._connect() as conn:
            self._migrate_if_needed(conn)
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS trade_dates (
                    exchange TEXT NOT NULL,
                    trade_date TEXT NOT NULL,
                    source_url TEXT NOT NULL,
                    row_count INTEGER NOT NULL,
                    fetched_at_ist TEXT NOT NULL,
                    PRIMARY KEY (exchange, trade_date)
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS eod_records (
                    exchange TEXT NOT NULL,
                    trade_date TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    series TEXT NOT NULL,
                    security_name TEXT NOT NULL,
                    isin TEXT NOT NULL,
                    prev_close REAL NOT NULL,
                    open_price REAL NOT NULL,
                    high_price REAL NOT NULL,
                    low_price REAL NOT NULL,
                    last_price REAL NOT NULL,
                    close_price REAL NOT NULL,
                    avg_price REAL NOT NULL,
                    change REAL NOT NULL,
                    pct_change REAL NOT NULL,
                    total_traded_qty INTEGER NOT NULL,
                    turnover_lacs REAL NOT NULL,
                    no_of_trades INTEGER NOT NULL,
                    delivery_qty INTEGER NOT NULL,
                    delivery_pct REAL NOT NULL,
                    PRIMARY KEY (exchange, trade_date, symbol, series)
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_eod_ex_date_series ON eod_records(exchange, trade_date, series)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_eod_ex_symbol ON eod_records(exchange, symbol, trade_date DESC)"
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS index_constituents (
                    index_name TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    PRIMARY KEY (index_name, symbol)
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS fundamentals_cache (
                    exchange TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    fetched_at_ist TEXT NOT NULL,
                    PRIMARY KEY (exchange, symbol)
                )
                """
            )

    @staticmethod
    def _migrate_if_needed(conn: sqlite3.Connection) -> None:
        """Upgrade single-exchange schema from v1/v2 to multi-exchange schema if needed."""
        cols = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(eod_records)").fetchall()
        }
        if cols and "exchange" not in cols:
            conn.execute("ALTER TABLE eod_records RENAME TO eod_records_legacy")
            conn.execute("ALTER TABLE trade_dates RENAME TO trade_dates_legacy")
            conn.execute(
                """
                CREATE TABLE trade_dates (
                    exchange TEXT NOT NULL,
                    trade_date TEXT NOT NULL,
                    source_url TEXT NOT NULL,
                    row_count INTEGER NOT NULL,
                    fetched_at_ist TEXT NOT NULL,
                    PRIMARY KEY (exchange, trade_date)
                )
                """
            )
            conn.execute(
                """
                INSERT INTO trade_dates (exchange, trade_date, source_url, row_count, fetched_at_ist)
                SELECT 'NSE', trade_date, source_url, row_count, fetched_at_ist FROM trade_dates_legacy
                """
            )
            conn.execute(
                """
                CREATE TABLE eod_records (
                    exchange TEXT NOT NULL,
                    trade_date TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    series TEXT NOT NULL,
                    security_name TEXT NOT NULL,
                    isin TEXT NOT NULL,
                    prev_close REAL NOT NULL,
                    open_price REAL NOT NULL,
                    high_price REAL NOT NULL,
                    low_price REAL NOT NULL,
                    last_price REAL NOT NULL,
                    close_price REAL NOT NULL,
                    avg_price REAL NOT NULL,
                    change REAL NOT NULL,
                    pct_change REAL NOT NULL,
                    total_traded_qty INTEGER NOT NULL,
                    turnover_lacs REAL NOT NULL,
                    no_of_trades INTEGER NOT NULL,
                    delivery_qty INTEGER NOT NULL,
                    delivery_pct REAL NOT NULL,
                    PRIMARY KEY (exchange, trade_date, symbol, series)
                )
                """
            )
            conn.execute(
                """
                INSERT INTO eod_records
                SELECT 'NSE', trade_date, symbol, series, security_name, isin,
                       prev_close, open_price, high_price, low_price, last_price,
                       close_price, avg_price, change, pct_change, total_traded_qty,
                       turnover_lacs, no_of_trades, delivery_qty, delivery_pct
                FROM eod_records_legacy
                """
            )
            conn.execute("DROP TABLE eod_records_legacy")
            conn.execute("DROP TABLE trade_dates_legacy")

        fund_cols = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(fundamentals_cache)").fetchall()
        }
        if fund_cols and "exchange" not in fund_cols:
            conn.execute("DROP TABLE fundamentals_cache")

    def save_index_constituents(self, index_name: str, symbols: list[str]) -> None:
        """Persist index constituent symbols (e.g., NIFTY50)."""
        clean = [(index_name.upper(), s.strip().upper()) for s in symbols if s.strip()]
        if not clean:
            return
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM index_constituents WHERE index_name = ?", (index_name.upper(),))
            conn.executemany(
                "INSERT INTO index_constituents (index_name, symbol) VALUES (?, ?)",
                clean,
            )

    def get_index_constituents(self, index_name: str = "NIFTY50") -> list[str]:
        """Return stored index constituent symbols or verified fallback list."""
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT symbol FROM index_constituents WHERE index_name = ? ORDER BY symbol ASC",
                (index_name.upper(),),
            ).fetchall()
        if rows:
            return [str(r["symbol"]) for r in rows]
        return list(FALLBACK_NIFTY50_SYMBOLS)

    def get_cached_fundamentals(
        self, symbol: str, *, exchange: str = "NSE", max_age_hours: int = 12
    ) -> dict[str, Any] | None:
        """Return cached exchange-specific company fundamentals if younger than max_age_hours."""
        ex = normalize_exchange(exchange)
        sym = symbol.strip().upper()
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT payload_json, fetched_at_ist FROM fundamentals_cache WHERE exchange = ? AND symbol = ?",
                (ex, sym),
            ).fetchone()
        if not row:
            return None
        try:
            fetched_dt = datetime.fromisoformat(row["fetched_at_ist"])
            if datetime.now(IST) - fetched_dt > timedelta(hours=max_age_hours):
                return None
            payload = json.loads(row["payload_json"])
            if payload.get("available") and (
                "detailed" not in payload or "screener_url" not in payload
            ):
                return None
            return payload
        except (ValueError, TypeError):
            return None

    def save_cached_fundamentals(
        self, symbol: str, payload: dict[str, Any], *, exchange: str = "NSE"
    ) -> None:
        """Persist fetched fundamentals payload in SQLite keyed by (exchange, symbol)."""
        ex = normalize_exchange(exchange)
        sym = symbol.strip().upper()
        fetched_at = datetime.now(IST).isoformat(timespec="seconds")
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO fundamentals_cache (exchange, symbol, payload_json, fetched_at_ist)
                VALUES (?, ?, ?, ?)
                """,
                (ex, sym, json.dumps(payload, ensure_ascii=False), fetched_at),
            )

    def save_eod_batch(
        self,
        trade_date: str,
        records: list[EquityEODRecord],
        source_url: str,
        exchange: str = "NSE",
    ) -> int:
        """Replace all EOD records for an exchange + trading date atomically."""
        ex = normalize_exchange(exchange)
        fetched_at = datetime.now(IST).isoformat(timespec="seconds")
        rows = [
            (
                ex,
                r.trade_date,
                r.symbol,
                r.series,
                r.security_name,
                r.isin,
                r.prev_close,
                r.open_price,
                r.high_price,
                r.low_price,
                r.last_price,
                r.close_price,
                r.avg_price,
                r.change,
                r.pct_change,
                r.total_traded_qty,
                r.turnover_lacs,
                r.no_of_trades,
                r.delivery_qty,
                r.delivery_pct,
            )
            for r in records
        ]
        with self._lock, self._connect() as conn:
            conn.execute(
                "DELETE FROM eod_records WHERE exchange = ? AND trade_date = ?",
                (ex, trade_date),
            )
            conn.executemany(
                """
                INSERT INTO eod_records (
                    exchange, trade_date, symbol, series, security_name, isin,
                    prev_close, open_price, high_price, low_price,
                    last_price, close_price, avg_price, change, pct_change,
                    total_traded_qty, turnover_lacs, no_of_trades,
                    delivery_qty, delivery_pct
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                rows,
            )
            conn.execute(
                """
                INSERT OR REPLACE INTO trade_dates (exchange, trade_date, source_url, row_count, fetched_at_ist)
                VALUES (?, ?, ?, ?, ?)
                """,
                (ex, trade_date, source_url, len(rows), fetched_at),
            )
        return len(rows)

    def get_available_dates(self, exchange: str = "NSE") -> list[dict[str, Any]]:
        """List all cached trading dates for an exchange newest first."""
        ex = normalize_exchange(exchange)
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT exchange, trade_date, source_url, row_count, fetched_at_ist "
                "FROM trade_dates WHERE exchange = ? ORDER BY trade_date DESC",
                (ex,),
            ).fetchall()
        return [dict(r) for r in rows]

    def has_date(self, trade_date: str, exchange: str = "NSE") -> bool:
        ex = normalize_exchange(exchange)
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM trade_dates WHERE exchange = ? AND trade_date = ? LIMIT 1",
                (ex, trade_date),
            ).fetchone()
        return row is not None

    def get_series_breakdown(self, trade_date: str, exchange: str = "NSE") -> list[dict[str, Any]]:
        ex = normalize_exchange(exchange)
        order_sql = "series ASC" if ex == "BSE" else "count DESC, series ASC"
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                f"""
                SELECT series, COUNT(*) AS count
                FROM eod_records
                WHERE exchange = ? AND trade_date = ?
                GROUP BY series
                ORDER BY {order_sql}
                """,
                (ex, trade_date),
            ).fetchall()
        return [dict(r) for r in rows]

    def get_exchange_summary(
        self, trade_date: str, series: str = "EQ", exchange: str = "NSE"
    ) -> dict[str, Any]:
        """Compute market breadth, total turnover, and market movers for a trading date & product."""
        ex = normalize_exchange(exchange)
        series_clean = series.upper().strip() or ("EQ" if ex == "NSE" else "ALL")
        where_clause = "exchange = ? AND trade_date = ?"
        params: list[Any] = [ex, trade_date]
        if series_clean != "ALL":
            where_clause += " AND series = ?"
            params.append(series_clean)

        nifty_syms = self.get_index_constituents("NIFTY50")
        placeholders = ",".join("?" for _ in nifty_syms)

        with self._lock, self._connect() as conn:
            agg = conn.execute(
                f"""
                SELECT
                    COUNT(*) AS total_stocks,
                    SUM(CASE WHEN change > 0 THEN 1 ELSE 0 END) AS advances,
                    SUM(CASE WHEN change < 0 THEN 1 ELSE 0 END) AS declines,
                    SUM(CASE WHEN change = 0 THEN 1 ELSE 0 END) AS unchanged,
                    COALESCE(SUM(total_traded_qty), 0) AS total_volume,
                    COALESCE(SUM(turnover_lacs), 0.0) AS total_turnover_lacs,
                    COALESCE(SUM(no_of_trades), 0) AS total_trades,
                    COALESCE(AVG(CASE WHEN delivery_pct > 0 THEN delivery_pct END), 0.0) AS avg_delivery_pct
                FROM eod_records
                WHERE {where_clause}
                """,
                params,
            ).fetchone()

            if ex == "NSE" and series_clean in ("EQ", "ALL"):
                gainer_sql = f"""
                    SELECT * FROM eod_records
                    WHERE exchange = 'NSE' AND trade_date = ? AND series = 'EQ' AND symbol IN ({placeholders})
                      AND prev_close > 0 AND total_traded_qty > 0
                    ORDER BY pct_change DESC, turnover_lacs DESC
                    LIMIT 10
                """
                loser_sql = f"""
                    SELECT * FROM eod_records
                    WHERE exchange = 'NSE' AND trade_date = ? AND series = 'EQ' AND symbol IN ({placeholders})
                      AND prev_close > 0 AND total_traded_qty > 0
                    ORDER BY pct_change ASC, turnover_lacs DESC
                    LIMIT 10
                """
                mover_params: list[Any] = [trade_date, *nifty_syms]
            elif ex == "BSE" and series_clean == "ALL":
                has_group_a = conn.execute(
                    "SELECT 1 FROM eod_records WHERE exchange = 'BSE' AND trade_date = ? AND series = 'A' LIMIT 1",
                    (trade_date,),
                ).fetchone()
                series_cond = "AND series = 'A'" if has_group_a else ""
                gainer_sql = f"""
                    SELECT * FROM eod_records
                    WHERE exchange = 'BSE' AND trade_date = ? {series_cond}
                      AND prev_close > 0 AND total_traded_qty > 0
                    ORDER BY pct_change DESC, turnover_lacs DESC
                    LIMIT 10
                """
                loser_sql = f"""
                    SELECT * FROM eod_records
                    WHERE exchange = 'BSE' AND trade_date = ? {series_cond}
                      AND prev_close > 0 AND total_traded_qty > 0
                    ORDER BY pct_change ASC, turnover_lacs DESC
                    LIMIT 10
                """
                mover_params = [trade_date]
            else:
                # Specific product selected (e.g., GB, GS, BE, SM on NSE or B, F, G, T on BSE)
                gainer_sql = f"""
                    SELECT * FROM eod_records
                    WHERE {where_clause} AND prev_close > 0 AND total_traded_qty > 0 AND change > 0
                    ORDER BY pct_change DESC, turnover_lacs DESC
                    LIMIT 10
                """
                loser_sql = f"""
                    SELECT * FROM eod_records
                    WHERE {where_clause} AND prev_close > 0 AND total_traded_qty > 0 AND change < 0
                    ORDER BY pct_change ASC, turnover_lacs DESC
                    LIMIT 10
                """
                mover_params = list(params)

            nifty50_gainers = conn.execute(gainer_sql, mover_params).fetchall()
            nifty50_losers = conn.execute(loser_sql, mover_params).fetchall()

            # For NSE EQ/ALL or BSE ALL, show All-Exchange movers; for a specific product, scope movers to that product
            product_scoped = (ex == "NSE" and series_clean not in ("EQ", "ALL")) or (
                ex == "BSE" and series_clean != "ALL"
            )
            act_where = where_clause if product_scoped else "exchange = ? AND trade_date = ?"
            act_params = params if product_scoped else [ex, trade_date]

            most_active_turnover = conn.execute(
                f"""
                SELECT * FROM eod_records
                WHERE {act_where} AND total_traded_qty > 0
                ORDER BY turnover_lacs DESC
                LIMIT 10
                """,
                act_params,
            ).fetchall()

            most_active_volume = conn.execute(
                f"""
                SELECT * FROM eod_records
                WHERE {act_where} AND total_traded_qty > 0
                ORDER BY total_traded_qty DESC
                LIMIT 10
                """,
                act_params,
            ).fetchall()

            highest_delivery = conn.execute(
                f"""
                SELECT * FROM eod_records
                WHERE {act_where} AND total_traded_qty >= 10000 AND delivery_pct > 0
                ORDER BY delivery_pct DESC, turnover_lacs DESC
                LIMIT 10
                """,
                act_params,
            ).fetchall()

        total_lacs = float(agg["total_turnover_lacs"] or 0.0)
        return {
            "exchange": ex,
            "trade_date": trade_date,
            "series": series_clean or "ALL",
            "total_stocks": int(agg["total_stocks"] or 0),
            "advances": int(agg["advances"] or 0),
            "declines": int(agg["declines"] or 0),
            "unchanged": int(agg["unchanged"] or 0),
            "total_volume": int(agg["total_volume"] or 0),
            "total_turnover_crores": round(total_lacs / 100.0, 2),
            "total_trades": int(agg["total_trades"] or 0),
            "avg_delivery_pct": round(float(agg["avg_delivery_pct"] or 0.0), 2),
            "nifty50_gainers": [dict(r) for r in nifty50_gainers],
            "nifty50_losers": [dict(r) for r in nifty50_losers],
            "most_active_turnover": [dict(r) for r in most_active_turnover],
            "most_active_volume": [dict(r) for r in most_active_volume],
            "highest_delivery": [dict(r) for r in highest_delivery],
        }

    def query_eod(
        self,
        trade_date: str,
        *,
        exchange: str = "NSE",
        series: str = "EQ",
        search: str = "",
        sort_by: str = "total_traded_qty",
        sort_dir: str = "desc",
        page: int = 1,
        page_size: int = 50,
    ) -> dict[str, Any]:
        """Filter, sort, and paginate EOD equities for the main Exchange Monitor grid."""
        ex = normalize_exchange(exchange)
        col = sort_by if sort_by in SORTABLE_COLUMNS else "total_traded_qty"
        direction = "ASC" if sort_dir.lower() == "asc" else "DESC"
        secondary_sort = (
            ", delivery_pct DESC, symbol ASC"
            if col == "total_traded_qty"
            else ", total_traded_qty DESC, delivery_pct DESC, symbol ASC"
        )
        page = max(1, int(page))
        page_size = max(10, min(int(page_size), 500))
        offset = (page - 1) * page_size

        where_parts = ["exchange = ?", "trade_date = ?"]
        params: list[Any] = [ex, trade_date]

        series_clean = series.upper().strip()
        if series_clean and series_clean != "ALL":
            where_parts.append("series = ?")
            params.append(series_clean)

        search_clean = search.strip().upper()
        if search_clean:
            like = f"%{search_clean}%"
            where_parts.append(
                "(UPPER(symbol) LIKE ? OR UPPER(security_name) LIKE ? OR UPPER(isin) LIKE ?)"
            )
            params.extend([like, like, like])

        where_sql = " AND ".join(where_parts)
        with self._lock, self._connect() as conn:
            total_row = conn.execute(
                f"SELECT COUNT(*) AS cnt FROM eod_records WHERE {where_sql}",
                params,
            ).fetchone()
            total = int(total_row["cnt"] if total_row else 0)

            rows = conn.execute(
                f"""
                SELECT * FROM eod_records
                WHERE {where_sql}
                ORDER BY {col} {direction}{secondary_sort}
                LIMIT ? OFFSET ?
                """,
                [*params, page_size, offset],
            ).fetchall()

        return {
            "exchange": ex,
            "trade_date": trade_date,
            "total": total,
            "page": page,
            "page_size": page_size,
            "rows": [dict(r) for r in rows],
        }

    def get_symbol_history(
        self,
        symbol: str,
        series: str = "EQ",
        limit: int = 30,
        exchange: str = "NSE",
    ) -> list[dict[str, Any]]:
        """Return multi-day EOD history for a stock across cached dates."""
        ex = normalize_exchange(exchange)
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM eod_records
                WHERE exchange = ? AND symbol = ? AND series = ?
                ORDER BY trade_date DESC
                LIMIT ?
                """,
                (ex, symbol.upper().strip(), series.upper().strip(), max(1, min(limit, 365))),
            ).fetchall()
        return [dict(r) for r in rows]

    def get_all_filtered_eod(
        self,
        trade_date: str,
        *,
        exchange: str = "NSE",
        series: str = "EQ",
        search: str = "",
        sort_by: str = "total_traded_qty",
        sort_dir: str = "desc",
    ) -> list[dict[str, Any]]:
        """Return all filtered EOD equities ordered for CSV/PDF export."""
        ex = normalize_exchange(exchange)
        col = sort_by if sort_by in SORTABLE_COLUMNS else "total_traded_qty"
        direction = "ASC" if sort_dir.lower() == "asc" else "DESC"
        secondary_sort = (
            ", delivery_pct DESC, symbol ASC"
            if col == "total_traded_qty"
            else ", total_traded_qty DESC, delivery_pct DESC, symbol ASC"
        )

        where_parts = ["exchange = ?", "trade_date = ?"]
        params: list[Any] = [ex, trade_date]
        series_clean = series.upper().strip()
        if series_clean and series_clean != "ALL":
            where_parts.append("series = ?")
            params.append(series_clean)
        search_clean = search.strip().upper()
        if search_clean:
            like = f"%{search_clean}%"
            where_parts.append(
                "(UPPER(symbol) LIKE ? OR UPPER(security_name) LIKE ? OR UPPER(isin) LIKE ?)"
            )
            params.extend([like, like, like])

        where_sql = " AND ".join(where_parts)
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM eod_records WHERE {where_sql} ORDER BY {col} {direction}{secondary_sort}",
                params,
            ).fetchall()
        return [dict(r) for r in rows]

    def export_csv_text(
        self,
        trade_date: str,
        *,
        exchange: str = "NSE",
        series: str = "EQ",
        search: str = "",
        sort_by: str = "total_traded_qty",
        sort_dir: str = "desc",
    ) -> str:
        """Export filtered EOD equities as CSV."""
        rows = self.get_all_filtered_eod(
            trade_date,
            exchange=exchange,
            series=series,
            search=search,
            sort_by=sort_by,
            sort_dir=sort_dir,
        )
        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=CSV_COLUMNS, extrasaction="ignore")
        writer.writeheader()
        for r in rows:
            writer.writerow(r)
        return buf.getvalue()
