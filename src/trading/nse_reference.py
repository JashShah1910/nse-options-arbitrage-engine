from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path
from io import BytesIO
import zipfile

import pandas as pd
import requests


BASE_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
    "Accept": "*/*",
    "Accept-Language": "en-US,en;q=0.9",
}


@dataclass
class DownloadedFile:
    source_url: str
    output_path: str


class NSEReferenceDataClient:
    FO_MARKET_LOTS_URL = "https://nsearchives.nseindia.com/content/fo/fo_mktlots.csv"
    QTY_FREEZE_URL = "https://nsearchives.nseindia.com/content/fo/qtyfreeze.csv"

    def __init__(self) -> None:
        self.session = requests.Session()
        self.session.trust_env = False
        self.session.headers.update(BASE_HEADERS)

    def fetch_fo_market_lots(self) -> pd.DataFrame:
        frame = pd.read_csv(BytesIO(self._get(self.FO_MARKET_LOTS_URL)))
        frame.columns = [col.strip() for col in frame.columns]
        frame["SYMBOL"] = frame["SYMBOL"].astype(str).str.strip().str.upper()
        frame["UNDERLYING"] = frame["UNDERLYING"].astype(str).str.strip().str.upper()
        frame = frame.loc[frame["SYMBOL"].ne("SYMBOL")].copy()
        return frame.reset_index(drop=True)

    def fetch_qty_freeze(self) -> pd.DataFrame:
        frame = pd.read_csv(BytesIO(self._get(self.QTY_FREEZE_URL)))
        frame.columns = [col.strip() for col in frame.columns]
        frame["SYMBOL"] = frame["SYMBOL"].astype(str).str.strip().str.upper()
        return frame

    def fetch_daily_derivatives_bhavcopy(self, trading_day: date) -> pd.DataFrame:
        mon_upper = trading_day.strftime("%b").upper()
        day_token = trading_day.strftime("%d%b%Y").upper()
        url_candidates = [
            f"https://nsearchives.nseindia.com/content/historical/DERIVATIVES/{trading_day:%Y}/{mon_upper}/fo{day_token}bhav.csv.zip",
            f"https://nsearchives.nseindia.com/content/historical/DERIVATIVES/{trading_day:%Y}/{mon_upper}/fo{day_token}bhav.csv",
        ]
        return self._fetch_first_csv(url_candidates)

    def fetch_daily_open_interest(self, trading_day: date) -> pd.DataFrame:
        candidates = [
            f"https://nsearchives.nseindia.com/content/nsccl/fao_participant_oi_{trading_day:%d%m%Y}.csv",
            f"https://nsearchives.nseindia.com/content/nsccl/fao_participant_oi_{trading_day:%d%m%Y}.xls",
            f"https://nsearchives.nseindia.com/content/fo/fao_participant_oi_{trading_day:%d%m%Y}.csv",
        ]
        return self._fetch_first_csv(candidates)

    def fetch_historical_meta_symbols(self, instrument: str) -> list[str]:
        url = f"https://www.nseindia.com/api/historicalOR/meta/foCPV/symbolv2?instrument={instrument}"
        response = self.session.get(url, timeout=30)
        response.raise_for_status()
        payload = response.json()
        return [str(item).strip().upper() for item in payload.get("symbols", [])]

    def build_instrument_master(self) -> pd.DataFrame:
        fo_lots = self.fetch_fo_market_lots()
        qty_freeze = self.fetch_qty_freeze()

        lot_columns = [column for column in fo_lots.columns if column not in {"UNDERLYING", "SYMBOL"}]
        fo_lots["LOT_SIZE"] = (
            fo_lots[lot_columns]
            .replace("", pd.NA)
            .bfill(axis=1)
            .iloc[:, 0]
        )
        fo_lots["LOT_SIZE"] = pd.to_numeric(fo_lots["LOT_SIZE"], errors="coerce")

        frames = []
        for instrument in ["FUTIDX", "FUTSTK", "OPTIDX", "OPTSTK"]:
            symbols = self.fetch_historical_meta_symbols(instrument)
            if not symbols:
                continue
            frames.append(pd.DataFrame({"SYMBOL": symbols, "INSTRUMENT_TYPE": instrument}))

        meta = pd.concat(frames, ignore_index=True).drop_duplicates() if frames else pd.DataFrame(columns=["SYMBOL", "INSTRUMENT_TYPE"])
        merged = meta.merge(fo_lots[["SYMBOL", "UNDERLYING", "LOT_SIZE"]], on="SYMBOL", how="left")
        merged = merged.merge(qty_freeze[["SYMBOL", "VOL_FRZ_QTY"]], on="SYMBOL", how="left")
        merged["SEGMENT_TYPE"] = merged["INSTRUMENT_TYPE"].apply(lambda value: "INDEX" if "IDX" in str(value) else "EQUITY")
        merged["ACTIVE_FNO"] = merged["LOT_SIZE"].notna()
        merged = merged.sort_values(["INSTRUMENT_TYPE", "SYMBOL"]).reset_index(drop=True)
        return merged

    def save_reference_bundle(self, output_dir: Path) -> list[DownloadedFile]:
        output_dir.mkdir(parents=True, exist_ok=True)
        files = []
        fo_path = output_dir / "fo_mktlots.csv"
        fo_frame = self.fetch_fo_market_lots()
        fo_frame.to_csv(fo_path, index=False)
        files.append(DownloadedFile(source_url=self.FO_MARKET_LOTS_URL, output_path=str(fo_path)))

        qty_path = output_dir / "qtyfreeze.csv"
        qty_frame = self.fetch_qty_freeze()
        qty_frame.to_csv(qty_path, index=False)
        files.append(DownloadedFile(source_url=self.QTY_FREEZE_URL, output_path=str(qty_path)))

        master_path = output_dir / "fo_instrument_master.csv"
        master = self.build_instrument_master()
        master.to_csv(master_path, index=False)
        files.append(DownloadedFile(source_url="NSE reference bundle", output_path=str(master_path)))
        return files

    def _fetch_first_csv(self, candidates: list[str]) -> pd.DataFrame:
        last_error = None
        for url in candidates:
            try:
                content = self._get(url)
                if url.lower().endswith(".zip"):
                    with zipfile.ZipFile(BytesIO(content)) as archive:
                        name = next(item for item in archive.namelist() if item.lower().endswith(".csv"))
                        with archive.open(name) as handle:
                            return pd.read_csv(handle)
                if url.lower().endswith(".xls"):
                    return pd.read_html(BytesIO(content))[0]
                return pd.read_csv(BytesIO(content))
            except Exception as exc:
                last_error = exc
                continue
        raise RuntimeError(f"Unable to fetch NSE report from candidates: {candidates}. Last error: {last_error}")

    def _get(self, url: str) -> bytes:
        response = self.session.get(url, timeout=30)
        response.raise_for_status()
        return response.content
