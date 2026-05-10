# Groww Trading Analysis Toolkit

This local toolkit uses the official `growwapi` Python SDK for analysis only. It does not place, modify, or cancel orders.

## Setup

The virtual environment and packages are already installed in `.venv`.

Copy `.env.example` to `.env`, then add your Groww API credentials or access token:

```powershell
Copy-Item .env.example .env
notepad .env
```

Groww docs say the SDK supports:

- Holdings: `get_holdings_for_user`
- F&O positions: `get_positions_for_user(segment=SEGMENT_FNO)`
- Live prices: `get_ltp`, `get_ohlc`, `get_quote`
- Margin, orders, trade book, and WebSocket feed

## Commands

Generate an access token from API key/secret or TOTP credentials:

```powershell
.\.venv\Scripts\python.exe .\groww_analyzer.py login
```

Show equity holdings P&L:

```powershell
.\.venv\Scripts\python.exe .\groww_analyzer.py holdings
```

Show F&O/options positions P&L:

```powershell
.\.venv\Scripts\python.exe .\groww_analyzer.py fno
```

Analyze live NIFTY option strikes around the current spot:

```powershell
.\.venv\Scripts\python.exe .\groww_analyzer.py nifty
```

Refresh NIFTY option analysis every 15 seconds:

```powershell
.\.venv\Scripts\python.exe .\groww_analyzer.py nifty --watch 15
```

Use a custom capital/risk limit:

```powershell
.\.venv\Scripts\python.exe .\groww_analyzer.py nifty --capital 5000 --risk-max 250
```

## Trading Discipline

For capital of `Rs 5,000`, keep normal trade risk near `Rs 100`. Use `Rs 250` only for the cleanest setup. If one lot's stop-loss risk is above your max risk, skip the trade.
