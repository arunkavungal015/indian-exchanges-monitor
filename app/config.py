from __future__ import annotations

from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
EXPORTS_DIR = DATA_DIR / "exports"
DB_PATH = DATA_DIR / "nse_eod.db"

SUPPORTED_EXCHANGES = ("NSE", "BSE")
DEFAULT_EXCHANGE = "NSE"
DEFAULT_SERIES = "EQ"


def normalize_exchange(exchange: str | None) -> str:
    """Normalize exchange code to NSE or BSE (defaulting to NSE)."""
    token = (exchange or DEFAULT_EXCHANGE).strip().upper()
    return token if token in SUPPORTED_EXCHANGES else DEFAULT_EXCHANGE


def default_series_for(exchange: str) -> str:
    """Return default series filter for the given exchange."""
    return "EQ" if normalize_exchange(exchange) == "NSE" else "ALL"


SERIES_DESCRIPTIONS: dict[str, dict[str, str]] = {
    "NSE": {
        "ALL": "All Products",
        "EQ": "Normal Equity",
        "BE": "Trade-to-Trade Equity (Compulsory Delivery)",
        "SM": "Small and Medium Enterprise Equity",
        "ST": "Small and Medium Enterprise Trade-to-Trade",
        "BZ": "Surveillance Trade-to-Trade Equity",
        "SZ": "Surveillance Small and Medium Enterprise",
        "GS": "Government Securities",
        "GB": "Government Bonds",
        "IV": "Infrastructure and Real Estate Investment Trusts",
        "RR": "Rights Entitlement and Special Settlement",
        "E1": "Debenture and Bond Series E1",
        "N1": "Non-Convertible Debenture Series N1",
        "P1": "Preference Share and Debt Series P1",
    },
    "BSE": {
        "ALL": "All Products",
        "A": "Group A — Large and Most Liquid Equities",
        "B": "Group B — Standard Rolling Equities",
        "T": "Group T — Trade-to-Trade (Compulsory Delivery)",
        "X": "Group X — Exchange-Exclusive Rolling Equities",
        "XT": "Group XT — Exchange-Exclusive Trade-to-Trade",
        "M": "Group M — Small and Medium Enterprise Equity",
        "MT": "Group MT — Small and Medium Enterprise Trade-to-Trade",
        "Z": "Group Z — Surveillance and Non-Compliant",
        "ZP": "Group ZP — Surveillance Special Settlement",
        "F": "Group F — Fixed Income and Corporate Bonds",
        "G": "Group G — Government Securities",
        "E": "Group E — Exchange-Traded Funds and Special",
        "IF": "Group IF — Infrastructure Investment Trusts",
        "MS": "Group MS — Institutional Small and Medium Enterprise",
        "TS": "Group TS — Trade-to-Trade Small and Medium Enterprise",
        "P": "Group P — Physical and Special Settlement",
        "R": "Group R — Rights Entitlements",
    },
}


def format_series_label(exchange: str, series: str) -> str:
    """Return a plain-English description for an NSE or BSE series/group code."""
    ex = normalize_exchange(exchange)
    code = (series or "").strip().upper()
    return SERIES_DESCRIPTIONS.get(ex, {}).get(code, f"Category {code}" if code else "All Securities")
