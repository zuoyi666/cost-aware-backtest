"""Reproduce the two ledgers and the fixed-ranking experiment. All data are synthetic.

Run from the root of cost-aware-backtest at the revision in README.md.
Only local files are read. Optional --legacy points to the pinned historical metrics.py.
"""

from pathlib import Path
import argparse
import hashlib
import json
import runpy
import sys
import platform
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from research.overlapping_positions.fixtures import _market, _run, _signals
from src.validation.metrics import build_portfolio_timeseries

LEGACY = "deb5496c5650d1c93f09b9d8543c38edd5db7c9a"
LEGACY_METRICS = "4fefd4566854df564881cfcde842220fb1b745b0"


def verify(path, expected):
    content = Path(path).read_bytes().replace(b"\r\n", b"\n")
    digest = hashlib.sha1(b"blob " + str(len(content)).encode() + b"\x00" + content).hexdigest()
    if digest != expected:
        raise ValueError(
            f"Unexpected file version for {path}. See the pinned commits in README.md."
        )


def example(out):
    price = np.array([100.0, 104.0, 102.0, 105.0, 104.0, 108.0])
    # Buy half a share at four consecutive closes. Exit at the second close after entry.
    daily = np.zeros((4, 5))
    closed = np.zeros_like(daily)
    for start in range(4):
        daily[start, start : start + 2] = 0.5 * np.diff(price[start : start + 3])
        closed[start, start + 1] = 0.5 * (price[start + 2] - price[start])
    np.testing.assert_allclose(daily.sum(1), closed.sum(1))
    ledgers = pd.DataFrame({"marked": daily.sum(0), "exit_only": closed.sum(0)}, index=range(1, 6))
    assert ledgers.sum().tolist() == [4.0, 4.0]
    assert ledgers.loc[2].tolist() == [-2.0, 1.0]
    ledgers.index.name = "day"
    ledgers.to_csv(out / "five-days.csv")
    summary = pd.DataFrame(
        {
            "sum_usd": ledgers.sum(),
            "mean_usd": ledgers.mean(),
            "sample_sd_usd": ledgers.std(ddof=1),
            "daily_sharpe_zero_rf": ledgers.mean() / ledgers.std(ddof=1),
        }
    )
    summary.to_csv(out / "example-summary.csv", index_label="ledger")
    return {
        "closes": price.tolist(),
        "marked": ledgers.marked.tolist(),
        "exit_only": ledgers.exit_only.tolist(),
        "summary": summary.to_dict("index"),
    }


def simulation(out, legacy):
    market, assets, stamps, returns = _market(n_bars=1500)
    scores = np.random.default_rng(3).standard_normal(len(assets))
    weights, fills = _run(market, _signals(assets, stamps, scores))
    new, _ = build_portfolio_timeseries(fills, market)
    daily = new.set_index("timestamp").gross_pnl
    # Match the public regression test, including the first cohort times five.
    fixed = weights.loc[weights.signal_timestamp == stamps[0]].set_index("asset").target_weight * 5
    benchmark = pd.Series(returns @ fixed.reindex(assets).fillna(0.0).to_numpy(), index=stamps)
    raw = fills.groupby("exit_timestamp").gross_pnl.sum()
    if legacy:
        verify(legacy, LEGACY_METRICS)
        old, _ = runpy.run_path(str(legacy))["build_portfolio_timeseries"](fills)
        old_gross = old.set_index("timestamp").gross_pnl
        pd.testing.assert_series_equal(raw, old_gross, check_names=False, check_exact=True)
        raw = old_gross
    # No exits during the first four days. Use a common calendar for both ledgers.
    assert raw.index.isin(daily.index).all()
    all_days = pd.DataFrame(
        {
            "reference": benchmark.reindex(daily.index),
            "marked": daily,
            "exit_only": raw.reindex(daily.index, fill_value=0.0),
        }
    )
    assert len(all_days) == 1499
    np.testing.assert_allclose(all_days.marked.sum(), all_days.exit_only.sum(), rtol=0, atol=1e-12)
    # Trim AFTER aligning both daily series. Normalisation matches pandas Series.std in the test.
    all_days["delayed"] = all_days.marked.shift(1)
    common = all_days.iloc[10:-10]
    assert len(common) == 1479 and not common.isna().any().any()
    all_days["in_comparison"] = all_days.index.isin(common.index)
    all_days.to_csv(out / "synthetic-daily.csv", index_label="synthetic_timestamp")
    vol = common.std(ddof=1)
    summary = pd.DataFrame(
        {
            "daily_sd_bp": vol * 1e4,
            "relative_to_reference": vol / vol.reference,
            "same_day_correlation": common.corrwith(common.reference),
            "daily_mean_bp": common.mean() * 1e4,
        }
    )
    assert 0.9 < summary.loc["marked", "relative_to_reference"] < 1.1
    assert 0.9 < summary.loc["delayed", "relative_to_reference"] < 1.1
    assert summary.loc["marked", "same_day_correlation"] > 0.99
    assert abs(summary.loc["delayed", "same_day_correlation"]) < 0.1
    summary.to_csv(out / "volatility.csv", index_label="series")
    lags = pd.DataFrame(
        {k: [common[k].autocorr(lag=j) for j in range(1, 7)] for k in common}, index=range(1, 7)
    )
    lags.to_csv(out / "autocorrelation.csv", index_label="lag_in_days")
    return {
        "n": len(common),
        "fills": len(fills),
        "full_calendar": len(all_days),
        "verified_historical_aggregation": bool(legacy),
        "summary": summary.to_dict("index"),
        "lag_correlations": lags.to_dict("list"),
    }


def single_drop(out, legacy):
    """Extra, deterministic check for this note, separate from the repository's tests."""
    market, assets, stamps, _ = _market(n_bars=25)
    shock = stamps[9]
    assert shock.day_name() == "Tuesday"
    market[["open", "close"]] = 100.0
    market["spread_bps"] = 0.0
    long_name = market.asset == assets[-1]
    market.loc[long_name & (market.timestamp >= shock), "close"] = 92.0
    market.loc[long_name & (market.timestamp > shock), "open"] = 92.0
    _, fills = _run(market, _signals(assets, stamps, np.arange(len(assets))))
    assert (fills.total_cost == 0).all()
    marked, _ = build_portfolio_timeseries(fills, market)
    direct = fills.groupby("exit_timestamp").gross_pnl.sum()
    if legacy:
        old, _ = runpy.run_path(str(legacy))["build_portfolio_timeseries"](fills)
        old_gross = old.set_index("timestamp").gross_pnl
        pd.testing.assert_series_equal(direct, old_gross, check_names=False, check_exact=True)
        direct = old_gross
    daily = marked.set_index("timestamp").gross_pnl
    ledgers = (
        pd.DataFrame(
            {"marked_usd": daily, "exit_only_usd": direct.reindex(daily.index, fill_value=0.0)}
        )
        * 1000
    )
    mask = daily.index.isin(stamps[9:14])
    np.testing.assert_allclose(ledgers.marked_usd, -10.0 * (daily.index == shock), atol=1e-12)
    np.testing.assert_allclose(ledgers.exit_only_usd, -2.0 * mask, atol=1e-12)
    ledgers.to_csv(out / "single-drop.csv", index_label="synthetic_timestamp", float_format="%.2f")
    return {
        "event": shock.isoformat(),
        "capital_usd": 1000,
        "asset": assets[-1],
        "weight_before_drop": 0.125,
        "initial_price": 100,
        "new_price": 92,
        "five_days_from_drop": ledgers[mask].round(2).to_dict("list"),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--legacy", type=Path)
    parser.add_argument("--out", type=Path, default=Path(__file__).parent / "results")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    data = {
        "older_revision": LEGACY,
        "python": platform.python_version(),
        "numpy": np.__version__,
        "pandas": pd.__version__,
        "example": example(args.out),
        "simulation": simulation(args.out, args.legacy),
        "single_drop": single_drop(args.out, args.legacy),
    }
    text = json.dumps(data, indent=2, allow_nan=False)
    (args.out / "results.json").write_text(text + "\n", encoding="utf-8")
    print((args.out / "volatility.csv").read_text())
    print("Output directory", args.out)
    import subprocess

    subprocess.run(
        [sys.executable, str(Path(__file__).with_name("plot.py")), str(args.out)], check=True
    )


if __name__ == "__main__":
    main()
