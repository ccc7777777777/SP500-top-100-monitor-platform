"""Build the static stock dataset used by the Cloudflare Pages dashboard."""

from __future__ import annotations

import json
import math
import os
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from io import StringIO
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / "data" / "stocks.json"
WIKI_URL = "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies"


def clean_number(value):
    try:
        number = float(value)
        return number if math.isfinite(number) else None
    except (TypeError, ValueError):
        return None


def first(info, *keys):
    for key in keys:
        value = info.get(key)
        if value not in (None, ""):
            return value
    return None


def constituents() -> pd.DataFrame:
    response = requests.get(
        WIKI_URL,
        headers={"User-Agent": "StockScopeAI/1.0 (market research dashboard)"},
        timeout=30,
    )
    response.raise_for_status()
    frame = pd.read_html(StringIO(response.text), match="Symbol")[0]
    frame["Yahoo"] = frame["Symbol"].str.replace(".", "-", regex=False)
    return frame


def market_caps(frame: pd.DataFrame) -> dict[str, float]:
    """Read a public market-cap ranking, then keep only S&P 500 symbols."""
    wanted = set(frame["Yahoo"])
    caps: dict[str, float] = {}
    headers = {"User-Agent": "Mozilla/5.0 StockScopeAI/1.0"}
    # Scan enough of the global ranking to cover even the smallest S&P 500
    # constituents, then stop as soon as every constituent has a market cap.
    for page in range(1, 31):
        response = requests.get(
            f"https://companiesmarketcap.com/page/{page}/", headers=headers, timeout=30
        )
        response.raise_for_status()
        soup = BeautifulSoup(response.text, "html.parser")
        for row in soup.select("table tbody tr"):
            code = row.select_one(".company-code")
            cap_cell = row.select_one("td[data-sort]")
            cells = row.select("td")
            if not code or len(cells) < 4:
                continue
            rank_tag = code.select_one(".rank")
            if rank_tag:
                rank_tag.decompose()
            symbol = code.get_text(strip=True).replace(".", "-")
            try:
                cap = float(cells[3].get("data-sort"))
            except (TypeError, ValueError):
                continue
            if symbol in wanted:
                caps[symbol] = cap
        if len(caps) >= len(wanted):
            break
    return caps


def yahoo_chart(symbol: str) -> dict:
    """Use Yahoo's public chart endpoint; it does not require a crumb/cookie."""
    try:
        response = requests.get(
            f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}",
            params={"range": "1y", "interval": "1d", "events": "div,splits"},
            headers={"User-Agent": "Mozilla/5.0 StockScopeAI/1.0"}, timeout=20,
        )
        response.raise_for_status()
        result = response.json()["chart"]["result"][0]
        meta = result["meta"]
        closes = result["indicators"]["quote"][0]["close"]
        prices = pd.Series([value for value in closes if value is not None], dtype=float)
        returns = prices.pct_change().dropna()
        if len(returns) < 30 or returns.std() == 0:
            sharpe = None
        else:
            sharpe = clean_number(((returns.mean() - 0.04 / 252) / returns.std()) * math.sqrt(252))
        return {
            "price": clean_number(meta.get("regularMarketPrice")),
            "exchange": meta.get("fullExchangeName") or meta.get("exchangeName"),
            "currency": meta.get("currency") or "USD",
            "sharpe": sharpe,
        }
    except Exception:
        return {}


def sec_value(facts: dict, tags: tuple[str, ...], instant: bool = False):
    """Return the latest annual 10-K USD value for the first available US-GAAP tag."""
    us_gaap = facts.get("facts", {}).get("us-gaap", {})
    for tag in tags:
        units = us_gaap.get(tag, {}).get("units", {}).get("USD", [])
        annual = [x for x in units if x.get("form") == "10-K" and x.get("val") is not None]
        if not annual:
            continue
        if instant:
            annual.sort(key=lambda x: x.get("end", ""), reverse=True)
        else:
            annual = [x for x in annual if x.get("fp") == "FY"] or annual
            annual.sort(key=lambda x: (x.get("fy", 0), x.get("end", "")), reverse=True)
        return clean_number(annual[0]["val"])
    return None


def sec_financials(cik) -> dict:
    try:
        response = requests.get(
            f"https://data.sec.gov/api/xbrl/companyfacts/CIK{int(cik):010d}.json",
            headers={"User-Agent": os.getenv("SEC_USER_AGENT", "StockScopeAI research contact@example.com")},
            timeout=30,
        )
        response.raise_for_status()
        facts = response.json()
        assets = sec_value(facts, ("Assets",), True)
        equity = sec_value(facts, ("StockholdersEquity", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"), True)
        revenue = sec_value(facts, ("RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues", "SalesRevenueNet"))
        profit = sec_value(facts, ("NetIncomeLoss", "ProfitLoss"))
        debt = sec_value(facts, ("LongTermDebtAndFinanceLeaseObligations", "LongTermDebt"), True)
        liabilities = sec_value(facts, ("Liabilities", "LiabilitiesAndStockholdersEquity"), True)
        return {"totalAssets": assets, "netAssets": equity, "revenue": revenue,
                "profit": profit, "debt": debt, "liabilities": liabilities}
    except Exception:
        return {}


def stock_record(row, cap: float, rank: int) -> dict:
    symbol = row["Yahoo"]
    chart = yahoo_chart(symbol)
    financials = sec_financials(row.get("CIK"))
    equity = financials.get("netAssets")
    profit = financials.get("profit")
    debt = financials.get("debt")
    leverage_value = debt if debt is not None else financials.get("liabilities")
    record = {
        "rank": rank,
        "ticker": row["Symbol"],
        "yahooTicker": symbol,
        "company": row["Security"],
        "sector": row["GICS Sector"],
        "subIndustry": row["GICS Sub-Industry"],
        "exchange": chart.get("exchange") or "US listed",
        "currency": chart.get("currency") or "USD",
        "price": chart.get("price"),
        "marketCap": clean_number(cap),
        # Keep negative P/E values for loss-making companies; only zero or
        # unavailable earnings make the ratio incalculable.
        "pe": clean_number(cap / profit) if profit is not None and profit != 0 else None,
        "priceToBook": clean_number(cap / equity) if equity and equity > 0 else None,
        "debtToEquity": clean_number(leverage_value / equity) if leverage_value is not None and equity and equity > 0 else None,
        "debtToEquityMethod": "total debt / equity" if debt is not None else "total liabilities / equity proxy",
        "totalAssets": financials.get("totalAssets"),
        "netAssets": equity,
        "revenue": financials.get("revenue"),
        "profit": profit,
        "sharpe": chart.get("sharpe"),
        "website": None,
        "summary": None,
        "isin": None,
        "segments": {
            "status": "Annual report review required",
            "note": "Yahoo Finance does not provide standardized business/geographic segment assets, net assets, revenue and profit."
        },
        "sourceUrl": f"https://finance.yahoo.com/quote/{symbol}",
    }
    return record


def main():
    frame = constituents()
    caps = market_caps(frame)
    ranked = frame.copy()
    ranked["MarketCap"] = ranked["Yahoo"].map(caps)
    ranked = ranked.sort_values("MarketCap", ascending=False, na_position="last").head(500)

    jobs = [(rank, row) for rank, (_, row) in enumerate(ranked.iterrows(), start=1)]
    records = []
    with ThreadPoolExecutor(max_workers=int(os.getenv("YF_WORKERS", "8"))) as pool:
        futures = {
            pool.submit(stock_record, row, row["MarketCap"], rank): (rank, row["Yahoo"])
            for rank, row in jobs
        }
        for future in as_completed(futures):
            rank, symbol = futures[future]
            try:
                records.append(future.result())
                print(f"[{len(records):03}/{len(jobs)}] {symbol}", flush=True)
            except Exception as exc:
                print(f"Skipped {symbol}: {exc}", flush=True)
    records.sort(key=lambda item: item["rank"])

    payload = {
        "asOf": datetime.now(timezone.utc).isoformat(),
        "methodology": "S&P 500 constituents ranked by latest available market capitalization; top 500 selected.",
        "riskFreeRate": 0.04,
        "sources": ["Yahoo Finance", "Wikipedia S&P 500 constituents"],
        "stocks": records,
    }
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Wrote {len(records)} stocks to {OUTPUT}")


if __name__ == "__main__":
    main()

