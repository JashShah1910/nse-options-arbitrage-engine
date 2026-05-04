from __future__ import annotations

from dataclasses import dataclass

from .config import Settings


@dataclass
class ChargeBreakdown:
    brokerage: float
    exchange_txn: float
    sebi_fee: float
    stamp_duty: float
    stt: float
    gst: float

    @property
    def total(self) -> float:
        return self.brokerage + self.exchange_txn + self.sebi_fee + self.stamp_duty + self.stt + self.gst


class IndiaChargeModel:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.charges = settings.capital.get("charges", {})

    def estimate_for_legs(self, legs: list[dict]) -> ChargeBreakdown:
        brokerage_per_order = float(self.charges.get("brokerage_per_order", 20.0))
        option_exchange_txn_rate = float(self.charges.get("option_exchange_txn_rate", 0.00035))
        futures_exchange_txn_rate = float(self.charges.get("futures_exchange_txn_rate", 0.00002))
        equity_exchange_txn_rate = float(self.charges.get("equity_exchange_txn_rate", 0.00003))
        sebi_rate = float(self.charges.get("sebi_turnover_rate", 0.000001))
        gst_rate = float(self.charges.get("gst_rate", 0.18))

        brokerage = 0.0
        exchange_txn = 0.0
        sebi_fee = 0.0
        stamp_duty = 0.0
        stt = 0.0

        for leg in legs:
            qty = float(leg.get("quantity", 0))
            price = float(leg.get("price", 0.0))
            turnover = qty * price
            side = str(leg.get("side", "")).upper()
            asset_type = self._asset_type(leg)

            brokerage += brokerage_per_order
            sebi_fee += turnover * sebi_rate

            if asset_type == "OPTION":
                exchange_txn += turnover * option_exchange_txn_rate
                if side == "BUY":
                    stamp_duty += turnover * 0.00003
                if side == "SELL":
                    stt += turnover * 0.001
            elif asset_type == "FUTURE":
                exchange_txn += turnover * futures_exchange_txn_rate
                if side == "BUY":
                    stamp_duty += turnover * 0.00002
                if side == "SELL":
                    stt += turnover * 0.0002
            else:
                exchange_txn += turnover * equity_exchange_txn_rate
                if side == "BUY":
                    stamp_duty += turnover * 0.00015
                else:
                    stt += turnover * 0.001

        gst = gst_rate * (brokerage + exchange_txn + sebi_fee)
        return ChargeBreakdown(
            brokerage=brokerage,
            exchange_txn=exchange_txn,
            sebi_fee=sebi_fee,
            stamp_duty=stamp_duty,
            stt=stt,
            gst=gst,
        )

    def _asset_type(self, leg: dict) -> str:
        exchange = str(leg.get("exchange", "")).upper()
        asset_type = str(leg.get("asset_type", "")).upper()
        symbol = str(leg.get("symbol", "")).upper()
        if asset_type:
            return asset_type
        if exchange == "NSE_EQ":
            return "EQUITY"
        if "FUT" in symbol:
            return "FUTURE"
        if any(token in symbol for token in ("CE", "PE")):
            return "OPTION"
        return "EQUITY"
