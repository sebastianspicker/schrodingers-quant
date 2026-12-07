"""Loader for a Binance BTC/EUR 4h candle file (workstation research, no Docker).

The candle file is a gzip-compressed CSV with the columns of
`sq.live.candles.COLUMNS` (`date` as `%Y-%m-%dT%H:%M:%SZ`); the user supplies
its path (ADR-0002: Binance is the proxy for Kraken, validated by
`proxy_check`).

The file is validated on load with the same rules as the forward candle
archive, except that one known gap (Binance maintenance, 2020-02-19) is
tolerated because Freqtrade's backtest ran over the same rows.
"""

import gzip
from pathlib import Path

import numpy as np
import pandas as pd

from sq.live.candles import COLUMNS, CandleError

STEP = pd.Timedelta("4h")
KNOWN_GAPS = {pd.Timestamp("2020-02-19T16:00:00Z")}


def load_candles(path: Path) -> pd.DataFrame:
    if not Path(path).is_file():
        raise FileNotFoundError(f"candle file not found: {path} (pass a gzip CSV of 4h candles)")
    with gzip.open(path, "rt") as handle:
        candles = pd.read_csv(handle)
    if not set(COLUMNS).issubset(candles.columns):
        raise CandleError(f"{path.name}: expected columns {COLUMNS}")
    candles["date"] = pd.to_datetime(candles["date"], utc=True, format="%Y-%m-%dT%H:%M:%SZ")
    candles = candles[COLUMNS].reset_index(drop=True)
    dates = candles["date"]
    if not dates.is_monotonic_increasing or dates.duplicated().any():
        raise CandleError(f"{path.name}: timestamps must be unique and increasing")
    if (dates != dates.dt.floor(STEP)).any():
        raise CandleError(f"{path.name}: timestamps are not aligned to 4h")
    prices = candles[["open", "high", "low", "close"]]
    if not (prices > 0).all().all() or not np.isfinite(prices).all().all():
        raise CandleError(f"{path.name}: prices must be finite and positive")
    if (candles["high"] < prices.max(axis=1)).any() or (candles["low"] > prices.min(axis=1)).any():
        raise CandleError(f"{path.name}: invalid OHLC bounds")
    gaps = dates[1:][(dates.diff().iloc[1:] != STEP).to_numpy()]
    unexpected = set(gaps) - KNOWN_GAPS
    if unexpected:
        raise CandleError(f"{path.name}: unexpected gaps at {sorted(unexpected)[:3]}")
    return candles
