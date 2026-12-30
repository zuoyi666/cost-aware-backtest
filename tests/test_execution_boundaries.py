"""Small adversarial fixtures for drawdown, fill cardinality and entry-time costs."""

import numpy as np
import pandas as pd
import pytest

from src.data.market_data import validate_market_data_schema
from src.execution.costs import apply_transaction_costs
from src.execution.delay import resolve_execution_fills
from src.validation.metrics import _compute_return_stats, build_portfolio_timeseries


def _bars():
    return pd.DataFrame({
        "timestamp": pd.bdate_range("2026-03-02", periods=6),
        "asset": "AAA",
        "open": 100.0,
        "close": [100.0, 110.0, 99.0, 100.0, 100.0, 100.0],
        "volume": [5_000.0, 10_000.0, 15_000.0, 10_000.0, 10_000.0, 10_000.0],
    })


def _orders():
    return pd.DataFrame({
        "asset": ["AAA"],
        "signal_timestamp": [pd.Timestamp("2026-03-04")],
        "target_weight": [1.0],
    })


def _trade(raw):
    market = validate_market_data_schema(raw)
    fills = resolve_execution_fills(_orders(), market, {"holding_period_bars": 3})
    assert len(fills) == 1
    return apply_transaction_costs(
        fills, {"book_notional": 10_000.0, "impact_coefficient": 1.0}
    ).iloc[0]


@pytest.mark.parametrize("returns,expected", [
    ([-0.1, 0.0], -0.1),
    ([-0.1, -0.1], -0.19),
    ([0.1, -0.2], -0.2),
])
def test_drawdown_includes_initial_capital(returns, expected):
    stats = _compute_return_stats(pd.Series(returns), 252)
    assert stats["max_drawdown"] == pytest.approx(expected)


@pytest.mark.parametrize("bar", [3, 5], ids=["entry", "exit"])
def test_duplicate_bars_cannot_multiply_fills(bar):
    raw = _bars()
    with pytest.raises(ValueError, match="Duplicate"):
        validate_market_data_schema(pd.concat([raw, raw.iloc[[bar]]], ignore_index=True))
    # A caller can also supply a frame directly, bypassing the file loader.
    market = validate_market_data_schema(raw)
    with pytest.raises(ValueError):
        resolve_execution_fills(
            _orders(), pd.concat([market, market.iloc[[bar]]], ignore_index=True), {"holding_period_bars": 3}
        )


def test_repeated_orders_can_share_a_unique_quote():
    market = validate_market_data_schema(_bars())
    orders = pd.concat([_orders(), _orders()], ignore_index=True)
    fills = resolve_execution_fills(orders, market, {"holding_period_bars": 3})
    assert len(fills) == 2


@pytest.mark.parametrize("supplied", [False, True], ids=["estimated", "supplied"])
def test_open_impact_uses_only_completed_bars_of_that_asset(supplied):
    raw = _bars()
    if supplied:
        raw["adv"] = [900.0, 700.0, 10_000.0, 800.0, 600.0, 500.0]
        raw["volatility_20d"] = [0.09, 0.08, 0.02, 0.06, 0.05, 0.04]
    # The two completed close returns are +10% and -10%.
    sigma = 0.02 if supplied else np.std([0.1, -0.1], ddof=1)
    expected = sigma * np.sqrt(10_000 / (100 * 10_000))
    other = raw.assign(asset="BBB", volume=10.0, close=50.0)
    before = _trade(raw)
    raw.loc[3:, ["close", "volume"]] = [120.0, 200_000.0]
    if supplied:
        raw.loc[3:, ["adv", "volatility_20d"]] = [300_000.0, 0.4]
    # Interleave assets and reuse indices to catch frame-wide shifts or bad alignment.
    after = _trade(pd.concat([raw, other]).sample(frac=1, random_state=17))
    assert before.realized_return != after.realized_return
    for fill in [before, after]:
        assert fill.entry_adv == pytest.approx(10_000)
        assert fill.entry_volatility_20d == pytest.approx(sigma)
        assert fill.impact_cost_entry == pytest.approx(expected)
        assert fill.impact_cost_exit == pytest.approx(expected)


def test_current_volume_is_not_an_adv_fallback_during_cold_start():
    raw = _bars().assign(volatility_20d=0.1)
    raw.loc[:2, "volume"] = np.nan
    assert _trade(raw).impact_cost_entry == 0.0


def test_history_too_short_for_sample_volatility():
    raw = _bars().iloc[2:].copy()
    raw.loc[3, "close"] = 120.0
    assert _trade(raw).impact_cost_entry == 0.0


def test_rolling_estimates_exclude_older_bars_and_the_entry_bar():
    times = pd.bdate_range(end="2026-03-04", periods=22)
    recent = np.tile([0.01, -0.02], 10)
    history = pd.DataFrame({
        "asset": "AAA", "timestamp": times, "open": 100.0,
        "close": np.r_[50.0, 100.0, 100.0 * np.cumprod(1.0 + recent)],
        "volume": np.r_[300_000.0, 100_000.0, np.full(20, 1000.0)],
    })
    trade = _trade(pd.concat([history, _bars().iloc[3:]], ignore_index=True))
    assert trade.entry_adv == pytest.approx(1000)
    assert trade.entry_volatility_20d == pytest.approx(recent.std(ddof=1))


def test_unknown_entry_close_does_not_move_open_execution():
    bars = _bars()
    before = _trade(bars)
    bars.loc[3, "close"] = np.nan
    after = _trade(bars)
    assert after.entry_timestamp == before.entry_timestamp
    assert after.exit_timestamp == before.exit_timestamp
    assert after.impact_cost_entry == pytest.approx(before.impact_cost_entry)


def test_absent_open_does_not_move_the_schedule_or_hide_missing_execution():
    bars = _bars()
    bars.loc[3, "open"] = np.nan
    market = validate_market_data_schema(bars)
    fills = resolve_execution_fills(_orders(), market, {"holding_period_bars": 2})
    assert fills.empty
    assert fills.attrs["dropped_missing_price"] == 1


def test_open_only_prices_keep_marks_at_entry_until_open_exit():
    bars = _bars()
    bars["close"] = np.nan
    bars.loc[5, "open"] = 110
    market = validate_market_data_schema(bars)
    fills = resolve_execution_fills(_orders(), market, {"holding_period_bars": 3, "exit_price": "open"})
    ledger, _ = build_portfolio_timeseries(apply_transaction_costs(fills, {}), market)
    np.testing.assert_allclose(ledger.gross_pnl, [0, 0, .1])
