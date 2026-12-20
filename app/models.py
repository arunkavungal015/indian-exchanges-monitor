from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any


@dataclass(slots=True)
class EquityEODRecord:
    """End-of-Day statistics for a single exchange-traded equity/security."""

    exchange: str  # NSE | BSE
    trade_date: str  # YYYY-MM-DD
    symbol: str
    series: str
    security_name: str
    isin: str
    prev_close: float
    open_price: float
    high_price: float
    low_price: float
    last_price: float
    close_price: float
    avg_price: float
    change: float
    pct_change: float
    total_traded_qty: int
    turnover_lacs: float
    no_of_trades: int
    delivery_qty: int
    delivery_pct: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
