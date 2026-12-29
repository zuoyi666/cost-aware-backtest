from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from src.utils.signal_schema import _read_tabular

REQUIRED_MARKET_COLUMNS = ["timestamp", "asset", "open", "close"]


def validate_market_data_schema(df: pd.DataFrame) -> pd.DataFrame:
    """Prepare one quote per asset and bar.

    ADV and volatility are end-of-bar observations. Fill resolution lags
    both by one observation per asset, including user-supplied estimates.
    """
    missing = [column for column in REQUIRED_MARKET_COLUMNS if column not in df.columns]
    if missing:
        raise ValueError(f"Missing required market data columns: {missing}")

    out = df.copy()
    out["timestamp"] = pd.to_datetime(out["timestamp"], utc=False).dt.tz_localize(None)
    out = out.dropna(subset=["timestamp", "asset"]).copy()
    out["asset"] = out["asset"].astype(str).str.strip()
    if out.duplicated(["timestamp", "asset"]).any():
        raise ValueError("Duplicate market data key (timestamp, asset).")
    # A missing quote cannot erase a scheduled bar. A known open remains
    # executable even if the close is missing. Resolve each side separately.
    for field in ("open", "close"):
        price = pd.to_numeric(out[field], errors="coerce")
        out[field] = price.where(np.isfinite(price) & (price > 0))
    out = out.sort_values(["asset", "timestamp"]).reset_index(drop=True)

    for name in ("volume", "adv", "spread_bps", "volatility_20d"):
        out[name] = pd.to_numeric(out[name], errors="coerce") if name in out else float("nan")
    out["spread_bps"] = out["spread_bps"].fillna(0.0)

    # These windows are in observed bars. They represent 20 days only
    # for daily inputs. Missing observations do not count as zero returns.
    groups = out.groupby("asset", sort=False)
    if out["adv"].isna().any():
        volume_mean = groups["volume"].transform(lambda x: x.rolling(20, min_periods=1).mean())
        out["adv"] = out["adv"].fillna(volume_mean)
    if out["volatility_20d"].isna().any():
        returns = groups["close"].pct_change(fill_method=None)
        volatility = returns.groupby(out["asset"], sort=False).transform(
            lambda x: x.rolling(20, min_periods=2).std(ddof=1)
        )
        out["volatility_20d"] = out["volatility_20d"].fillna(volatility)
    out["volume"] = out["volume"].fillna(0.0)

    return out.sort_values(["timestamp", "asset"]).reset_index(drop=True)


def load_market_data_frame(path: str | Path, file_format: str = "auto") -> pd.DataFrame:
    return validate_market_data_schema(_read_tabular(path, file_format=file_format))


def filter_market_data_frame(
    df: pd.DataFrame,
    start: str | None = None,
    end: str | None = None,
) -> pd.DataFrame:
    out = df.copy()
    if start:
        out = out[out["timestamp"] >= pd.Timestamp(start)]
    if end:
        out = out[out["timestamp"] <= pd.Timestamp(end)]
    return out.sort_values(["timestamp", "asset"]).reset_index(drop=True)
