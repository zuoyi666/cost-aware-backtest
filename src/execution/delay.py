from __future__ import annotations

from typing import Any, Dict

import numpy as np
import pandas as pd


def resolve_execution_fills(
    weights_df: pd.DataFrame,
    market_df: pd.DataFrame,
    execution_cfg: Dict[str, Any],
) -> pd.DataFrame:
    """Turn target weights into fills: enter `delay_bars` bars after the signal bar, exit after
    `holding_period_bars` bars.

    Timestamps mark bars. A signal stamped with bar t may use information up to the end of
    bar t, so the default `delay_bars: 1` enters at the next bar's open; `delay_bars: 0` would
    trade on the signal's own bar and is only safe if the signal is known before that bar opens.

    Fills whose entry or exit price is missing (a halt, a delisting, a gap in the data) are
    dropped; their number is kept in `fills.attrs["dropped_missing_price"]` and reported in the
    run's diagnostics, because a dropped exit can hide a loss and unbalances the long-short book.
    """
    if weights_df.empty:
        return pd.DataFrame()

    delay_bars = int(execution_cfg.get("delay_bars", 1))
    holding_period_bars = int(execution_cfg.get("holding_period_bars", 1))
    entry_price_field = execution_cfg.get("entry_price", "open")
    exit_price_field = execution_cfg.get("exit_price", "close")

    schedule = pd.Index(sorted(market_df["timestamp"].drop_duplicates().tolist()))
    if schedule.empty:
        raise ValueError("Market data contains no timestamps.")

    fills = weights_df.copy()
    signal_bar_index = schedule.searchsorted(fills["signal_timestamp"])
    fills["signal_bar_index"] = signal_bar_index
    fills = fills[fills["signal_bar_index"] < len(schedule)].copy()
    if fills.empty:
        return fills

    fills["entry_bar_index"] = fills["signal_bar_index"] + delay_bars
    fills["exit_bar_index"] = fills["entry_bar_index"] + max(holding_period_bars, 1) - 1
    fills = fills[fills["exit_bar_index"] < len(schedule)].copy()
    if fills.empty:
        return fills

    fills["entry_timestamp"] = schedule.take(fills["entry_bar_index"].to_numpy())
    fills["exit_timestamp"] = schedule.take(fills["exit_bar_index"].to_numpy())
    fills["holding_period_bars"] = holding_period_bars

    entry_columns = ["timestamp", "asset", entry_price_field, "spread_bps", "adv", "volume", "volatility_20d"]
    exit_columns = ["timestamp", "asset", exit_price_field, "spread_bps"]

    entry_market = market_df[entry_columns].rename(
        columns={
            "timestamp": "entry_timestamp",
            entry_price_field: "entry_price",
            "spread_bps": "entry_spread_bps",
            "adv": "entry_adv",
            "volume": "entry_volume",
            "volatility_20d": "entry_volatility_20d",
        }
    )
    # Treat supplied and estimated liquidity/risk values alike. Today's
    # completed volume and close cannot price today's opening trade.
    entry_market = entry_market.sort_values(["asset", "entry_timestamp"]).reset_index(drop=True)
    impact_inputs = ["entry_adv", "entry_volatility_20d"]
    entry_market[impact_inputs] = entry_market.groupby("asset", sort=False)[impact_inputs].shift(1)

    exit_market = market_df[exit_columns].rename(
        columns={
            "timestamp": "exit_timestamp",
            exit_price_field: "exit_price",
            "spread_bps": "exit_spread_bps",
        }
    )

    fills = fills.merge(entry_market, on=["entry_timestamp", "asset"], how="left", validate="many_to_one")
    fills = fills.merge(exit_market, on=["exit_timestamp", "asset"], how="left", validate="many_to_one")
    fills["entry_price"] = pd.to_numeric(fills["entry_price"], errors="coerce")
    fills["exit_price"] = pd.to_numeric(fills["exit_price"], errors="coerce")
    scheduled = len(fills)
    fills = fills.dropna(subset=["entry_price", "exit_price"]).copy()
    dropped = scheduled - len(fills)
    if fills.empty:
        fills.attrs["dropped_missing_price"] = dropped
        return fills

    fills["realized_return"] = fills["exit_price"] / fills["entry_price"] - 1.0
    fills["gross_pnl"] = fills["target_weight"] * fills["realized_return"]
    fills["turnover"] = 2.0 * fills["target_weight"].abs()
    fills["entry_adv"] = fills["entry_adv"].fillna(0.0)
    fills["entry_volatility_20d"] = fills["entry_volatility_20d"].fillna(0.0)
    fills["entry_spread_bps"] = fills["entry_spread_bps"].fillna(0.0)
    fills["exit_spread_bps"] = fills["exit_spread_bps"].fillna(0.0)
    fills["bar_gap"] = fills["entry_bar_index"] - fills["signal_bar_index"]

    fills = fills.sort_values(["entry_timestamp", "asset"]).reset_index(drop=True)
    fills.attrs["dropped_missing_price"] = dropped
    return fills
