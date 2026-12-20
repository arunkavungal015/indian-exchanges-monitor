# NSE Exchange Monitor — End-of-Day Equities

A Python + FastAPI web application that downloads **real NSE End-of-Day (EOD) Equity statistics** directly from official NSE Archives (`nsearchives.nseindia.com`), stores them in SQLite, and presents an interactive Exchange Monitor dashboard.

## Features

- **Real NSE EOD Data (All Traded Equities)**: Fetches `sec_bhavdata_full_{DDMMYYYY}.csv` merged with `BhavCopy_NSE_CM_0_0_0_{YYYYMMDD}_F_0000.csv.zip` (adds ISIN and full Security Name).
- **Market Breadth & Exchange KPIs**: Advances / Declines / Unchanged breadth bar, total traded volume, total exchange turnover (₹ Crores), total trades, and average delivery %.
- **Market Movers**: Top Gainers, Top Losers, Most Active by Turnover, Most Active by Volume, and Highest Delivery %.
- **Full Equities Screener**: Search by symbol, security name, or ISIN; filter by series (`EQ`, `ALL`, `BE`, `SM`, etc.); sort by any column; paginate across 3,500+ securities.
- **Stock Detail Modal & CSV Export**: Click any row for OHLC range, average trade size, delivery metrics, multi-day cached history, and 1-click CSV download.

## Run Locally

```powershell
cd C:\Users\arunk\.gemini\antigravity\scratch\nse-time-sales-streamer
.\run.ps1
```

Open: `http://127.0.0.1:8000`

## Run Tests

```powershell
.\.venv\Scripts\pytest.exe -v
```
