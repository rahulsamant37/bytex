# ETH flow turn | hourly spot replay

Does buying a recovery in short-term money flow work when the longer trend is still rising? On a full year of ETH/USDT, the 64 round trips earned **29.00 USDT before fees**. Trading costs of **101.51167 USDT** turned that into a loss. This example shows why the difference matters even if the underlying signal has a positive gross result.

## Reproduce from the repository root

Tested with BYTEX Engine 1.0.1 (base `0cc833dadc17d5e616a2109f1c7f184541184ab8`), .NET SDK 10.0.405 and Python 3.12 on Linux. Python uses only the standard library. No exchange account or keys are needed.

```sh
dotnet build src/Bytex.Cli -c Release -m:1
python3 examples/community/rahulsamant37-flow-turn/replay.py
```

The last line should be `Replay checks passed.` To reuse the archives, append `--cache /path/to/archives` to the Python command. A prefilled directory with the 12 files in [archives.sha256](archives.sha256) works offline after the build.

The script checks each archive, rejects gaps and malformed bars, builds an isolated catalog, validates the strategy against it and runs the unchanged configuration twice. It compares both results to [result.json](result.json), excluding only the wall-clock fields `runStarted`, `runFinished` and `elapsedSeconds`. The script also reconstructs entry conditions with integer arithmetic, verifies every buy against them, checks inventory after each fill and reconciles cash and fees with decimal arithmetic.

## Decision at each hourly close

1. Fit a line to the last 72 closes. Require a positive slope and R² of at least 0.40 to exclude a directionless or noisy three-day window.
2. Require the 18-bar Money Flow Index (MFI) to be below 50. More typical-price-weighted volume has moved down than up over that window.
3. Wait for 6-bar MFI to cross from at or below 18-bar MFI to above it. This detects a turn while the slower measure still shows a pullback.
4. If flat, buy 0.25 ETH at market. No leverage, shorts or additional entries while holding. Place a stop two 24-bar ATRs below entry and a target twice that risk above entry. Close after 36 bars if neither has executed. Gaps and execution costs can increase the realized loss.

## Data and assumptions

[Binance public spot archives](https://data.binance.vision/?prefix=data/spot/monthly/klines/ETHUSDT/1h/) for January through December 2025 UTC. Source names are `ETHUSDT-1h-2025-MM.zip`. Each event is timestamped at the next hour boundary, after the entire candle is observable. The first event is 2025-01-01 01:00 UTC, the last 2026-01-01 00:00 UTC. No bars are redistributed.

The simulated cash account starts with 10,000 USDT and no ETH. Tick size is 0.01 USDT, quantity step 0.0001 ETH. Maker and taker fees are both 0.10% per side. The venue limits fills to 10% of bar volume. No extra slippage, random seed or parameter overrides. Hourly OHLCV cannot reconstruct actual queue priority or the intrabar path. The engine's simulated execution determines the fills.

| Check | Result |
|---|---:|
| Bars / qualifying signals before the flat-position check | 8,760 / 89 |
| Orders / fills | 196 / 128 |
| Closed / open positions | 64 / 0 |
| Stops / targets / time exits | 44 / 16 / 4 |
| Ending balance | 9,927.48833 USDT |
| Net P&L | −72.51167 USDT (−0.7251%) |
| Maximum drawdown | 165.6847425 USDT (1.6509%) |

This is a single historical sample. The simulated loss and the simplified execution assumptions limit what can be inferred about other markets or periods.
