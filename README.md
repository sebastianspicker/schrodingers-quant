<img src="pages/assets/favicon.svg" alt="" width="56" height="56">

# Schrödingers Quant

[![CI](https://github.com/sebastianspicker/schrodingers-quant/actions/workflows/ci.yml/badge.svg)](https://github.com/sebastianspicker/schrodingers-quant/actions/workflows/ci.yml)
[![Demo](https://img.shields.io/badge/demo-GitHub%20Pages-1f4e9c)](https://sebastianspicker.github.io/schrodingers-quant/)

> **Archived research example.** This repository is no longer maintained and is provided "as is", without warranty or support. It addresses the research question of whether a predeclared breakout strategy holds up under an honest backtest and forward test, using Freqtrade on Kraken. **Alternatives:** [Freqtrade](https://www.freqtrade.io/), [Hummingbot](https://hummingbot.org/). See [Alternatives](#alternatives).

Schrödingers Quant is a cryptocurrency trading research project built around
Freqtrade: one recorded strategy, an offline analysis desk and tools for forward
paper trading on Kraken. The bot is both trading and not trading until you
look at the config. Out of the box, it is **not trading**.

> _Claude was used to polish and proof-read the code and documentation of this repository._

<details>
<summary>Status and limitations</summary>

**Exploratory trading research software.** Developed independently alongside
my main professional work, Schrödingers Quant is an archived research
example for testing trading strategies and exploring Jev as an optional model filter.
The tracked setup starts stopped in dry-run mode; Jev currently has only a
placeholder provider and has not been evaluated with a real model. This is
a research starting point to inspect and adapt, not a ready-to-use trading
product.

**Disclaimer.** The code, backtests and any model outputs are for research
and education, not financial, investment or legal advice or consulting.
Simulated results do not establish a trading edge or predict future returns.
You are responsible for validating changes, checking applicable obligations,
configuring any deployment and decisions involving funds. Live trading can
lose money; use at your own risk.

</details>

## In short

- **What it is.** A cryptocurrency spot trading bot built on
  [Freqtrade](https://www.freqtrade.io/), set up for Kraken and a small Debian
  VPS, and meant to run unattended around the clock. The repository holds one
  strategy (H1), the research that decided whether to run it, and the
  operations around it: health checks, backups, restore, systemd units and
  runbooks.
- **What it does as shipped.** Nothing with real money. The tracked
  configuration runs in dry-run (simulated orders only), contains no exchange
  credentials, and starts the bot in the `stopped` state. A real order needs
  an operator to add keys, apply the live overlay and send `/start`.
- **What the evidence says.** H1 passed the test written for it before the
  data was run, by a narrow margin and on simulated fills. The verdict is
  *GO, marginal*: enough for forward paper trading and a €10 live execution
  test, not for more capital ([experiment record](research/experiments/H1/record.md)).
  A statistical assessment of the record shows that the mean trade's 95 %
  interval includes zero and that H1's timing is not shown to beat random
  timing at the same exposure, so the result is not read as an edge
  ([ADR-0006](docs/adr/0006-evidence-standard.md)).
- **Where it stands.** Dry-run only. Nothing has been deployed, funded or
  traded live ([status](docs/status.md)).

The research and trading paths are separate. The shipped configuration uses
simulated orders; live execution requires an explicit operator decision.

```mermaid
flowchart LR
    Record[Recorded market data] --> Research[Backtest and analysis desk]
    Research --> Report[Results and limitations]
    Market[Current market data] --> Strategy[H1 strategy in Freqtrade]
    Strategy --> Paper[Simulated orders by default]
    Paper --> Forward[Forward test report]
    Report --> Review[Operator reviews the evidence]
    Forward --> Review
```

For what runs where, what happens when a candle closes and how a STOP reaches
the operator, see [How it works](docs/architecture.md#how-it-works).

## For a quant trader

Start with `make desk`: an offline decision report built from the archived
record, with monthly strategy/benchmark returns, time underwater, winner
concentration, 25–100% fixed-stake cash sleeves and optional hosting economics.
It writes `build/desk/report.md`, `report.json` and `monthly-returns.csv` without
Docker, market downloads or another backtest.

```sh
make desk
make desk ARGS="--monthly-cost-eur 10"  # replace the illustrative cost with yours
```

On the held-out base record, the last equity high was 641 days before the end;
removing the two largest winners leaves −25.84 percentage points of rounded
trade returns. These diagnostics help assess whether the experiment deserves
time and capital; they do not establish an edge. See the
[trader workflow](docs/trader-workflow.md).

Forward protocol v2 now has:

- an incremental SQLite candle archive;
- actual filled-order timestamps;
- separate fixed-stake and account returns;
- full-history H2 sizing;
- implemented P1/P2 gates.

Daily reports preserve STOP incidents and reject changed window contracts.

The Compose `tools` service is bounded to one CPU and 512 MiB; local `make`
targets such as `make physics` (peak about 0.5 GB RAM) and `make desk` run
unbounded on the host. Research stays on the workstation.
[ADR-0007](docs/adr/0007-trader-workbench.md) records the corrected contracts
and limits.

## Screenshot tour

The [interactive demo](https://sebastianspicker.github.io/schrodingers-quant/)
is the backtest record of H1 as one page: specification, summary, results by
period, protocol, limitations and system. It runs in your browser from three static
JSON files; there is no bot or exchange behind it.

### 1. Results against buy-and-hold

H1 buys BTC/EUR when a 4h close breaks the 20-day high and sells when it breaks
the 10-day low. Both H1 and buy-and-hold are marked to market, fees included,
on a fixed €1,000 stake. Next to the recorded return, CAGR and drawdown, the
page computes volatility, Sharpe and Sortino ratios, beta, and trade statistics
(mean trade, t-statistic, profit factor, concentration) from the recorded
series. On held-out data the mean trade has t ≈ 0.73, and the two largest
trades carry the result. The page also shows a statistical assessment
section: bootstrap intervals and a random-timing benchmark at equal exposure.
[Open the held-out run](https://sebastianspicker.github.io/schrodingers-quant/?period=heldout&cost=base).

![Held-out period: statistics tables and the equity chart; H1 ends at €1,398 against €1,186 for buy-and-hold](pages/assets/screenshots/heldout.png)

### 2. Where it lags

In a strong bull market, buy-and-hold wins by a wide margin (+265 % against
+67 %, at a similar drawdown).
[Open the validation run](https://sebastianspicker.github.io/schrodingers-quant/?period=validation&cost=base).

![Validation period: H1 returns 67 % while buy-and-hold returns 265 %](pages/assets/screenshots/validation.png)

### 3. Stress the costs

Switch to 1.0 % per side to see how much fees and slippage matter. Hover over
the chart, or use the arrow keys, to read the equity on any day.
[Open the stress run](https://sebastianspicker.github.io/schrodingers-quant/?period=heldout&cost=stress).

![Equity chart with a tooltip showing both curves on 5 Dec 2025](pages/assets/screenshots/tooltip.png)

### 4. Protocol

The decision rule with thresholds and margins, the disclosed deviation (the
held-out window was run twice), and the bias and proxy checks.

![Decision table, protocol deviation and checks](pages/assets/screenshots/decision.png)

### 5. System

Freqtrade is the only component that places orders. Everything else only
checks, records or watches.

![Diagram: Kraken, the Freqtrade container, the trade database, read-only checks, the optional model worker and host timers](pages/assets/screenshots/system.png)

The page also works on a phone and follows your system's dark mode.

<img src="pages/assets/screenshots/mobile-dark.png" alt="The demo on a phone in dark mode, showing the held-out statistics" width="300">

## What's in it

- **A tested strategy.** `H1ChannelBreakout` is a long-only channel breakout
  on BTC/EUR 4h candles: it enters on a break of the 20-day high, exits on a
  break of the 10-day low, and has a −20 % catastrophe stop plus Freqtrade's
  protections. It was [predeclared](research/hypotheses/H1.md), checked for
  lookahead bias, and evaluated on held-out data, including the disclosed sizing correction.
  The result is GO, but
  only just, and the [experiment record](research/experiments/H1/record.md)
  explains why that is weak evidence.
- **Statistics with uncertainty.** Bootstrap intervals for the mean trade, a
  block-bootstrap interval for the Sharpe ratio, an exposure-matched
  random-timing benchmark, a constant-exposure benchmark and a power analysis,
  rebuilt by `make stats` from the recorded curves and shown on the demo page
  ([ADR-0006](docs/adr/0006-evidence-standard.md)).
- **Physics-informed nulls and a calibrated test.** The market's stylized
  facts (tail index, Hurst exponent, permutation entropy, multifractal
  intermittency), H1 replayed on surrogate and simulated markets that keep
  selected features of those facts, the forward protocol's model-conditioned GO rates under
  such markets, the stop as a first-passage problem, time-average growth and
  Kelly sizing, and a ledger of every evaluation of a rule on recorded data with
  the deflated Sharpe ratio. Rebuilt by `make physics` without Docker and shown on the demo
  page ([ADR-0008](docs/adr/0008-physics-informed-nulls.md),
  [physics](docs/physics.md)). None of it is evidence of an edge; it sharpens
  the test.
- **A forward test with rules fixed in advance.** `make forward-report` reads
  the dry-run trade database and public candles, read-only, and checks the
  predeclared criteria F1 to F4 ([forward test](docs/forward-test.md)).
- **Safe defaults.** Spot only, dry-run, no credentials,
  `initial_state: stopped`. `make validate` rejects tracked config that drifts
  from those defaults, and the project exchange helpers are read-only.
- **Operations for one small VPS.** A health check that pings a dead-man's
  switch, consistent SQLite backups with optional restic, a restore that leaves
  the bot stopped, image pruning, hardened systemd units, a
  [Debian 13 runbook](ops/README.md) and a
  [14-day soak checklist](ops/soak-checklist.md).
- **Read-only live tooling.** `make preflight` checks whether a stake can enter
  and still exit at the stop after fees, minimums and precision;
  `make preflight-live` additionally requires authenticated fee and balance
  reads. `make reconcile` compares the trade database with bounded Kraken
  history and fails if that history may be incomplete. None can place or
  cancel an order.
- **An optional model filter (Jev).** A worker without exchange credentials can
  approve or reject entry candidates. Exits never wait for it, and a missing
  answer blocks the entry. There is no real model provider yet; see
  [Jev](docs/jev.md).

## Quick start

You need Docker with Compose, [uv](https://docs.astral.sh/uv/) and
[shellcheck](https://www.shellcheck.net/) (`brew install shellcheck` or
`apt install shellcheck`).

```sh
git clone https://github.com/sebastianspicker/schrodingers-quant.git
cd schrodingers-quant
uv sync --locked --group dev
make ci        # unit tests, lint, Compose checks, and base/live/VPS config validation
make up        # dry-run bot; starts in state "stopped" and opens no trades (no API or Telegram is enabled)
make logs      # expect a log line naming the state STOPPED
make down
```

`make ci` includes the unit suite plus Docker-based config and integration
checks. `make test` alone needs only uv. `make help` lists every target. Passing checks show that the Compose files,
configuration and strategy load. They don't show exchange connectivity, real
fills or profitability.

To run the bot on a server, follow the [Debian 13 runbook](ops/README.md). The
[live pilot runbook](docs/live-pilot.md) covers going live with €10, including
the drills and stop conditions that must come first.

## Adapting it

The strategy and exchange are configuration, not architecture:

- Pairs, stake and exchange live in `config/base.json`; the protections live in
  the strategy class (`user_data/strategies/H1ChannelBreakout.py`). Local and
  secret overlays go in the git-ignored `config/local/`.
- Strategies are plain Freqtrade files in `user_data/strategies/`. They don't
  import project code, so any Freqtrade install can load them.
- Before trusting a new strategy, write a hypothesis in `research/hypotheses/`
  with its rules, periods and pass criteria, then run the held-out period once.
  `make research` (`src/sq/research/`) shows how H1 was evaluated.

The live tooling (`sq.live`) and the research data proxy assume Kraken with EUR
pairs. Other exchanges need changes there and a fresh preflight run.

## Repository layout

| Path | Contents |
| --- | --- |
| `compose.yaml` | The pinned Freqtrade image and every service: bot, Jev worker, tools and research |
| `config/` | Freqtrade config layers: `base.json` (dry-run), `live.json` (explicit live overlay), `examples/`, ignored `local/` |
| `user_data/strategies/` | `H1ChannelBreakout` (frozen), `H1JevShadow` (optional model filter) |
| `src/sq/` | Project package: config validation, read-only live tools (including the forward report), Jev worker, research pipeline, analysis and statistics |
| `tests/` | Unit tests of the research, live-tooling and ops logic; no Docker needed (`make test`) |
| `research/data/`, `research/ledger.json` | Tracked proxy candles (with their own manifest) for workstation research, and the research-trials ledger (ADR-0008) |
| `research/` | Hypotheses (H1, and the predeclared successor H2), research configs, experiment records, research-only strategies |
| `ops/` | Host side: health ping, backup and restore, retention, systemd units, runbooks |
| `pages/` | The GitHub Pages demo and its screenshots |
| `docs/` | [Status](docs/status.md), [architecture](docs/architecture.md), [research decision](docs/adr/0005-h1-go-after-sizing-correction.md), [evidence standard](docs/adr/0006-evidence-standard.md), [forward test](docs/forward-test.md), [operations](docs/operations.md), [live pilot](docs/live-pilot.md), [Jev](docs/jev.md) |

Research, backtests and model work run on a development machine, never on the
VPS.

## Project status

Archived research example. It addresses the research question of whether a predeclared breakout strategy holds up under an honest backtest and forward test, using Freqtrade on Kraken. It is no longer maintained and is provided "as is". It ships in dry-run and stopped; nothing was deployed, funded or traded live, and the 14-day forward paper test and the successor hypothesis [H2](research/hypotheses/H2.md) were not run. Nothing here is financial advice. Review and test everything before reuse; responsibility for adapting it lies with you. See [status](docs/status.md) for what was verified and what was not.

## Contributing and security

This repository is archived and no longer accepts issues or pull requests; see [ARCHIVE.md](ARCHIVE.md). [CONTRIBUTING](CONTRIBUTING.md) records how it was maintained.
Report vulnerabilities privately as described in [SECURITY](SECURITY.md).
Never paste API keys, account exports or trade databases into an issue.

## Alternatives

This project is archived. These projects are maintained and cover related ground.

| Project | What it is | Type | Link |
|---|---|---|---|
| Freqtrade | Open-source crypto trading bot | open source | [freqtrade.io](https://www.freqtrade.io/) |
| Hummingbot | Market-making and trading bot framework | open source | [hummingbot.org](https://hummingbot.org/) |

## License

[MIT](LICENSE)

## Glossary

| Term | Meaning here |
| --- | --- |
| Dry-run | Freqtrade's simulation mode: the bot runs its strategy on live market data but sends no orders. |
| `stopped` state | The bot process runs but opens no trades until an operator sends `/start`. |
| Live overlay | `config/live.json`, the config layer that switches off dry-run. It is only applied explicitly. |
| Held-out period | Data (2024-07-01 → 2026-09-20) reserved for evaluation after freezing the strategy; now spent, including the disclosed sizing-correction rerun. |
| Marked to market | Valuing an open position at the current price on every close, not only when it is sold. |
| Drawdown | The fall from the highest equity reached so far to a later low, as a percentage. |
| Catastrophe stop | H1's fixed −20 % stop from the entry price, a last-resort exit rather than the normal one. |
| Forward paper trading | Running the strategy in dry-run on data that did not exist when it was chosen. |
| Soak | A 14-day unattended dry-run on the VPS, with drills, before any live money. |
| Dead-man's switch | An external monitor that alerts when the bot's regular health ping stops arriving. |
| Bootstrap interval | A range for a statistic obtained by resampling the observed trades or days many times; a 95 % interval that includes zero means the data cannot rule out a zero mean. |
| Random timing at equal exposure | Placing the strategy's own trade durations at random in the period; a benchmark for whether *when* it was long mattered. |
| Forward criteria (F1–F4) | The forward test's predeclared implementation and execution checks (signal fidelity, realized cost, drawdown, 30 closed trades), fixed before the test starts. |
| Preflight / reconciliation | Read-only checks against Kraken: can a stake enter and exit, and does the trade database match the exchange? |
