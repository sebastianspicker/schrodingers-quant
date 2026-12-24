"""D2 harness: offline matched comparison of a baseline against a Jev filter.

Given a Freqtrade backtest trades export (or a list of trade dicts) and a
Jev `assessments.jsonl` file, computes two trade sets on the *same* trades:
  - baseline: every trade, unchanged.
  - filtered: only trades whose entry candidate had an "approve" assessment
    that was available within the decision window after the signal candle
    closed (a late or missing assessment excludes the trade, it does not
    include it).

Freqtrade's own trade records carry no candidate_id (confirm_trade_entry is
called before the Trade exists, so it cannot attach one to it). This module
therefore floors each trade's entry time to the timeframe (`--timeframe`) and
takes the recorded candidate for the same pair whose signal candle opened one
step earlier, i.e. closed exactly then, using the candidate payload embedded in
each assessment's `input` field. No other candle's candidate counts.

A candidate is recorded only after its signal candle closed, while a backtest
trade opens exactly at that close. An assessment therefore counts if it became
available within `--decision-window-minutes` (default 5) after the close: the
backtest fill approximates the slightly later live fill. The 5 minutes were
fixed on 2026-12-24, before any evaluation ran. Removing a trade does not
simulate a re-entry on the next candle.

Net return is measured against a fixed notional (`--wallet`), consistent with
H1's fixed-stake sizing (ADR-0005) and sq.research.metrics. If `--candles` is
given, marked-to-market drawdown is also reported for both trade sets,
reusing `sq.research.metrics.equity_curve`.

Run as `python -m sq.research jev-evaluate` (see `sq.research.__main__`).
"""

import argparse
import json
import math
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from sq.jev.protocol import parse_utc, read_jsonl
from sq.research.metrics import equity_curve, max_drawdown_pct

DEFAULT_TIMEFRAME = "4h"
DEFAULT_DECISION_WINDOW_MINUTES = 5.0


# --- loading ---------------------------------------------------------


def load_trades(source: Path | str | list[dict]) -> pd.DataFrame:
    """Load a Freqtrade backtest trades export (.zip/dir/file) or a list of
    trade dicts into a DataFrame with UTC `open_date`/`close_date`."""
    if isinstance(source, list):
        trades = pd.DataFrame(source)
    else:
        # Imported lazily: only needed for the file-export path; callers that
        # pass a plain list of dicts never need the Freqtrade result format.
        from freqtrade.data.btanalysis import load_backtest_data

        trades = load_backtest_data(Path(source))

    trades = trades.copy()
    trades["open_date"] = pd.to_datetime(trades["open_date"], utc=True)
    trades["close_date"] = pd.to_datetime(trades["close_date"], utc=True)
    return trades


def load_assessments(path: Path | str) -> list[dict]:
    return list(read_jsonl(Path(path), strict=True))


# --- matching ---------------------------------------------------------


def _candidate_pool_from_assessments(assessments: list[dict]) -> dict[str, list[dict]]:
    """One entry per candidate_id (the newest by available_at if duplicated),
    grouped by pair and sorted by signal_candle_time, then available_at."""
    best: dict[str, dict] = {}
    for record in assessments:
        candidate_id = record.get("candidate_id")
        if not candidate_id:
            continue
        input_payload = record.get("input") or {}
        pair = input_payload.get("pair")
        signal_candle_time = parse_utc(input_payload.get("signal_candle_time"))
        if pair is None or signal_candle_time is None:
            continue
        available_at = parse_utc(record.get("available_at"))
        entry = {
            "candidate_id": candidate_id,
            "pair": pair,
            "signal_candle_time": signal_candle_time,
            "decision": record.get("decision"),
            "available_at": available_at,
        }
        existing = best.get(candidate_id)
        if existing is None or (
            available_at is not None
            and (existing["available_at"] is None or available_at >= existing["available_at"])
        ):
            best[candidate_id] = entry

    by_pair: dict[str, list[dict]] = {}
    for entry in best.values():
        by_pair.setdefault(entry["pair"], []).append(entry)
    for pair_entries in by_pair.values():
        pair_entries.sort(
            key=lambda e: (
                e["signal_candle_time"],
                e["available_at"] or datetime.min.replace(tzinfo=UTC),
            )
        )
    return by_pair


MATCH_COLUMNS = ["open_date", "pair", "candidate_id", "reason", "included"]


def match_trades(
    trades: pd.DataFrame,
    assessments: list[dict],
    timeframe: str = DEFAULT_TIMEFRAME,
    decision_window_minutes: float = DEFAULT_DECISION_WINDOW_MINUTES,
) -> pd.DataFrame:
    """One row per trade (trades sorted by open_date), with a match `reason`
    and `included` flag for the filtered comparison.

    reason:
      - "approved": a candidate matched, its newest assessment was available
        within the decision window and decided "approve" -> included in the
        filtered set.
      - "rejected": matched, available in time, decision != "approve".
      - "late_or_missing_availability": matched, but the assessment became
        available at or after the end of the decision window (would be leakage
        to use it), or has no usable `available_at`.
      - "no_assessment": no recorded, assessed candidate for that pair on the
        candle that closed at the trade's entry candle open.
    Each candidate is matched to at most one trade.
    """
    if not 0 < decision_window_minutes < math.inf:
        raise ValueError(f"decision window must be positive, got {decision_window_minutes}")
    step = pd.Timedelta(timeframe)
    window = pd.Timedelta(minutes=decision_window_minutes)
    # Several ids for one pair and candle (a changed strategy): the newest wins.
    pool = {
        (pair, entry["signal_candle_time"]): entry
        for pair, entries in _candidate_pool_from_assessments(assessments).items()
        for entry in entries
    }
    sorted_trades = trades.sort_values("open_date").reset_index(drop=True)

    rows = []
    for trade in sorted_trades.itertuples():
        entry_open = trade.open_date.floor(step)
        match = pool.pop((trade.pair, entry_open - step), None)
        if match is None:
            reason = "no_assessment"
        elif match["available_at"] is None or match["available_at"] >= entry_open + window:
            reason = "late_or_missing_availability"
        elif match["decision"] != "approve":
            reason = "rejected"
        else:
            reason = "approved"
        rows.append(
            {
                "open_date": trade.open_date,
                "pair": trade.pair,
                "candidate_id": None if match is None else match["candidate_id"],
                "reason": reason,
                "included": reason == "approved",
            }
        )

    return pd.DataFrame(rows, columns=MATCH_COLUMNS)


# --- summary -----------------------------------------------------------


def _provenance(assessments: list[dict]) -> list[dict]:
    """Which model, prompt and strategy versions produced the records, with counts."""
    keys = ("model", "model_version", "prompt_version", "strategy_version")
    counts: Counter = Counter()
    for record in assessments:
        fields = {**record, "strategy_version": (record.get("input") or {}).get("strategy_version")}
        counts[tuple(None if fields.get(k) is None else str(fields[k]) for k in keys)] += 1
    return [{**dict(zip(keys, values, strict=True)), "count": n} for values, n in counts.items()]


def _trade_set_summary(trades: pd.DataFrame, wallet: float, candles: pd.DataFrame | None) -> dict:
    trade_count = len(trades)
    if trade_count == 0:
        summary = {
            "trade_count": 0,
            "net_return_pct": 0.0,
            "final_equity": wallet,
        }
    else:
        final_equity = wallet + float(trades["profit_abs"].sum())
        summary = {
            "trade_count": trade_count,
            "net_return_pct": round((final_equity / wallet - 1) * 100, 4),
            "final_equity": round(final_equity, 2),
        }

    if candles is not None and trade_count > 0:
        equity = equity_curve(trades, candles, wallet)
        summary["mtm_max_drawdown_pct"] = round(max_drawdown_pct(equity, initial=wallet), 4)
    elif candles is not None:
        summary["mtm_max_drawdown_pct"] = 0.0

    return summary


def evaluate(
    trades: pd.DataFrame,
    assessments: list[dict],
    *,
    wallet: float,
    candles: pd.DataFrame | None = None,
    timeframe: str = DEFAULT_TIMEFRAME,
    decision_window_minutes: float = DEFAULT_DECISION_WINDOW_MINUTES,
) -> dict:
    """Baseline vs. filtered comparison report; see the module docstring."""
    if trades.empty:
        # Nothing to compare (also covers a frame without any columns).
        empty = trades.iloc[0:0]
        return {
            "baseline": _trade_set_summary(empty, wallet, candles),
            "filtered": _trade_set_summary(empty, wallet, candles),
            "skipped_trades": 0,
            "trades_lost_for_lack_of_timely_assessment": 0,
            "rejected_trades": 0,
            "reason_counts": {},
            "provenance": _provenance(assessments),
        }

    sorted_trades = trades.sort_values("open_date").reset_index(drop=True)
    matches = match_trades(sorted_trades, assessments, timeframe, decision_window_minutes)

    filtered_trades = sorted_trades[matches["included"].to_numpy()]
    reason_counts = matches["reason"].value_counts().to_dict()
    skipped = int((~matches["included"]).sum())
    lost_for_lack_of_assessment = int(
        reason_counts.get("no_assessment", 0) + reason_counts.get("late_or_missing_availability", 0)
    )

    return {
        "baseline": _trade_set_summary(sorted_trades, wallet, candles),
        "filtered": _trade_set_summary(filtered_trades, wallet, candles),
        "skipped_trades": skipped,
        "trades_lost_for_lack_of_timely_assessment": lost_for_lack_of_assessment,
        "rejected_trades": int(reason_counts.get("rejected", 0)),
        "reason_counts": {str(k): int(v) for k, v in reason_counts.items()},
        "provenance": _provenance(assessments),
    }


# --- CLI (subcommand of `python -m sq.research`, see __main__.py) --------


def _positive_float(text: str) -> float:
    value = float(text)
    if not 0 < value < math.inf:
        raise argparse.ArgumentTypeError(f"must be positive and finite, got {text}")
    return value


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--trades", required=True, help="Backtest trades export (.zip or directory)"
    )
    parser.add_argument("--assessments", required=True, help="Path to assessments.jsonl")
    parser.add_argument(
        "--wallet", type=_positive_float, required=True, help="Fixed notional, e.g. the H1 stake"
    )
    parser.add_argument(
        "--decision-window-minutes",
        type=_positive_float,
        default=DEFAULT_DECISION_WINDOW_MINUTES,
        help="How long after the signal candle closed an assessment still counts",
    )
    parser.add_argument("--candles", help="Optional Freqtrade datadir for mark-to-market drawdown")
    parser.add_argument("--pair", default="BTC/EUR")
    parser.add_argument("--timeframe", default=DEFAULT_TIMEFRAME)
    parser.add_argument("--out")


def run(args: argparse.Namespace) -> None:
    trades = load_trades(args.trades)
    assessments = load_assessments(args.assessments)

    candles = None
    if args.candles:
        from freqtrade.data.history import load_pair_history

        candles = load_pair_history(
            pair=args.pair, timeframe=args.timeframe, datadir=Path(args.candles)
        )

    report = evaluate(
        trades,
        assessments,
        wallet=args.wallet,
        candles=candles,
        timeframe=args.timeframe,
        decision_window_minutes=args.decision_window_minutes,
    )
    report["generated_at"] = datetime.now(UTC).isoformat()
    text = json.dumps(report, indent=2, sort_keys=False)
    print(text)
    if args.out:
        Path(args.out).write_text(text + "\n")
