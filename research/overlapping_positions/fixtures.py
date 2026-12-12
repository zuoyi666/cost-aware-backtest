"""Synthetic portfolios shared by the tests and the accounting experiment."""

import numpy as np
import pandas as pd

from src.execution.costs import apply_transaction_costs
from src.execution.delay import resolve_execution_fills
from src.portfolio.construction import construct_target_weights

EXECUTION = {
    "delay_bars": 1,
    "holding_period_bars": 5,
    "entry_price": "open",
    "exit_price": "close",
}


def _market(n_assets=20, n_bars=600, seed=0, drift=None):
    rng = np.random.default_rng(seed)
    assets = [f"A{i:02d}" for i in range(n_assets)]
    stamps = pd.bdate_range("2020-01-01", periods=n_bars)
    returns = rng.normal(0.0, 0.01, (n_bars, n_assets)) + (0.0 if drift is None else drift)
    close = 100.0 * np.cumprod(1.0 + returns, axis=0)
    open_ = np.vstack([close[0], close[:-1]])
    market = pd.DataFrame(
        {
            "timestamp": np.repeat(stamps, n_assets),
            "asset": assets * n_bars,
            "open": open_.ravel(),
            "close": close.ravel(),
            "volume": 1e6,
            "adv": 1e6,
            "spread_bps": 4.0,
            "volatility_20d": 0.01,
        }
    )
    return market, assets, stamps, returns


def _signals(assets, stamps, values):
    return pd.DataFrame(
        {
            "timestamp": np.repeat(stamps, len(assets)),
            "asset": assets * len(stamps),
            "signal_value": np.tile(values, len(stamps)),
            "signal_name": "s",
            "signal_version": "v1",
            "horizon": "5",
            "source": "test",
        }
    )


def _run(market, signals, costs=None):
    weights = construct_target_weights(
        signals, {"top_n": 4, "min_assets": 8, "gross_leverage": 1.0}, 5
    )
    fills = apply_transaction_costs(
        resolve_execution_fills(weights, market, EXECUTION), costs or {}
    )
    return weights, fills
