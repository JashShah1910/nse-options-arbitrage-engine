from __future__ import annotations

from pathlib import Path

import pandas as pd

from ..config import FeedSettings


def load_latest_daily_basis(settings: FeedSettings) -> pd.DataFrame:
    basis_dir = Path(settings.daily_start_dir)
    if not basis_dir.exists():
        return pd.DataFrame()
    files = sorted(basis_dir.glob("daily_basis_*.csv"), reverse=True)
    for path in files:
        try:
            frame = pd.read_csv(path)
            if not frame.empty:
                return frame
        except Exception:
            continue
    return pd.DataFrame()
