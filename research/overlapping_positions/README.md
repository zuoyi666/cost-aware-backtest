# Does each gain or loss land on the right day?

Run from the repository root after installing the project requirements.

```bash
python research/overlapping_positions/reproduce.py
python -m pytest -q tests/test_pnl_timing.py tests/test_mark_to_market.py tests/test_gaps_and_costs.py
```

The first command writes CSV, JSON and four SVGs to the local `results/` folder beside the script. To redraw the figures from those results, run `python research/overlapping_positions/plot.py`. The [test file](../../tests/test_pnl_timing.py) also checks a changing portfolio against an independent daily share ledger.

## Three checks on gross returns

1. **Amounts.** Four overlapping half-share purchases make $4 in total. The illustration uses a fixed capital base, zero risk-free rate and sample standard deviation. Its unannualised daily Sharpe ratios are 0.37 with daily marks and 1.40 with exit-only accounting. The engine's summary separately uses population standard deviation and conventional square-root annualisation, which assumes uncorrelated returns.
2. **Risk.** The synthetic market has 20 stocks and 1,500 business days. Independent normal returns have mean zero and daily standard deviation 1% in the generator (seed 0). A fixed ranking (seed 3) selects four longs and four shorts. Each daily batch enters at the next open, holds fixed shares and exits at the fifth close. The reference resets weights daily. Compare gross returns on 1,479 dates after trimming ten sessions from each end of the 1,499-day ledger. Both accounting methods sum to the same gross P&L over the full calendar before compounding. The first four days have no exits.
3. **Timing.** Delay the marked series by one session before trimming. The same-day correlation collapses even though the volatility ratio remains inside the test interval of 0.9 to 1.1. In a separate controlled case, one $125 long position falls 8% on Tuesday. All $10 of the loss must appear on Tuesday. Exit-only accounting spreads it over five days.

![Volatility and same-day correlation for three ledgers](figures/04-timing-check.svg)

These are accounting checks on generated prices. The delayed series is deliberately wrong. The exit-only series reuses the same 11,960 fills and changes only gross P&L timing. The default experiment groups by exit date. To verify the reconstruction against the actual earlier function, use a clone with full history.

```bash
legacy=$(mktemp)
git show deb5496c5650d1c93f09b9d8543c38edd5db7c9a:src/validation/metrics.py > "$legacy"
python research/overlapping_positions/reproduce.py --legacy "$legacy"
```

The script verifies the historical file's Git blob hash before executing it. Reference environment used Python 3.12.16, NumPy 2.3.5 and pandas 2.2.3. The four figures and numerical results describe these specific synthetic cases. The default CLI sample uses a different, deliberately predictable hourly fixture.

## Overnight gaps and daily costs

The [additional regression cases](../../tests/test_gaps_and_costs.py) use separate synthetic inputs. They leave the four figures above unchanged.

- **Fees.** A flat three-day trade pays 1 bp commission and 3 bp slippage per side, plus half the quoted spread. Entry and exit spreads are 2 and 8 bps. The ledger must charge 5, 0 and 8 bps across the three days. Moving all 13 bps to the exit would preserve the total and corrupt daily net returns.
- **Opening gap.** Carry two shares from a $100 close to a $95 open, add one at the open and mark at $97. Only two shares experience the gap. The long book loses $4 before costs and its short mirror gains $4.
- **Changing positions.** For 760 fills over 99 accounting days, a second ledger tracks shares by asset across the close, the open and the next close. It computes fees from the prevailing quotes, then checks every day's gross P&L, cost and net P&L. Both ledgers use the same fills, so this comparison tests accounting conditional on those fills. Signal timing and fill generation require separate validation.
