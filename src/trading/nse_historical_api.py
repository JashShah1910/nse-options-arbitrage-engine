from __future__ import annotations

from datetime import date, datetime
from dataclasses import dataclass
from functools import lru_cache
from urllib.parse import quote

import pandas as pd
import requests


API_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
    "Accept": "application/json,*/*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.nseindia.com/report-detail/fo_eq_security",
}


@dataclass
class ContractQuery:
    instrument_type: str
    symbol: str
    year: int
    expiry_date: str
    option_type: str | None = None
    strike_price: float | None = None


class NSEHistoricalFOClient:
    BASE_URL = "https://www.nseindia.com/api/historicalOR"

    def __init__(self) -> None:
        self.session = requests.Session()
        self.session.trust_env = False
        self.session.headers.update(API_HEADERS)

    @lru_cache(maxsize=4096)
    def symbols(self, instrument_type: str) -> list[str]:
        payload = self._get_json(f"{self.BASE_URL}/meta/foCPV/symbolv2?instrument={instrument_type}")
        return [str(item).strip().upper() for item in payload.get("symbols", [])]

    @lru_cache(maxsize=8192)
    def expiries(self, instrument_type: str, symbol: str, year: int) -> list[str]:
        payload = self._get_json(
            f"{self.BASE_URL}/meta/foCPV/expireDts?instrument={instrument_type}&symbol={quote(symbol)}&year={year}"
        )
        return [str(item).strip().upper() for item in payload.get("expiresDts", [])]

    def contract_history(self, query: ContractQuery, from_date: date, to_date: date) -> pd.DataFrame:
        params = {
            "from": from_date.strftime("%d-%m-%Y"),
            "to": to_date.strftime("%d-%m-%Y"),
            "instrumentType": query.instrument_type,
            "symbol": query.symbol,
            "year": str(query.year),
            "expiryDate": query.expiry_date,
        }
        if query.option_type:
            params["optionType"] = query.option_type
        if query.strike_price is not None:
            params["strikePrice"] = str(int(query.strike_price) if float(query.strike_price).is_integer() else query.strike_price)

        response = self.session.get(f"{self.BASE_URL}/foCPV", params=params, timeout=30)
        response.raise_for_status()
        payload = response.json()
        frame = pd.DataFrame(payload.get("data", []))
        return frame

    def nearest_expiry(self, instrument_type: str, symbol: str, trading_day: date) -> tuple[int, str] | None:
        years = [trading_day.year, trading_day.year + 1]
        expiry_candidates: list[tuple[datetime, int, str]] = []
        for year in years:
            for expiry in self.expiries(instrument_type, symbol, year):
                dt = datetime.strptime(expiry, "%d-%b-%Y")
                if dt.date() >= trading_day:
                    expiry_candidates.append((dt, year, expiry))
        if not expiry_candidates:
            return None
        expiry_candidates.sort(key=lambda item: item[0])
        _, year, expiry = expiry_candidates[0]
        return year, expiry

    def _get_json(self, url: str) -> dict:
        response = self.session.get(url, timeout=30)
        response.raise_for_status()
        return response.json()
