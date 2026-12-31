"""Recreate the 2025 hourly ETH replay using public Binance archives and BYTEX."""
import argparse
import calendar
import csv
import hashlib
import io
import json
import shutil
import subprocess
import tempfile
import urllib.request
import zipfile
from decimal import Decimal
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = 'https://data.binance.vision/data/spot/monthly/klines/ETHUSDT/1h/'
MARKET = 'bx-market:v2/SIM/ETHUSDT'
SERIES = 'bx-candle:v2/SIM/ETHUSDT/hour/1/last/provider'
HOUR = 3_600_000_000  # Archive timestamps in microseconds.
START = 1_735_689_600_000_000
INSTRUMENT = dict(kind='CurrencyPair', id=MARKET, rawSymbol='ETHUSDT',
                  assetClass='crypto', instrumentClass='spot', quoteCurrency='USDT',
                  baseCurrency='ETH', pricePrecision=2, sizePrecision=4,
                  priceIncrement='0.01', sizeIncrement='0.0001', makerFee=0.001,
                  takerFee=0.001, eventTime=0, createdTime=0)


def write_bars(cache, output):
    digests = {name: sha for sha, name in
               (line.split() for line in (HERE / 'archives.sha256').read_text().splitlines())}
    expected = START
    with output.open('w', newline='', encoding='ascii') as f:
        out = csv.writer(f, lineterminator='\n')
        out.writerow(['timestamp', 'open', 'high', 'low', 'close', 'volume'])
        for month in range(1, 13):
            name = f'ETHUSDT-1h-2025-{month:02}.zip'
            local = cache / name
            if local.exists():
                content = local.read_bytes()
            else:
                with urllib.request.urlopen(BASE + name, timeout=60) as response:
                    content = response.read()
            if hashlib.sha256(content).hexdigest() != digests[name]:
                raise ValueError(f'Archive checksum mismatch: {name}')
            if not local.exists():
                local.write_bytes(content)
            with zipfile.ZipFile(io.BytesIO(content)) as archive:
                rows = list(csv.reader(archive.read(name[:-4] + '.csv').decode('ascii').splitlines()))
            if len(rows) != calendar.monthrange(2025, month)[1] * 24:
                raise ValueError(f'Incomplete month: {name}')
            for row in rows:
                if int(row[0]) != expected or int(row[6]) != expected + HOUR - 1:
                    raise ValueError(f'Unexpected hour at {row[0]}')
                o, h, low, c, v = map(Decimal, row[1:6])
                if not (0 < low <= min(o, c) <= max(o, c) <= h and v >= 0):
                    raise ValueError(f'Invalid bar at {expected}')
                expected += HOUR
                # The event occurs at the closing boundary, never at the bar open.
                out.writerow([expected // 1000, *row[1:6]])
    print('Validated 8,760 hourly bars', flush=True)


def stable(path):
    result = json.loads(path.read_text(), parse_float=Decimal)
    for key in ('runStarted', 'runFinished', 'elapsedSeconds'):
        result.pop(key, None)
    return result



def audit(bars, result):
    # Rebuild each signal independently with integer cents and 1/10000 ETH.
    closes, flows, amounts = [], [], []
    eligible = set()
    last_price = None
    previous = False
    with bars.open(newline='') as f:
        for row in csv.DictReader(f):
            high, low, close = (int(Decimal(row[k]) * 100) for k in ('high', 'low', 'close'))
            price = high + low + close  # the common factor 1/3 cancels
            volume = int(Decimal(row['volume']) * 10000)
            closes.append(close)
            if last_price is not None:
                flow = price * volume
                flows.append(flow if price > last_price else 0)
                amounts.append(flow if price != last_price else 0)
            last_price = price
            if len(flows) < 18:
                continue
            short, long = sum(flows[-6:]), sum(flows[-18:])
            size6, size18 = sum(amounts[-6:]), sum(amounts[-18:])
            above = short * size18 > long * size6
            if len(closes) >= 72 and above and not previous and 2 * long < size18:
                # Twice-centered time coordinates -71, -69, ..., 71.
                y = closes[-72:]
                x = range(-71, 72, 2)
                xy = sum(a * b for a, b in zip(x, y))
                xx = sum(a * a for a in x)
                yy72 = 72 * sum(b * b for b in y) - sum(y) ** 2
                if xy > 0 and 5 * 72 * xy ** 2 >= 2 * xx * yy72:
                    eligible.add(int(row['timestamp']) * 1000000)
            previous = above
    seen = set()
    gross = fees = inventory = Decimal(0)
    for fill in result['fills']:
        qty, px = Decimal(fill['lastQty']), Decimal(fill['lastPx'])
        if fill['side'] == 'buy':
            if fill['eventTime'] not in eligible:
                raise ValueError(f"Unexpected entry at {fill['eventTime']}")
            seen.add(fill['eventTime'])
            inventory += qty
            gross -= qty * px
        else:
            inventory -= qty
            gross += qty * px
        if not 0 <= inventory <= Decimal('0.25'):
            raise ValueError('Position size outside the allowed range')
        fees += Decimal(fill['commission'].split()[0])
    account = next(c for c in result['currencies'] if c['currency'] == 'USDT')
    if inventory or result['faultedStrategies'] or len(seen) != 64:
        raise ValueError('Expected 64 round trips, no faults and a flat ending book')
    if account['endingBalance'] != 10000 + gross - fees or account['totalCommissions'] != fees:
        raise ValueError('Cash reconciliation failed')
    print(f'{len(eligible)} entry signals, {len(seen)} buys. Gross {gross}, fees {fees} USDT.')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--cache', type=Path, help='Optional archive cache for offline runs')
    args = parser.parse_args()
    cli = Path('src/Bytex.Cli/bin/Release/net10.0/bytex.dll').resolve()
    if not cli.exists():
        raise SystemExit('Build src/Bytex.Cli in Release and run from the repository root.')
    with tempfile.TemporaryDirectory() as temp:
        work = Path(temp)
        cache = args.cache.resolve() if args.cache else work
        cache.mkdir(parents=True, exist_ok=True)
        write_bars(cache, work / 'bars.csv')
        (work / 'instrument.json').write_text(json.dumps(INSTRUMENT))
        config = json.loads((HERE / 'backtest.json').read_text())
        doc = work / HERE.relative_to(Path.cwd()) / "strategy.json"
        doc.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(HERE / 'strategy.json', doc)
        catalog = config['data'][0]['catalogPath']

        def run(*params):
            subprocess.run(['dotnet', cli, *params], cwd=work, check=True)

        run('catalog', 'add-instrument', '--path', catalog, '--file', 'instrument.json')
        run('catalog', 'import-csv', '--path', catalog, '--file', 'bars.csv', '--kind', 'bars',
            '--instrument', MARKET, '--candle-series', SERIES, '--timestamp-format', 'unix_ms')
        run('catalog', 'check', '--path', catalog)
        run('documents', 'validate', '--document', doc, '--catalog', catalog)
        for dest in ('first', 'second'):
            run('backtest', '--config', HERE / 'backtest.json', '--output', dest)
        result = Path(config['engine']['runId']) / 'result.json'
        source = work / 'first' / result
        audit(work / 'bars.csv', stable(source))
        if stable(source) != stable(work / 'second' / result):
            raise ValueError('The two runs diverged')
        baseline = HERE / 'result.json'
        if stable(source) != stable(baseline):
            raise ValueError('Replay differs from checked-in result')
        print('Replay checks passed.')


if __name__ == '__main__':
    main()
