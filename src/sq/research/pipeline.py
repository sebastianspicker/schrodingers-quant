"""The H1 research pipeline: one step function per `python -m sq.research`
subcommand (see __main__.py), run inside the pinned Freqtrade image via the
`research` Compose service. Each step is a thin driver: build the exact
Freqtrade argv or data read h1.py's constants call for, run it, and record the
result under RECORD_DIR with provenance. Every backtest writes both
`<run>.json` (Freqtrade's metrics) and `mtm-<run>.json` (marked-to-market
metrics on the fixed notional, which decide H1's criteria).

No step replaces an existing record unless `overwrite` is set; held-out records
cannot be replaced at all.

Every step takes its paths as keyword arguments defaulting to h1.py's
constants, so callers can point a run at a temporary directory without
changing the Freqtrade argv the step builds.
"""

import json
import subprocess
import zipfile
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd
from freqtrade.data.btanalysis import load_backtest_data
from freqtrade.data.history import load_pair_history

from sq.research import data_manifest, h1, metrics, provenance
from sq.research import equity_curves as equity_curves_module
from sq.research import proxy_check as proxy_check_module


def _compact_date(date: str) -> str:
    """YYYY-MM-DD -> YYYYMMDD, as Freqtrade's --timerange expects."""
    return date.replace("-", "")


def _refuse_existing(*targets: Path, overwrite: bool) -> None:
    """Records are evidence: replacing one has to be asked for."""
    for target in targets:
        if target.exists() and not overwrite:
            raise SystemExit(f"{target}: record already exists; pass --overwrite to replace it.")


def _refuse_held_out(*targets: Path) -> None:
    """Held-out records are never replaced by a command (ADR-0005: one evaluation only)."""
    for target in targets:
        if target.exists():
            raise SystemExit(
                f"{target}: held-out record already exists (ADR-0005: one evaluation only); "
                "deleting it by hand is the override."
            )


def _require_manifest_data(datadir: Path, pair: str, timeframe: str, manifest_path: Path) -> Path:
    """`pair`'s candle file, refused unless it is the one the data manifest records."""
    feather = data_manifest.feather_path(datadir, pair, timeframe)
    if not manifest_path.exists():
        raise SystemExit(f"{manifest_path}: data manifest not found; write it before recording.")
    entries = json.loads(manifest_path.read_text())["entries"]
    recorded = next((e["sha256"] for e in entries if e["file"] == feather.name), None)
    if recorded is None:
        raise SystemExit(f"{feather.name}: no entry in the data manifest {manifest_path}.")
    if recorded != provenance.sha256_file(feather):
        raise SystemExit(f"{feather}: differs from the data manifest {manifest_path}.")
    return feather


def _require_coverage(dates: pd.Series, start: pd.Timestamp, last: pd.Timestamp) -> None:
    """ValueError unless the candle dates reach from within 3 days of `start`
    (the BTC/EUR feed begins on 2020-01-03) to at least `last`."""
    if dates.empty or dates.min() > start + pd.Timedelta(days=3) or dates.max() < last:
        span = "none" if dates.empty else f"{dates.min()} to {dates.max()}"
        raise ValueError(f"candles ({span}) do not cover {start} to {last}")


# --- backtesting -------------------------------------------------------


def _base_strategy_file(run: h1.BacktestRun) -> Path | None:
    """The frozen H1 file that the strategies under research/strategies subclass."""
    return h1.H1_STRATEGY_FILE if run.strategy_path == h1.SENSITIVITY_STRATEGY_PATH else None


def _latest_result_zip(results_dir: Path) -> Path:
    """The result zip Freqtrade's `.last_result.json` points at in `results_dir`."""
    pointer = json.loads((results_dir / ".last_result.json").read_text())
    return results_dir / pointer["latest_backtest"]


def write_summary(
    run: h1.BacktestRun,
    results_dir: Path,
    *,
    record_dir: Path = h1.RECORD_DIR,
    manifest_path: Path = h1.MANIFEST,
    config: Path = h1.CONFIG,
) -> None:
    """Write `<record_dir>/<run.name>.json`: the backtest's metrics and
    provenance, from the latest result in `results_dir`."""
    zip_path = _latest_result_zip(results_dir)
    with zipfile.ZipFile(zip_path) as zf:
        payload = json.loads(zf.read(zip_path.stem + ".json"))
    strategy_stats = payload["strategy"][run.strategy]

    summary = {
        "metrics": metrics.backtest_metrics(strategy_stats),
        "provenance": provenance.build_summary_provenance(
            strategy_stats,
            period=run.period,
            fee=run.fee,
            strategy_file=run.strategy_file,
            manifest_path=manifest_path,
            config=config,
            base_strategy_file=_base_strategy_file(run),
        ),
    }
    out = record_dir / f"{run.name}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    provenance.atomic_write_text(out, json.dumps(summary, indent=2, sort_keys=True) + "\n")
    print(f"Wrote {out}")
    print(json.dumps(summary["metrics"], indent=2, sort_keys=True))


def write_mtm(
    run: h1.BacktestRun,
    results_dir: Path,
    *,
    record_dir: Path = h1.RECORD_DIR,
    manifest_path: Path = h1.MANIFEST,
    datadir: Path = h1.DATADIR,
    wallet: float = h1.NOTIONAL,
    config: Path = h1.CONFIG,
) -> None:
    """Write `<record_dir>/mtm-<run.name>.json`: the marked-to-market report
    for the latest result in `results_dir`, with provenance."""
    zip_path = _latest_result_zip(results_dir)

    trades = load_backtest_data(zip_path)
    candles = load_pair_history(pair=run.pair, timeframe=h1.TIMEFRAME, datadir=datadir)
    # H1's period dates are inclusive, so the marked window runs through the
    # period's last day; the record's `end` is the window's exclusive bound
    # (the next day), which equity_curves.py reapplies to rebuild the curve.
    # Freqtrade's --timerange end is exclusive, so the backtest itself stops at
    # 00:00 of the last day. The held-out mtm records instead end at that exclusive
    # end (2026-09-20) and must never be rewritten (ADR-0005, see backtest()).
    start = pd.Timestamp(run.start, tz="UTC")
    end = pd.Timestamp(run.end, tz="UTC") + pd.Timedelta(days=1)
    window = candles[(candles["date"] >= start) & (candles["date"] < end)]

    report = metrics.mtm_report(
        result=str(zip_path),
        pair=run.pair,
        start=run.start,
        end=end.strftime("%Y-%m-%d"),
        trades=trades,
        candles=window,
        wallet=wallet,
    )
    report["provenance"] = provenance.build_mtm_provenance(
        strategy_file=run.strategy_file,
        manifest_path=manifest_path,
        config=config,
        base_strategy_file=_base_strategy_file(run),
    )
    out = record_dir / f"mtm-{run.name}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    provenance.atomic_write_text(out, json.dumps(report, indent=2) + "\n")
    print(f"Wrote {out}")


def backtest(
    run: h1.BacktestRun,
    *,
    config: Path = h1.CONFIG,
    backtest_root: Path = h1.BACKTEST_ROOT,
    record_dir: Path = h1.RECORD_DIR,
    manifest_path: Path = h1.MANIFEST,
    datadir: Path = h1.DATADIR,
    overwrite: bool = False,
) -> None:
    """Run one `freqtrade backtesting` invocation and record its summary and
    marked-to-market report."""
    summary_file = record_dir / f"{run.name}.json"
    if run.period != "heldout":
        _refuse_existing(summary_file, record_dir / f"mtm-{run.name}.json", overwrite=overwrite)
    else:
        _refuse_held_out(summary_file, record_dir / f"mtm-{run.name}.json")
    feather = _require_manifest_data(datadir, run.pair, h1.TIMEFRAME, manifest_path)
    # write_mtm marks through the period's last day; that bound is exclusive.
    start = pd.Timestamp(run.start, tz="UTC")
    end = pd.Timestamp(run.end, tz="UTC") + pd.Timedelta(days=1)
    dates = pd.read_feather(feather)["date"]
    _require_coverage(
        dates[(dates >= start) & (dates < end)], start, end - pd.Timedelta(h1.TIMEFRAME)
    )
    results_dir = backtest_root / run.name
    # --backtest-directory only writes timestamped results *inside* the given
    # path if that path already exists as a directory; otherwise it treats it
    # as a filename prefix in its (possibly missing) parent. Pre-create it.
    results_dir.mkdir(parents=True, exist_ok=True)

    timerange = f"{_compact_date(run.start)}-{_compact_date(run.end)}"
    argv = [
        "freqtrade",
        "backtesting",
        "--config",
        str(config),
        "--strategy",
        run.strategy,
        "--strategy-path",
        str(run.strategy_path),
        "--timerange",
        timerange,
        "--fee",
        str(run.fee),
        "--pairs",
        run.pair,
        "--export",
        "trades",
        "--backtest-directory",
        str(results_dir),
    ]
    subprocess.run(argv, check=True)

    # Summary last: it is the file the held-out guard above checks, so a failed
    # mtm write must leave it absent and the run repeatable.
    write_mtm(
        run,
        results_dir,
        record_dir=record_dir,
        manifest_path=manifest_path,
        datadir=datadir,
        config=config,
    )
    write_summary(
        run, results_dir, record_dir=record_dir, manifest_path=manifest_path, config=config
    )


# --- bias checks ---------------------------------------------------------


def bias(*, config: Path = h1.CONFIG) -> None:
    """lookahead-analysis + recursive-analysis for H1 (train+validation)."""
    timerange = f"{_compact_date(h1.BIAS_START)}-{_compact_date(h1.VALIDATION_END)}"
    for subcommand in ("lookahead-analysis", "recursive-analysis"):
        argv = [
            "freqtrade",
            subcommand,
            "--config",
            str(config),
            "--strategy",
            "H1ChannelBreakout",
            "--timerange",
            timerange,
            "--pairs",
            h1.PAIR,
        ]
        subprocess.run(argv, check=True)


# --- benchmark, manifest, proxy check, equity curves ----------------------


def _load_close_series(
    datadir: Path, pair: str, timeframe: str, start: str, end: str
) -> pd.DataFrame:
    df = pd.read_feather(data_manifest.feather_path(datadir, pair, timeframe))
    start_ts = pd.Timestamp(start, tz="UTC")
    end_ts = pd.Timestamp(end, tz="UTC")
    windowed = df[(df["date"] >= start_ts) & (df["date"] <= end_ts)]
    if windowed.empty:
        raise ValueError(f"No candles for {pair} {timeframe} in [{start}, {end}]")
    return windowed.sort_values("date").reset_index(drop=True)


def benchmark(
    period: str,
    pair: str = h1.PAIR,
    *,
    fee: float = h1.FEE_BASE,
    timeframe: str = h1.TIMEFRAME,
    datadir: Path = h1.DATADIR,
    record_dir: Path = h1.RECORD_DIR,
    manifest_path: Path = h1.MANIFEST,
    overwrite: bool = False,
) -> dict:
    """Buy-and-hold return/drawdown for a predeclared period (default pair
    BTC/EUR); writes `<record_dir>/benchmark-<period>-<pair>.json`."""
    start, end = h1.BENCHMARK_PERIODS[period]
    out = record_dir / f"benchmark-{period}-{pair.replace('/', '_')}.json"
    if period == "heldout":
        _refuse_held_out(out)
    _refuse_existing(out, overwrite=overwrite)
    _require_manifest_data(datadir, pair, timeframe, manifest_path)
    candles = _load_close_series(datadir, pair, timeframe, start, end)
    _require_coverage(candles["date"], pd.Timestamp(start, tz="UTC"), pd.Timestamp(end, tz="UTC"))
    result = metrics.buy_and_hold(
        pair=pair, timeframe=timeframe, start=start, end=end, candles=candles, fee=fee
    )
    result["generated_at"] = datetime.now(UTC).isoformat()

    out.parent.mkdir(parents=True, exist_ok=True)
    provenance.atomic_write_text(out, json.dumps(result, indent=2, sort_keys=True) + "\n")
    print(f"Wrote {out}")
    print(json.dumps(result, indent=2, sort_keys=True))
    return result


def manifest(
    *, datadir: Path = h1.DATADIR, out: Path = h1.MANIFEST, overwrite: bool = False
) -> dict:
    """Write research/data-manifest.json."""
    _refuse_existing(out, overwrite=overwrite)
    return data_manifest.write_manifest(datadir, out)


def proxy_check(
    *, datadir: Path = h1.DATADIR, record_dir: Path = h1.RECORD_DIR, overwrite: bool = False
) -> int:
    """Validate the Binance-as-Kraken proxy (ADR-0002); returns nonzero if
    the gate fails (the result is still written)."""
    out = record_dir / "proxy-check.json"
    _refuse_existing(out, overwrite=overwrite)
    return proxy_check_module.run(datadir, out)


def equity_curves(
    *,
    experiment: Path = h1.RECORD_DIR,
    datadir: Path = h1.DATADIR,
    out: Path | None = None,
    overwrite: bool = False,
) -> None:
    """Daily equity curves of the recorded BTC/EUR runs for the Pages demo."""
    out = out or (experiment / "equity-curves.json")
    _refuse_existing(out, overwrite=overwrite)
    equity_curves_module.build_equity_curves(experiment, datadir, out)
