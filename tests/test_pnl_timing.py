"""Check the day of each gain or loss independently of aggregate volatility."""

import numpy as np
import pandas as pd
import pytest

from research.overlapping_positions.fixtures import EXECUTION, _market, _signals, _run
from src.execution.costs import apply_transaction_costs
from src.execution.delay import resolve_execution_fills
from src.portfolio.construction import construct_target_weights
from src.validation.metrics import build_portfolio_timeseries


def _daily(fills, market):
    frame, _ = build_portfolio_timeseries(fills, market)
    return frame.set_index("timestamp").gross_pnl


def test_single_price_shock():
    market, assets, days, _ = _market(n_bars=25)
    market[["open", "close"]] = 100.0
    long = market.asset == assets[-1]
    market.loc[long & (market.timestamp >= days[9]), "close"] = 92.0
    market.loc[long & (market.timestamp > days[9]), "open"] = 92.0
    _, fills = _run(market, _signals(assets, days, np.arange(len(assets))))
    expected = pd.Series(0.0, index=days[1:])
    expected.loc[days[9]] = -0.01  # 12.5% long, down 8%
    pd.testing.assert_series_equal(
        _daily(fills, market), expected, check_names=False, check_freq=False, atol=1e-14, rtol=0
    )


@pytest.fixture
def changing_book():
    market, assets, days, _ = _market(n_bars=50)
    signals = _signals(assets, days, np.arange(len(assets)))
    signals["signal_value"] = np.random.default_rng(42).standard_normal(len(signals))
    _, fills = _run(market, signals)
    # Independent ledger. Sum held shares by asset before applying price changes.
    # This fixture opens at yesterday's close, with fills exiting at today's close.
    prices = market.pivot(index="timestamp", columns="asset", values="close")
    expected = pd.Series(0.0, index=days[1:])
    changes = prices.diff()
    for day in expected.index:
        active = fills[(fills.entry_timestamp <= day) & (day <= fills.exit_timestamp)]
        shares = (active.target_weight / active.entry_price).groupby(active.asset).sum()
        expected[day] = shares.dot(changes.loc[day, shares.index])
    return _daily(fills, market), expected


def _check_path(actual, expected):
    pd.testing.assert_series_equal(
        actual, expected, check_names=False, check_freq=False, atol=1e-14, rtol=0
    )


def test_daily_pnl_alignment(changing_book):
    _check_path(*changing_book)


def test_shifted_pnl_detection(changing_book):
    actual, expected = changing_book
    _check_path(actual, expected)
    with pytest.raises(AssertionError):
        _check_path(actual.shift(1, fill_value=0.0), expected)


def test_one_day_holding_equivalence():
    market, assets, days, _ = _market(n_bars=30)
    signals = _signals(assets, days, np.arange(len(assets)))
    weights = construct_target_weights(signals, {"top_n": 4}, 1)
    cfg = dict(EXECUTION, holding_period_bars=1)
    fills = apply_transaction_costs(resolve_execution_fills(weights, market, cfg), {})
    assert len(fills) == 8 * (len(days) - 1)
    _check_path(_daily(fills, market), fills.groupby("exit_timestamp").gross_pnl.sum())
