"""Audit daily P&L across opening gaps and check when trading costs enter the book."""

import numpy as np
import pandas as pd
import pytest

from research.overlapping_positions.fixtures import EXECUTION, _market, _run, _signals
from src.execution.costs import apply_transaction_costs
from src.execution.delay import resolve_execution_fills
from src.validation.metrics import build_portfolio_timeseries


def _ledger(market, weights, holding_days, costs):
    execution = dict(EXECUTION, holding_period_bars=holding_days)
    fills = resolve_execution_fills(weights, market, execution)
    assert len(fills) == len(weights)
    daily, _ = build_portfolio_timeseries(apply_transaction_costs(fills, costs), market)
    return daily.set_index("timestamp")


def test_costs_land_on_entry_and_exit_days():
    """Flat prices isolate the two cost events. Their sum alone cannot detect delays."""
    market, assets, days, _ = _market(n_assets=1, n_bars=4)
    market[["open", "close"]] = 100.0
    market["spread_bps"] = [12.0, 2.0, 6.0, 8.0]
    weights = pd.DataFrame({"signal_timestamp": days[:1], "asset": assets, "target_weight": [1.0]})
    costs = {"commission_bps": 1.0, "slippage_bps": 3.0}
    daily = _ledger(market, weights, holding_days=3, costs=costs)

    # Entry and exit pay different half-spreads. Nothing is paid on the middle day.
    expected_bps = {
        "commission_cost": [1, 0, 1],
        "slippage_cost": [3, 0, 3],
        "spread_cost": [1, 0, 4],
        "impact_cost": [0, 0, 0],
        "total_cost": [5, 0, 8],
        "gross_pnl": [0, 0, 0],
        "net_pnl": [-5, 0, -8],
    }
    assert daily.index.equals(days[1:])
    for name, expected in expected_bps.items():
        np.testing.assert_allclose(daily[name] * 1e4, expected, rtol=0, atol=1e-12, err_msg=name)


@pytest.mark.parametrize("side", [1, -1], ids=["long", "short"])
def test_opening_fill_does_not_inherit_the_overnight_gap(side):
    market, assets, days, _ = _market(n_assets=1, n_bars=4)
    market["open"] = [100.0, 100.0, 95.0, 97.0]
    market["close"] = [100.0, 100.0, 97.0, 97.0]
    market["spread_bps"] = 0.0
    capital = 1000.0
    # Carry two shares through the gap. Add one at the open and exit the first lot at the close.
    weights = pd.DataFrame(
        {
            "signal_timestamp": days[:2],
            "asset": assets[0],
            "target_weight": side * np.array([200.0, 95.0]) / capital,
        }
    )
    daily = _ledger(market, weights, holding_days=2, costs={})
    assert daily.index.equals(days[1:])
    expected = side * (2 * (95 - 100) + 3 * (97 - 95))
    for name in ("gross_pnl", "net_pnl"):
        np.testing.assert_allclose(
            daily[name] * capital, [0, expected, 0], rtol=0, atol=1e-12, err_msg=name
        )


def _shares_by_asset(trades, assets):
    signed_shares = trades.target_weight / trades.entry_price
    return signed_shares.groupby(trades.asset).sum().reindex(assets, fill_value=0.0)


def test_changing_book_with_gaps_and_variable_spreads():
    """Rebuild from the same fills by asset and session, independently of per-fill marks."""
    market, assets, days, _ = _market(n_bars=100)
    rng = np.random.default_rng(882)
    market["open"] *= 1 + rng.normal(0, 0.007, len(market))
    market["spread_bps"] = rng.uniform(1, 8, len(market))
    signals = _signals(assets, days, np.arange(len(assets)))
    signals["signal_value"] = rng.standard_normal(len(signals))
    _, fills = _run(market, signals, {"commission_bps": 1.0, "slippage_bps": 3.0})
    # 95 complete five-day batches, each with four longs and four shorts.
    assert len(fills) == 95 * 8
    ledger, _ = build_portfolio_timeseries(fills, market)
    actual = ledger.set_index("timestamp")
    assert actual.index.equals(days[1:])

    prices = market.pivot(
        index="timestamp", columns="asset", values=["open", "close", "spread_bps"]
    )
    shares = pd.Series(0.0, index=assets)
    records = []
    for previous, day in zip(days[:-1], days[1:]):
        entries = fills[fills.entry_timestamp == day]
        exits = fills[fills.exit_timestamp == day]

        opening = prices.loc[day, "open"]
        overnight = shares.dot(opening - prices.loc[previous, "close"])
        shares += _shares_by_asset(entries, assets)
        intraday = shares.dot(prices.loc[day, "close"] - opening)
        shares -= _shares_by_asset(exits, assets)

        # Reprice each side using the day's quote and the original absolute target weight.
        # Keep both trades when an asset is bought at the open and sold at the close.
        cost = 0.0
        for trades in (entries, exits):
            spreads = prices.loc[day, "spread_bps"].reindex(trades.asset).to_numpy()
            cost += np.dot(trades.target_weight.abs(), 1 + 3 + spreads / 2) / 1e4
        gross = overnight + intraday
        records.append((gross, cost, gross - cost))

    np.testing.assert_allclose(shares, 0.0, rtol=0, atol=1e-14)
    expected = pd.DataFrame(
        records, index=actual.index, columns=["gross_pnl", "total_cost", "net_pnl"]
    )
    pd.testing.assert_frame_equal(actual[expected.columns], expected, rtol=0, atol=1e-14)
