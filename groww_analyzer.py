import argparse
import os
import time
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Iterable

import pandas as pd
import pyotp
from dotenv import load_dotenv
from growwapi import GrowwAPI
from rich.console import Console
from rich.table import Table


ROOT = Path(__file__).resolve().parent
INSTRUMENT_CSV = ROOT / "groww_instrument.csv"
INSTRUMENT_URL = "https://growwapi-assets.groww.in/instruments/instrument.csv"

console = Console()


@dataclass
class RiskConfig:
    capital: float
    risk_min: float
    risk_max: float


def money(value: Any) -> str:
    try:
        return f"Rs {float(value):,.2f}"
    except Exception:
        return "-"


def pct(value: Any) -> str:
    try:
        return f"{float(value):.2f}%"
    except Exception:
        return "-"


def load_risk(args: argparse.Namespace) -> RiskConfig:
    return RiskConfig(
        capital=float(args.capital or os.getenv("CAPITAL", "5000")),
        risk_min=float(args.risk_min or os.getenv("RISK_MIN", "50")),
        risk_max=float(args.risk_max or os.getenv("RISK_MAX", "250")),
    )


def get_access_token_from_env() -> str:
    token = os.getenv("GROWW_ACCESS_TOKEN")
    if token:
        return token

    api_key = os.getenv("GROWW_API_KEY")
    api_secret = os.getenv("GROWW_API_SECRET")
    if api_key and api_secret:
        response = GrowwAPI.get_access_token(api_key=api_key, secret=api_secret)
        return extract_access_token(response)

    totp_token = os.getenv("GROWW_TOTP_TOKEN")
    totp_secret = os.getenv("GROWW_TOTP_SECRET")
    if totp_token and totp_secret:
        totp = pyotp.TOTP(totp_secret).now()
        response = GrowwAPI.get_access_token(api_key=totp_token, totp=totp)
        return extract_access_token(response)

    raise SystemExit(
        "Missing Groww credentials. Copy .env.example to .env and set "
        "GROWW_ACCESS_TOKEN, or API key credentials, or TOTP credentials."
    )


def extract_access_token(response: Any) -> str:
    if isinstance(response, str):
        return response
    if isinstance(response, dict):
        for key in ("access_token", "token", "auth_token"):
            if response.get(key):
                return response[key]
        if isinstance(response.get("payload"), dict):
            for key in ("access_token", "token", "auth_token"):
                if response["payload"].get(key):
                    return response["payload"][key]
    raise SystemExit(f"Could not find access token in SDK response: {response}")


def client() -> GrowwAPI:
    load_dotenv(ROOT / ".env")
    return GrowwAPI(get_access_token_from_env())


def command_login(_: argparse.Namespace) -> None:
    load_dotenv(ROOT / ".env")
    token = get_access_token_from_env()
    console.print("[green]Access token generated successfully.[/green]")
    console.print("Put this in .env as GROWW_ACCESS_TOKEN if you want to reuse it today:")
    console.print(token)


def exchange_symbols(symbols: Iterable[str], exchange: str = "NSE") -> tuple[str, ...]:
    return tuple(f"{exchange}_{symbol}" for symbol in symbols if symbol)


def normalize_list(response: dict, key: str) -> list[dict]:
    payload = response.get("payload", response)
    value = payload.get(key, [])
    return value if isinstance(value, list) else []


def get_ltp_map(groww: GrowwAPI, symbols: list[str], segment: str) -> dict[str, float]:
    if not symbols:
        return {}
    result: dict[str, float] = {}
    for start in range(0, len(symbols), 45):
        batch = symbols[start : start + 45]
        response = groww.get_ltp(exchange_symbols(batch), segment=segment, timeout=10)
        payload = response.get("payload", response)
        for key, value in payload.items():
            symbol = key.replace("NSE_", "", 1)
            if value is not None:
                result[symbol] = float(value)
    return result


def command_holdings(args: argparse.Namespace) -> None:
    groww = client()
    holdings = normalize_list(groww.get_holdings_for_user(timeout=10), "holdings")
    symbols = [h.get("trading_symbol") for h in holdings if h.get("trading_symbol")]
    ltp = get_ltp_map(groww, symbols, GrowwAPI.SEGMENT_CASH)

    table = Table(title="Equity Holdings P&L")
    for col in ["Symbol", "Qty", "Avg", "LTP", "Invested", "Current", "P&L", "P&L %"]:
        table.add_column(col, justify="right" if col != "Symbol" else "left")

    total_invested = total_current = total_pnl = 0.0
    for h in holdings:
        symbol = h.get("trading_symbol") or "UNKNOWN"
        qty = float(h.get("quantity") or 0)
        avg = float(h.get("average_price") or 0)
        last = ltp.get(symbol)
        invested = qty * avg
        current = qty * last if last is not None else 0
        pnl_value = current - invested if last is not None else None
        pnl_pct = (pnl_value / invested * 100) if pnl_value is not None and invested else None
        if last is not None:
            total_invested += invested
            total_current += current
            total_pnl += pnl_value
        table.add_row(
            symbol,
            f"{qty:g}",
            money(avg),
            money(last) if last is not None else "-",
            money(invested),
            money(current) if last is not None else "-",
            money(pnl_value) if pnl_value is not None else "-",
            pct(pnl_pct),
        )

    console.print(table)
    console.print(f"Invested: [bold]{money(total_invested)}[/bold]")
    console.print(f"Current:  [bold]{money(total_current)}[/bold]")
    console.print(f"P&L:      [bold]{money(total_pnl)} ({pct(total_pnl / total_invested * 100 if total_invested else 0)})[/bold]")


def command_fno(args: argparse.Namespace) -> None:
    groww = client()
    response = groww.get_positions_for_user(segment=GrowwAPI.SEGMENT_FNO, timeout=10)
    positions = normalize_list(response, "positions")
    if not positions:
        console.print("[yellow]No F&O positions returned by Groww.[/yellow]")
        return

    symbols = [p.get("trading_symbol") for p in positions if p.get("trading_symbol")]
    ltp = get_ltp_map(groww, symbols, GrowwAPI.SEGMENT_FNO)

    table = Table(title="F&O Positions P&L")
    for col in ["Symbol", "Qty", "Net Price", "LTP", "Realised", "Unrealised", "Total P&L"]:
        table.add_column(col, justify="right" if col != "Symbol" else "left")

    total_realised = total_unrealised = 0.0
    for p in positions:
        symbol = p.get("trading_symbol")
        qty = float(p.get("quantity") or 0)
        net_price = float(p.get("net_price") or 0)
        realised = float(p.get("realised_pnl") or 0)
        last = ltp.get(symbol)
        unrealised = (last - net_price) * qty if last is not None else 0.0
        total_realised += realised
        total_unrealised += unrealised
        table.add_row(symbol, f"{qty:g}", money(net_price), money(last), money(realised), money(unrealised), money(realised + unrealised))

    console.print(table)
    console.print(f"Realised:   [bold]{money(total_realised)}[/bold]")
    console.print(f"Unrealised: [bold]{money(total_unrealised)}[/bold]")
    console.print(f"Total P&L:  [bold]{money(total_realised + total_unrealised)}[/bold]")


def ensure_instruments() -> pd.DataFrame:
    if not INSTRUMENT_CSV.exists():
        console.print("Downloading Groww instrument file...")
        pd.read_csv(INSTRUMENT_URL).to_csv(INSTRUMENT_CSV, index=False)
    return pd.read_csv(INSTRUMENT_CSV)


def nearest_nifty_options(spot: float, strikes_each_side: int = 4) -> pd.DataFrame:
    df = ensure_instruments()
    df = df[
        (df["exchange"] == "NSE")
        & (df["segment"] == "FNO")
        & (df["underlying_symbol"] == "NIFTY")
        & (df["instrument_type"].isin(["CE", "PE"]))
    ].copy()
    df["expiry_date"] = pd.to_datetime(df["expiry_date"]).dt.date
    df["strike_price"] = pd.to_numeric(df["strike_price"], errors="coerce")
    expiries = sorted(x for x in df["expiry_date"].dropna().unique() if x >= date.today())
    if not expiries:
        raise SystemExit("No current/future NIFTY expiries found in instrument file.")
    expiry = expiries[0]
    atm = round(spot / 50) * 50
    wanted = {atm + 50 * i for i in range(-strikes_each_side, strikes_each_side + 1)}
    return df[(df["expiry_date"] == expiry) & (df["strike_price"].isin(wanted))].sort_values(["strike_price", "instrument_type"])


def command_nifty(args: argparse.Namespace) -> None:
    delay = int(args.watch or 0)
    while True:
        run_nifty_once(args)
        if not delay:
            break
        time.sleep(delay)


def run_nifty_once(args: argparse.Namespace) -> None:
    groww = client()
    risk = load_risk(args)
    spot_payload = groww.get_ltp(exchange_symbols(["NIFTY"]), segment=GrowwAPI.SEGMENT_CASH, timeout=10).get("payload", {})
    spot = float(spot_payload.get("NSE_NIFTY") or spot_payload.get("NIFTY"))
    options = nearest_nifty_options(spot)
    symbols = options["trading_symbol"].tolist()
    ltp = get_ltp_map(groww, symbols, GrowwAPI.SEGMENT_FNO)

    lot_size = int(options["lot_size"].dropna().iloc[0])
    atm = round(spot / 50) * 50
    console.rule(f"NIFTY {spot:.2f} | ATM {atm} | Lot {lot_size} | Risk Max {money(risk.risk_max)}")

    table = Table(title="NIFTY Option Watch")
    for col in ["Strike", "CE", "PE", "CE 20% Risk/Lot", "PE 20% Risk/Lot"]:
        table.add_column(col, justify="right")

    for strike in sorted(options["strike_price"].unique()):
        ce = options[(options["strike_price"] == strike) & (options["instrument_type"] == "CE")]["trading_symbol"].tolist()
        pe = options[(options["strike_price"] == strike) & (options["instrument_type"] == "PE")]["trading_symbol"].tolist()
        ce_ltp = ltp.get(ce[0]) if ce else None
        pe_ltp = ltp.get(pe[0]) if pe else None
        ce_risk = ce_ltp * 0.20 * lot_size if ce_ltp else None
        pe_risk = pe_ltp * 0.20 * lot_size if pe_ltp else None
        table.add_row(f"{strike:.0f}", money(ce_ltp), money(pe_ltp), money(ce_risk), money(pe_risk))

    console.print(table)
    console.print("[bold]Rule:[/bold] buy only when the option breaks its own 5-minute high and one-lot risk is within your max risk.")
    console.print(f"With {money(risk.capital)}, skip any setup where stop-loss risk is above {money(risk.risk_max)}.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Groww analysis-only toolkit")
    parser.add_argument("--capital", type=float)
    parser.add_argument("--risk-min", type=float)
    parser.add_argument("--risk-max", type=float)
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("login")
    sub.add_parser("holdings")
    sub.add_parser("fno")
    nifty = sub.add_parser("nifty")
    nifty.add_argument("--capital", type=float)
    nifty.add_argument("--risk-min", type=float)
    nifty.add_argument("--risk-max", type=float)
    nifty.add_argument("--watch", type=int, help="Refresh every N seconds")

    args = parser.parse_args()
    commands = {
        "login": command_login,
        "holdings": command_holdings,
        "fno": command_fno,
        "nifty": command_nifty,
    }
    commands[args.command](args)


if __name__ == "__main__":
    main()
