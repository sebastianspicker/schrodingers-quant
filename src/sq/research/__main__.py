"""`python -m sq.research <subcommand>`: reproducible commands for the H1
hypothesis (research/hypotheses/H1.md). The backtest subcommands run inside the
pinned Freqtrade image via the `research` Compose service (`make research
ARGS=<subcommand>`); stats and physics run without it, and jev-evaluate needs
Freqtrade only to read a backtest export. The
experiment definition is h1.py; the steps are in pipeline.py.

The subcommands that write records refuse to replace an existing one unless
--overwrite is given (heldout has no such flag). stats and physics always
rewrite their output.

Subcommands:
  manifest                        Write research/data-manifest.json
  proxy-check                     Validate the Binance-as-Kraken proxy (ADR-0002)
  bias                            lookahead-analysis + recursive-analysis for H1 (train+validation)
  train                           Backtest H1 on BTC/EUR, train period, base + stress fee
  validation                      Backtest H1 on BTC/EUR, validation period, base + stress fee
  h2-train                        H2 (vol-targeted sizing) on BTC/EUR, train period, base + stress
                                   fee; sanity only
  h2-validation                   H2 (vol-targeted sizing) on BTC/EUR, validation period, base +
                                   stress fee; sanity only
  sensitivity                     10/5 and 55/20 channel variants, train+validation span, base fee
  eth-robustness                  H1 on ETH/EUR, train+validation span, base fee
  heldout                         H1 on BTC/EUR, held-out period, base + stress fee.
                                   Already evaluated (ADR-0005); refused while its records exist.
  benchmark <train|validation|heldout> [PAIR]
                                   Buy-and-hold return/drawdown for a period
                                   (default pair BTC/EUR)
  equity-curves                   Daily equity curves of the recorded BTC/EUR runs
                                   for the Pages demo
  stats                           Statistical assessment of the recorded equity curves
                                   (bootstrap intervals, random-timing benchmark, ...);
                                   runs without the image: make stats
  physics                         Physics-informed assessment of the record (stylized facts,
                                   surrogate and model nulls, forward-protocol calibration,
                                   growth, trials ledger); no image: make physics
  jev-evaluate                    Offline baseline-vs-filter comparison of Jev's
                                   recorded assessments
"""

import argparse
import sys
from pathlib import Path

from sq.research import h1, h2

# Sensitivity is reported once over the combined train+validation span (H1.md: "on
# train + validation only"), never on the held-out period, and never used to select
# a strategy.
H1_RUNS = {
    "train": h1.TRAIN_RUNS,
    "validation": h1.VALIDATION_RUNS,
    "sensitivity": h1.SENSITIVITY_RUNS,
    "eth-robustness": h1.ETH_ROBUSTNESS_RUNS,
    "heldout": h1.HELDOUT_RUNS,
}

# `pipeline` imports Freqtrade and is loaded only by the subcommands that need
# it, so `stats` works on a development machine without the image.


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m sq.research",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    subparsers = parser.add_subparsers(dest="subcommand")
    writes = argparse.ArgumentParser(add_help=False)
    writes.add_argument("--overwrite", action="store_true", help="Replace existing records")

    subparsers.add_parser("manifest", parents=[writes], help="Write research/data-manifest.json")
    subparsers.add_parser(
        "proxy-check", parents=[writes], help="Validate the Binance-as-Kraken proxy (ADR-0002)"
    )
    subparsers.add_parser(
        "bias", help="lookahead-analysis + recursive-analysis for H1 (train+validation)"
    )
    subparsers.add_parser(
        "train", parents=[writes], help="Backtest H1 on BTC/EUR, train period, base + stress fee"
    )
    subparsers.add_parser(
        "validation",
        parents=[writes],
        help="Backtest H1 on BTC/EUR, validation period, base + stress fee",
    )
    subparsers.add_parser(
        "h2-train",
        parents=[writes],
        help="H2 (vol-targeted sizing) on BTC/EUR, train period, base + stress fee; sanity only",
    )
    subparsers.add_parser(
        "h2-validation",
        parents=[writes],
        help="H2 (vol-targeted sizing) on BTC/EUR, validation period, base + stress fee; "
        "sanity only",
    )
    subparsers.add_parser(
        "sensitivity",
        parents=[writes],
        help="10/5 and 55/20 channel variants, train+validation span, base fee",
    )
    subparsers.add_parser(
        "eth-robustness",
        parents=[writes],
        help="H1 on ETH/EUR, train+validation span, base fee",
    )
    subparsers.add_parser(
        "heldout",
        help="H1 on BTC/EUR, held-out period, base + stress fee. Already evaluated "
        "(ADR-0005); refused while its records exist.",
    )

    benchmark_parser = subparsers.add_parser(
        "benchmark",
        parents=[writes],
        help="Buy-and-hold return/drawdown for a period (default pair BTC/EUR)",
    )
    benchmark_parser.add_argument("period", choices=list(h1.BENCHMARK_PERIODS))
    benchmark_parser.add_argument("pair", nargs="?", default=h1.PAIR)

    subparsers.add_parser(
        "equity-curves",
        parents=[writes],
        help="Daily equity curves of the recorded BTC/EUR runs for the Pages demo",
    )

    stats_parser = subparsers.add_parser(
        "stats", help="Statistical assessment of the recorded equity curves (no image needed)"
    )
    stats_parser.add_argument(
        "--experiment",
        type=Path,
        default=default_experiment_dir(),
        help="Experiment directory holding equity-curves.json (default: H1's)",
    )
    stats_parser.add_argument(
        "--out", type=Path, help="Output path (default: <experiment>/statistics.json)"
    )

    physics_parser = subparsers.add_parser(
        "physics", help="Physics-informed assessment of the recorded experiment (no image needed)"
    )
    physics_parser.add_argument("--experiment", type=Path, default=default_experiment_dir())
    physics_parser.add_argument(
        "--candles", type=Path, required=True, help="Gzip CSV of Binance BTC/EUR 4h candles"
    )
    physics_parser.add_argument(
        "--ledger", type=Path, required=True, help="Research-trials ledger JSON"
    )
    physics_parser.add_argument("--out", type=Path, help="Output path (default: physics.json)")
    physics_parser.add_argument("--null-trials", type=trial_count, default=None)
    physics_parser.add_argument("--calibration-trials", type=trial_count, default=None)
    physics_parser.add_argument("--first-passage-trials", type=trial_count, default=None)

    jev_parser = subparsers.add_parser(
        "jev-evaluate", help="Offline baseline-vs-filter comparison of Jev's recorded assessments"
    )
    from sq.research import jev_evaluation

    jev_evaluation.add_arguments(jev_parser)

    return parser


def trial_count(text: str) -> int:
    """A Monte Carlo trial count: an integer of at least the recorded prefix,
    checked before a run of several minutes rather than after it."""
    from sq.research.physics import PREFIX_TRIALS

    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"expected an integer, got {text!r}") from None
    if value < PREFIX_TRIALS:
        raise argparse.ArgumentTypeError(
            f"must be at least {PREFIX_TRIALS} (the recorded per-trial prefix), got {value}"
        )
    return value


def write_offline(args: argparse.Namespace) -> None:
    """The subcommands that run without the image: stats and physics."""
    if args.subcommand == "stats":
        from sq.research import statistics

        statistics.write_statistics(args.experiment, args.out)
        return
    from sq.research import physics

    overrides = {
        key: value
        for key, value in (
            ("null_trials", args.null_trials),
            ("calibration_trials", args.calibration_trials),
            ("first_passage_trials", args.first_passage_trials),
        )
        if value is not None
    }
    physics.write_physics(args.experiment, args.candles, args.ledger, args.out, **overrides)


def default_experiment_dir() -> Path:
    """H1's record directory: the container path when it exists (the
    `research` service), else the path inside this checkout."""
    if h1.RECORD_DIR.exists():
        return h1.RECORD_DIR
    return Path(__file__).resolve().parents[3] / "research" / "experiments" / "H1"


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    if args.subcommand is None:
        parser.print_usage()
        return 2
    if args.subcommand in ("stats", "physics"):
        if args.out is not None and not args.out.parent.is_dir():
            parser.error(f"{args.subcommand}: --out directory {args.out.parent} does not exist")
        # Bad or missing records are a one-line message and exit 2, as in the desk.
        try:
            write_offline(args)
        except KeyError as exc:
            parser.error(f"{args.subcommand}: missing key {exc} in the experiment's records")
        except (OSError, ValueError, TypeError) as exc:
            parser.error(f"{args.subcommand}: {exc}")
        return 0

    if args.subcommand == "jev-evaluate":
        from sq.research import jev_evaluation

        jev_evaluation.run(args)
        return 0

    from sq.research import pipeline

    if args.subcommand == "manifest":
        pipeline.manifest(overwrite=args.overwrite)
    elif args.subcommand == "proxy-check":
        return pipeline.proxy_check(overwrite=args.overwrite)
    elif args.subcommand == "bias":
        pipeline.bias()
    elif args.subcommand == "h2-train":
        for run in h2.TRAIN_RUNS:
            pipeline.backtest(run, record_dir=h2.RECORD_DIR, overwrite=args.overwrite)
    elif args.subcommand == "h2-validation":
        for run in h2.VALIDATION_RUNS:
            pipeline.backtest(run, record_dir=h2.RECORD_DIR, overwrite=args.overwrite)
    elif args.subcommand in H1_RUNS:
        runs = H1_RUNS[args.subcommand]
        if args.subcommand == "heldout":
            # Finish a partial held-out run (e.g. stress failed after base was
            # recorded); with every record present, backtest() refuses the first.
            missing = [r for r in runs if not (h1.RECORD_DIR / f"{r.name}.json").exists()]
            runs = missing or runs
            # Run once, after the strategy is frozen (research/hypotheses/H1.md).
            print(
                "sq.research heldout: this evaluates H1's predeclared held-out",
                file=sys.stderr,
            )
            print(
                "period (2024-07-01 -> 2026-09-20). Run this once, only after the",
                file=sys.stderr,
            )
            print("strategy is frozen, per research/hypotheses/H1.md.", file=sys.stderr)
        for run in runs:
            # heldout has no --overwrite.
            pipeline.backtest(run, overwrite=getattr(args, "overwrite", False))
    elif args.subcommand == "benchmark":
        pipeline.benchmark(args.period, args.pair, overwrite=args.overwrite)
    elif args.subcommand == "equity-curves":
        pipeline.equity_curves(overwrite=args.overwrite)
    return 0


if __name__ == "__main__":
    sys.exit(main())
