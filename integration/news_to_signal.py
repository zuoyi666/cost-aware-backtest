"""Opt-in contract tests. Set NEWS_TO_SIGNAL_ROOT to a trusted local checkout.

Run from cost-aware-backtest with python -m pytest -q integration/news_to_signal.py.
A separate interpreter imports the producer so the two src packages cannot collide.
"""

import json
import os
from pathlib import Path
import subprocess
import sys

import numpy as np
import pandas as pd
import pytest

from src.data.signal_ingest import load_signals_from_config
from src.pipelines.backtest_pipeline import _load_market_data_from_config, run_backtest_core
from src.utils.configuration import load_pipeline_config


@pytest.fixture(scope="module", params=["weekday", "weekend"])
def snapshot(request, tmp_path_factory):
    upstream = Path(os.environ["NEWS_TO_SIGNAL_ROOT"]).resolve()
    path = tmp_path_factory.mktemp("integration") / "run"
    command = [sys.executable, "-m", "examples.export_timing_case", str(path)]
    if request.param == "weekend":
        command.append("--weekend")
    subprocess.run(command, cwd=upstream, check=True, timeout=90)
    manifest = json.loads((path / "signals_manifest.json").read_text())
    assert manifest["file"]["format"] == "parquet"
    assert manifest["record_count"] == 12
    exported = pd.read_parquet(path / "signals.parquet")
    assert exported.shape == (12, 7)
    assert set(exported.columns) == {
        "timestamp", "asset", "signal_value", "signal_name", "signal_version", "horizon", "source"
    }
    reference = json.loads((path / "reference.json").read_text())
    expected_date = "2026-02-28" if request.param == "weekend" else "2026-03-02"
    assert reference["signal_date"] == expected_date
    return path, reference


def load_case(path, execution, input_name=""):
    cfg = load_pipeline_config("configs", {
        "data": {"signal_path": str(path / input_name), "market_data_path": str(path / "prices.csv")},
        "features": {"signal_name": "signal_full", "signal_version": "v1",
                     "horizon": "5", "source": "news-to-signal"},
        "baseline": {"execution": execution, "metrics": {"bars_per_day": 1}},
    })
    signals, metadata = load_signals_from_config(cfg)
    assert Path(metadata["resolved_signal_path"]).resolve() == path / "signals.parquet"
    assert signals.set_index("asset").signal_value.to_dict() == {
        "AAA": 2, "BBB": 1, "CCC": -1, "DDD": -2
    }
    return signals, _load_market_data_from_config(cfg), cfg


ALIGNED = {"delay_bars": 1, "holding_period_bars": 6, "entry_price": "close", "exit_price": "close"}


@pytest.mark.parametrize("execution,input_name,bars,entry,exit_date,exit_price,expected", [
    ({}, "", 3, 100, "2026-03-05", 97, -.03),
    ({"holding_period_bars": 5}, "signals_manifest.json", 5, 100, "2026-03-09", 103, .03),
    (ALIGNED, "signals.parquet", 6, 110, "2026-03-10", 121, .10),
])
def test_execution_and_daily_ledger(snapshot, execution, input_name, bars, entry,
                                    exit_date, exit_price, expected):
    path, ref = snapshot
    signals, market, cfg = load_case(path, execution, input_name)
    out = run_backtest_core(signals, market, cfg)
    fills = out["fills"].set_index("asset")
    assert len(signals) == len(fills) == 4
    assert fills.index.is_unique
    assert fills.signal_timestamp.eq(pd.Timestamp(ref["signal_date"])).all()
    assert fills.entry_timestamp.eq(pd.Timestamp("2026-03-03")).all()
    assert fills.exit_timestamp.eq(pd.Timestamp(exit_date)).all()
    assert fills.holding_period_bars.eq(bars).all()
    trade = fills.loc["AAA"]
    assert (trade.entry_price, trade.exit_price) == (entry, exit_price)
    assert trade.realized_return == pytest.approx(expected)
    if bars == 6:
        assert trade.entry_timestamp == pd.Timestamp(ref["label_start"])
        assert trade.exit_timestamp == pd.Timestamp(ref["label_end"])
        assert np.log1p(trade.realized_return) == pytest.approx(ref["log_return"])
    else:
        assert np.log1p(trade.realized_return) != pytest.approx(ref["log_return"])

    weight = 1 / (4 * bars)
    np.testing.assert_allclose(fills.sort_index().target_weight, [weight, weight, -weight, -weight])
    ledger = out["portfolio_timeseries"]
    assert len(ledger) == bars
    assert ledger.timestamp.tolist() == pd.bdate_range("2026-03-03", periods=bars).tolist()
    # Only AAA changes in price. The other three names still pay both sides.
    expected_gross = weight * np.diff([entry] + [110, 101, 97, 102, 103, 121][:bars]) / entry
    costs = np.zeros(bars)
    costs[[0, -1]] = (1 + 3 + 2) / 10_000 / bars
    np.testing.assert_allclose(ledger.gross_pnl, expected_gross, atol=1e-12)
    np.testing.assert_allclose(ledger.total_cost, costs, atol=1e-12)
    np.testing.assert_allclose(ledger.net_pnl, expected_gross - costs, atol=1e-12)
    assert ledger.net_pnl.sum() == pytest.approx(expected * weight - costs.sum())
    assert ledger.net_pnl.sum() == pytest.approx(fills.net_pnl.sum())


def test_missing_exit_quote_is_counted(snapshot):
    path, _ = snapshot
    signals, market, cfg = load_case(path, ALIGNED)
    missing = (market.asset == "AAA") & (market.timestamp == pd.Timestamp("2026-03-10"))
    out = run_backtest_core(signals, market.loc[~missing], cfg)
    assert set(out["fills"].asset) == {"BBB", "CCC", "DDD"}
    assert out["fills"].attrs["dropped_missing_price"] == 1


def test_headline_permutation_reaches_the_same_positions_and_net_ledger(tmp_path):
    upstream = Path(os.environ["NEWS_TO_SIGNAL_ROOT"]).resolve()
    root = tmp_path / "scored"
    subprocess.run([sys.executable, "-m", "examples.export_headline_case", str(root)],
                   cwd=upstream, check=True, timeout=90)
    days = pd.bdate_range("2026-03-02", periods=7)
    quotes = pd.DataFrame([
        {"timestamp": date, "asset": name, "open": 100., "close": 100. + i * slope}
        for name, slope in zip(["AAA", "BBB", "CCC", "DDD"], [2., -1., 1., 0.])
        for i, date in enumerate(days)
    ])
    quotes.to_csv(root / "prices.csv", index=False)
    runs = []
    for case in ("original", "reversed"):
        cfg = load_pipeline_config("configs", {
            "data": {"signal_path": str(root / case), "market_data_path": str(root / "prices.csv")},
            "features": {"signal_name": "signal_sentiment_only", "signal_version": "v1",
                         "horizon": "5", "source": "news-to-signal"},
            "baseline": {"execution": ALIGNED, "metrics": {"bars_per_day": 1}},
        })
        signals, _ = load_signals_from_config(cfg)
        # Expected dictionary scores for AAA, BBB, CCC, and a fourth, neutral stock.
        raw = np.array([-1/16, -1/5, 1/6, 0.])
        np.testing.assert_allclose(signals.sort_values("asset").signal_value,
                                   (raw - raw.mean()) / raw.std(ddof=1))
        result = run_backtest_core(signals, _load_market_data_from_config(cfg), cfg)
        fills = result["fills"].sort_values("asset")
        np.testing.assert_allclose(fills.target_weight, np.array([-1., -1., 1., 1.]) / 24)
        # Price changes over the five intervals, divided by the respective entry closes.
        expected = (-10/102 + 5/99 + 5/101) / 24 - 2 * .0006 / 6
        assert result["portfolio_timeseries"].net_pnl.sum() == pytest.approx(expected)
        runs.append(result)
    for table in ("weights", "fills", "portfolio_timeseries"):
        pd.testing.assert_frame_equal(runs[0][table], runs[1][table])
