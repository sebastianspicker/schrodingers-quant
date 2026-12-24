"""Read-only daily reconciliation between Freqtrade's trade DB and Kraken history.

Compares, for the bot's whitelisted pair(s):
  - every exchange order that is closed, or ended with a fill, maps to a DB
    order by exchange order id;
  - filled amount and (where the fee currency is the base asset) fee match
    within a tolerance relative to the order size, plus a tiny absolute floor;
  - cost in the quote currency, where both sides report one (floor one cent);
  - every filled, closed DB order dated inside the window appears in the
    exchange history (no dry-run or phantom fills);
  - no DB order marked open that the exchange reports closed or canceled;
  - no order open on the exchange that the DB does not know, and no DB order
    marked open that the exchange lists neither as open nor as closed;
  - base-asset balance vs. the sum of open-trade amounts (dust).

Opens the SQLite DB read-only (`file:...?mode=ro`). Credentials are read only
from the layered config and are never printed or logged. This module never
references any order-mutating ccxt method (create/cancel/edit order).

Exit code: 0 match, 3 mismatch, 1 error (including invalid arguments).
"""

import argparse
import json
import sqlite3
import sys
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sq.config import TRACKED_BASE_CONFIG, load_config
from sq.live import (
    CliArgumentParser,
    SafeMessageError,
    cli_error,
    db_path_from_url,
    exchange_api_key,
    read_only_uri,
    trade_db_error,
)

# ccxt and Freqtrade are imported inside the I/O functions, so the pure
# comparison (`reconcile`, the cursor helpers) is unit-testable without the image.

# Tolerances are an absolute floor plus a fraction of the larger compared value.
# At the pilot's EUR 8 stake an entry fills ~0.000108 BTC (docs/live-pilot.md
# section 7), so a fixed 1e-6 BTC would hide a ~0.9 % fill difference. 0.1 %
# relative is ~10 of Kraken's 1e-8 BTC amount-precision ticks at that size:
# far above float/rounding noise, far below a real fill or fee-rate error.
# The amount and fee floor is one precision tick. The dust floor is ten ticks,
# for the sub-tick remainders that fee deduction and truncation leave behind
# after each round trip (preflight's `dust_base`).
DEFAULT_RELATIVE_TOLERANCE = 1e-3
DEFAULT_AMOUNT_TOLERANCE = 1e-8
DEFAULT_FEE_TOLERANCE = 1e-8
DEFAULT_DUST_TOLERANCE = 1e-7
DEFAULT_MAX_PAGES = 20
COST_TOLERANCE = 0.01  # quote currency: one cent
# Wider than the daily schedule, so a skipped run leaves no unchecked gap.
DEFAULT_LOOKBACK = timedelta(days=7)


# --- Pure computation -------------------------------------------------------


class IncompleteExchangeHistoryError(SafeMessageError, RuntimeError):
    """The bounded exchange-history query may have omitted orders."""


@dataclass
class DbOrder:
    """The fields of one `orders` row needed for reconciliation."""

    order_id: str
    pair: str
    side: str
    status: str | None
    is_open: bool
    filled: float
    amount: float
    cost: float
    fee_base: float
    order_date: datetime | None = None


@dataclass
class ExchangeOrder:
    """The fields of one ccxt order needed for reconciliation."""

    order_id: str
    pair: str
    side: str
    status: str  # ccxt: "open" | "closed" | "canceled" | ...
    filled: float
    amount: float
    cost: float
    fee_cost: float | None
    fee_currency: str | None


@dataclass
class Mismatch:
    kind: str
    detail: str


def differs(a: float, b: float, absolute: float, relative: float) -> bool:
    """Whether `a` and `b` differ by more than `absolute + relative * max(|a|, |b|)`."""
    return abs(a - b) > absolute + relative * max(abs(a), abs(b))


def has_final_fill(order: ExchangeOrder) -> bool:
    """Whether the order's fill is settled and must be in the DB: closed, or
    ended otherwise (canceled, expired) with something filled."""
    return order.status != "open" and (order.status == "closed" or order.filled > 0)


def fees_not_compared(
    db_orders: list[DbOrder], exchange_orders: list[ExchangeOrder], base_currency: str
) -> list[str]:
    """Ids of filled orders whose fee `reconcile` could not check: the DB holds
    only the base-currency fee, so a quote-currency (or absent) fee is skipped."""
    known = {order.order_id for order in db_orders}
    return [
        order.order_id
        for order in exchange_orders
        if order.order_id in known
        and has_final_fill(order)
        and (order.fee_currency != base_currency or order.fee_cost is None)
    ]


def reconcile(
    db_orders: list[DbOrder],
    exchange_orders: list[ExchangeOrder],
    base_balance: float | None,
    open_trade_base_amount: float,
    base_currency: str,
    *,
    amount_tolerance: float = DEFAULT_AMOUNT_TOLERANCE,
    fee_tolerance: float = DEFAULT_FEE_TOLERANCE,
    dust_tolerance: float = DEFAULT_DUST_TOLERANCE,
    relative_tolerance: float = DEFAULT_RELATIVE_TOLERANCE,
    since: datetime | None = None,
) -> list[Mismatch]:
    """Pure comparison of DB state against exchange-reported state.

    With `since` (the start of the fetched exchange window), also checks the
    other direction: a closed DB order with a fill, dated inside the window,
    must appear in the exchange history (a dry-run or phantom fill would not).
    """
    mismatches: list[Mismatch] = []
    db_by_id = {order.order_id: order for order in db_orders}

    for exchange_order in exchange_orders:
        db_order = db_by_id.get(exchange_order.order_id)
        if exchange_order.status == "open" and db_order is None:
            mismatches.append(
                Mismatch(
                    "unknown_open_order",
                    f"exchange order {exchange_order.order_id} ({exchange_order.pair}) "
                    "is open on Kraken but has no matching DB order",
                )
            )
        if not has_final_fill(exchange_order):
            continue
        if db_order is None:
            mismatches.append(
                Mismatch(
                    "missing_db_order",
                    f"exchange order {exchange_order.order_id} ({exchange_order.pair}) "
                    "filled on Kraken but has no matching DB order",
                )
            )
            continue
        if differs(db_order.filled, exchange_order.filled, amount_tolerance, relative_tolerance):
            mismatches.append(
                Mismatch(
                    "amount_mismatch",
                    f"order {exchange_order.order_id}: DB filled {db_order.filled} vs "
                    f"exchange filled {exchange_order.filled}",
                )
            )
        if (
            db_order.cost > 0
            and exchange_order.cost > 0
            and differs(db_order.cost, exchange_order.cost, COST_TOLERANCE, relative_tolerance)
        ):
            mismatches.append(
                Mismatch(
                    "cost_mismatch",
                    f"order {exchange_order.order_id}: DB cost {db_order.cost} vs "
                    f"exchange cost {exchange_order.cost}",
                )
            )
        if exchange_order.fee_currency == base_currency and exchange_order.fee_cost is not None:
            if differs(
                db_order.fee_base, exchange_order.fee_cost, fee_tolerance, relative_tolerance
            ):
                mismatches.append(
                    Mismatch(
                        "fee_mismatch",
                        f"order {exchange_order.order_id}: DB fee_base {db_order.fee_base} vs "
                        f"exchange fee {exchange_order.fee_cost} {exchange_order.fee_currency}",
                    )
                )

    exchange_by_id = {order.order_id: order for order in exchange_orders}
    for db_order in db_orders:
        if not db_order.is_open:
            continue
        exchange_order = exchange_by_id.get(db_order.order_id)
        if exchange_order is None:
            mismatches.append(
                Mismatch(
                    "missing_open_order",
                    f"DB order {db_order.order_id} ({db_order.pair}) is open but Kraken lists "
                    "it neither as open nor as closed",
                )
            )
        elif exchange_order.status in ("closed", "canceled", "expired", "rejected"):
            mismatches.append(
                Mismatch(
                    "stale_open_order",
                    f"DB order {db_order.order_id} is open but exchange reports "
                    f"{exchange_order.status}",
                )
            )

    if since is not None:
        for db_order in db_orders:
            if (
                db_order.is_open
                or db_order.filled <= 0
                or db_order.order_date is None
                or db_order.order_date < since
                or db_order.order_id in exchange_by_id
            ):
                continue
            mismatches.append(
                Mismatch(
                    "missing_exchange_order",
                    f"DB order {db_order.order_id} ({db_order.pair}) has a fill of "
                    f"{db_order.filled} but is absent from the exchange history since "
                    f"{since.isoformat()}",
                )
            )

    if base_balance is not None:
        dust = base_balance - open_trade_base_amount
        if differs(base_balance, open_trade_base_amount, dust_tolerance, relative_tolerance):
            mismatches.append(
                Mismatch(
                    "dust",
                    f"{base_currency} balance {base_balance} vs sum of open trade amounts "
                    f"{open_trade_base_amount}: dust {dust}",
                )
            )

    return mismatches


def default_since(now: datetime) -> datetime:
    """The cursor without `--since`."""
    return now - DEFAULT_LOOKBACK


def oldest_open_order_date(db_orders: list[DbOrder]) -> datetime | None:
    """Earliest `order_date` among still-open DB orders, or None if there are none."""
    open_dates = [order.order_date for order in db_orders if order.is_open and order.order_date]
    return min(open_dates) if open_dates else None


def compute_effective_since(base_since: datetime, oldest_open: datetime | None) -> datetime:
    """The earlier of the default/explicit `--since` cursor and the oldest open order.

    A daily run being skipped must not let a stale open order fall outside the
    lookback window; the page bound (`--max-pages`) is unaffected,
    this only moves the pagination's starting cursor further back.
    """
    if oldest_open is not None and oldest_open < base_since:
        return oldest_open
    return base_since


# --- I/O ---------------------------------------------------------------


def parse_naive_utc(value: str | None) -> datetime | None:
    """Parse a sqlite `orders.order_date` value: stored as a naive UTC timestamp."""
    if not value:
        return None
    return datetime.fromisoformat(value).replace(tzinfo=UTC)


def parse_since(value: str) -> datetime:
    """The `--since` cursor, parsed like the forward report's: naive values are UTC."""
    import pandas as pd

    from sq.live.forward import parse_utc_arg

    try:
        stamp = parse_utc_arg(value)
    except (ValueError, TypeError) as exc:
        raise SafeMessageError("--since must be an ISO 8601 timestamp") from exc
    if pd.isna(stamp):
        raise SafeMessageError("--since must be an ISO 8601 timestamp")
    return stamp.to_pydatetime()


def read_db_orders(db_url: str, pairs: list[str]) -> tuple[list[DbOrder], dict[str, float]]:
    """Read orders for the given pairs and the open-trade base amount, read-only."""
    path = db_path_from_url(db_url)
    try:
        connection = sqlite3.connect(read_only_uri(path), uri=True)
    except sqlite3.Error as exc:
        raise trade_db_error(exc, path) from exc
    try:
        placeholders = ",".join("?" for _ in pairs)
        rows = connection.execute(
            f"""
            SELECT order_id, ft_pair, COALESCE(side, ft_order_side), status, ft_is_open,
                   COALESCE(filled, 0), COALESCE(amount, ft_amount), COALESCE(cost, 0),
                   COALESCE(ft_fee_base, 0), order_date
            FROM orders
            WHERE ft_pair IN ({placeholders})
            """,
            pairs,
        ).fetchall()
        db_orders = [
            DbOrder(
                order_id=row[0],
                pair=row[1],
                side=row[2],
                status=row[3],
                is_open=bool(row[4]),
                filled=row[5],
                amount=row[6],
                cost=row[7],
                fee_base=row[8],
                order_date=parse_naive_utc(row[9]),
            )
            for row in rows
        ]

        open_amount_rows = connection.execute(
            f"""
            SELECT pair, COALESCE(SUM(amount), 0)
            FROM trades
            WHERE is_open = 1 AND pair IN ({placeholders})
            GROUP BY pair
            """,
            pairs,
        ).fetchall()
        # Per pair: base amounts of different assets must never be summed together.
        open_trade_base_amounts = {pair: 0.0 for pair in pairs}
        open_trade_base_amounts.update({row[0]: row[1] for row in open_amount_rows})
    except sqlite3.Error as exc:
        raise trade_db_error(exc, path) from exc
    finally:
        connection.close()
    return db_orders, open_trade_base_amounts


def fetch_exchange_orders(
    client: Any, pair: str, since_ms: int, max_pages: int
) -> list[ExchangeOrder]:
    """Fetch closed orders for a pair since a cursor, paginated with a bound.

    Kraken paginates the account-wide ClosedOrders endpoint with an `ofs`
    offset.  Fetch account-wide pages first and filter by symbol afterwards:
    asking ccxt for one symbol can produce an empty filtered page even while
    later account pages still contain that symbol.  An empty account page is
    the only completion signal; reaching the configured bound raises instead
    of returning a prefix that could be reported as a clean reconciliation.

    The cursor goes to Kraken (`start`, matching open or close time), not to
    ccxt's `since`: ccxt also filters the returned page locally by open time,
    which would drop an order placed before the cursor and filled after it.
    """
    if max_pages <= 0:
        raise SafeMessageError("max_pages must be positive")

    orders: list[dict[str, Any]] = []
    seen_account_order_ids: set[str] = set()
    offset = 0
    for _ in range(max_pages):
        page = client.fetch_closed_orders(
            None,
            since=None,
            limit=None,
            params={"ofs": offset, "start": since_ms // 1000, "closetime": "both"},
        )
        if not page:
            break

        page_ids = {str(order.get("id")) for order in page if order.get("id") is not None}
        if not page_ids or page_ids & seen_account_order_ids:
            raise IncompleteExchangeHistoryError(
                "Kraken closed-order offset pagination did not return a distinct page"
            )
        seen_account_order_ids.update(page_ids)
        orders.extend(order for order in page if order.get("symbol") == pair)
        offset += len(page)
    else:
        raise IncompleteExchangeHistoryError(
            f"Kraken closed-order history reached the {max_pages}-page safety limit"
        )

    return [to_exchange_order(order, pair) for order in orders]


def to_exchange_order(order: dict[str, Any], pair: str) -> ExchangeOrder:
    return ExchangeOrder(
        order_id=str(order["id"]),
        pair=pair,
        side=order.get("side", ""),
        status=order.get("status", ""),
        filled=order.get("filled") or 0.0,
        amount=order.get("amount") or 0.0,
        cost=order.get("cost") or 0.0,
        fee_cost=(order.get("fee") or {}).get("cost"),
        fee_currency=(order.get("fee") or {}).get("currency"),
    )


def fetch_base_balance(client: Any, base_currency: str) -> float:
    """Read-only total (free + used) balance of the base currency."""
    balance = client.fetch_balance()
    # ccxt commonly omits zero-balance currencies from the per-currency mapping.
    # Treat omission as zero so an open DB position cannot skip the balance
    # comparison and incorrectly reconcile cleanly. `.F` is Kraken's rewards
    # balance, which Freqtrade adds to the plain one.
    amount = 0.0
    for code in (base_currency, f"{base_currency}.F"):
        entry = balance.get(code)
        if entry is None:
            continue
        total = entry.get("total") if isinstance(entry, dict) else None
        if total is None:
            raise SafeMessageError(f"Exchange balance for {code} had no total")
        amount += float(total)
    return amount


def build_arg_parser() -> argparse.ArgumentParser:
    parser = CliArgumentParser(description=__doc__)
    parser.add_argument(
        "--config",
        action="append",
        dest="configs",
        metavar="PATH",
        help=(
            "Layered config file list, later overrides earlier; may be repeated. "
            "Defaults to the tracked base config. Credentials must come from here."
        ),
    )
    parser.add_argument(
        "--since",
        help=(
            "ISO 8601 cursor, e.g. 2026-09-23T00:00:00Z; without a timezone it is UTC. "
            "Defaults to 7 days ago."
        ),
    )
    parser.add_argument("--max-pages", type=int, default=DEFAULT_MAX_PAGES)
    parser.add_argument(
        "--amount-tolerance",
        type=float,
        default=DEFAULT_AMOUNT_TOLERANCE,
        help="Absolute floor in base currency, added to the relative tolerance",
    )
    parser.add_argument(
        "--fee-tolerance",
        type=float,
        default=DEFAULT_FEE_TOLERANCE,
        help="Absolute floor in base currency, added to the relative tolerance",
    )
    parser.add_argument(
        "--dust-tolerance",
        type=float,
        default=DEFAULT_DUST_TOLERANCE,
        help="Absolute floor in base currency, added to the relative tolerance",
    )
    parser.add_argument(
        "--relative-tolerance",
        type=float,
        default=DEFAULT_RELATIVE_TOLERANCE,
        help="Fraction of the larger compared amount, fee or balance (default 0.1 %%)",
    )
    return parser


def main() -> int:
    import ccxt
    from freqtrade.enums import RunMode

    args = build_arg_parser().parse_args()
    config_paths = args.configs or [TRACKED_BASE_CONFIG]
    config = load_config(config_paths, RunMode.UTIL_NO_EXCHANGE)

    exchange_cfg = config.get("exchange", {})
    key = exchange_api_key(exchange_cfg)
    secret = exchange_cfg.get("secret") or ""
    if not key or not secret:
        raise SafeMessageError(
            "Reconciliation needs read-only exchange credentials from a layered config "
            "(e.g. config/local/secrets.json); none were found in the merged config."
        )

    pairs = exchange_cfg.get("pair_whitelist") or []
    if not pairs:
        raise SafeMessageError("No pairs in the merged config's exchange.pair_whitelist")

    base_since = parse_since(args.since) if args.since else default_since(datetime.now(UTC))

    db_orders, open_trade_base_amounts = read_db_orders(config["db_url"], pairs)

    # A skipped daily run must not push a still-open order outside the lookback
    # window: widen the cursor to the oldest open DB order if it predates
    # base_since. The page bound (--max-pages) is unchanged.
    since = compute_effective_since(base_since, oldest_open_order_date(db_orders))
    since_ms = int(since.timestamp() * 1000)

    client = ccxt.kraken({"enableRateLimit": True, "apiKey": key, "secret": secret})

    all_mismatches: list[Mismatch] = []
    unchecked_fees: list[str] = []
    for pair in pairs:
        base_currency = pair.split("/")[0]
        # Open before closed: an order that closes between the two reads is then in
        # both lists (the closed state wins) rather than in neither.
        open_orders = [to_exchange_order(o, pair) for o in client.fetch_open_orders(pair)]
        exchange_orders = fetch_exchange_orders(client, pair, since_ms, args.max_pages)
        closed_ids = {order.order_id for order in exchange_orders}
        exchange_orders += [o for o in open_orders if o.order_id not in closed_ids]
        base_balance = fetch_base_balance(client, base_currency)
        pair_db_orders = [order for order in db_orders if order.pair == pair]
        mismatches = reconcile(
            pair_db_orders,
            exchange_orders,
            base_balance,
            open_trade_base_amounts[pair],
            base_currency,
            amount_tolerance=args.amount_tolerance,
            fee_tolerance=args.fee_tolerance,
            dust_tolerance=args.dust_tolerance,
            relative_tolerance=args.relative_tolerance,
            since=since,
        )
        all_mismatches.extend(mismatches)
        unchecked_fees += fees_not_compared(pair_db_orders, exchange_orders, base_currency)

    report = {
        "pairs": pairs,
        "since": since.isoformat(),
        "match": not all_mismatches,
        "mismatches": [asdict(mismatch) for mismatch in all_mismatches],
        "fees_not_compared": unchecked_fees,
    }
    print(json.dumps(report, indent=2))
    return 0 if not all_mismatches else 3


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:  # noqa: BLE001 - top-level CLI error boundary
        # Deliberate SafeMessageErrors print their message; anything else only
        # its class name (see sq.live.cli_error).
        print(json.dumps({"error": cli_error(exc, "reconciliation")}, indent=2))
        sys.exit(1)
