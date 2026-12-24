# Operations

This page is the command reference for running the project on a development
machine. For a server, use the runbooks:
[Debian 13 VPS](../ops/README.md) (host setup, systemd, control),
[soak checklist](../ops/soak-checklist.md), [live pilot](live-pilot.md) and
[Jev](jev.md).

## In short

- `make` provides the command entry points. Config and integration checks use
  the pinned Freqtrade image; unit tests, statistics and the analysis desk run
  locally through uv. Host operations run as shell or Python scripts.
- `make up` starts the bot in dry-run, and it stays `stopped` until you send
  `/start`.
- Secrets live only in ignored files under `config/local/` and in an ignored
  `compose.override.yaml`.
- Passing checks show the code and configuration behave as tested. They say
  nothing about the exchange, real orders, a VPS or profit
  ([What checks do not show](#what-checks-do-not-show)).

## Local commands

| Command | Effect |
| --- | --- |
| `make test` | The unit tests (`uv run --locked pytest`); needs only uv, no Docker |
| `make check` | `make test`, then Ruff lint and format check, shellcheck, Compose syntax with both overlay examples |
| `make stats` | Rebuilds `research/experiments/H1/statistics.json` from the recorded equity curves (fixed seed); needs only uv, no Docker. A test fails if the tracked file drifts from a fresh build |
| `make physics` | Rebuilds `research/experiments/H1/physics.json` in place (about eight minutes); needs only uv, no Docker; pass `ARGS="--candles <candles.csv.gz> --ledger <ledger.json>"`. Last digits can differ on another platform; add `--out build/physics.json` to write elsewhere ([physics](physics.md#rebuilding-physicsjson)) |
| `make desk` | Offline trader report in `build/desk/` from the recorded curves, statistics and physics; needs only uv ([trader workflow](trader-workflow.md)) |
| `make validate` | Tracked `config/base.json` alone: invariants and strategy load |
| `make validate-local` | Also base + `config/local/vps.json` + `config/local/secrets.json`, each if present |
| `make validate-live` / `make validate-vps` | Base + tracked live or VPS overlay |
| `make validate-report` | Checks the forward CLI, ORM schema and H2 callback against the pinned Freqtrade image (`tests/check_freqtrade_contract.py`); needs Docker |
| `make validate-stack` | Checks the bot service that Compose would run (no `FREQTRADE__` variables, ports on 127.0.0.1 only, the pinned image, config and strategies from the repository) and validates exactly its config files; needs Docker |
| `make ci` | `make check` (so the unit tests too) plus the base, live, VPS, report and stack validations above |
| `make research ARGS="…"` | `python -m sq.research` subcommands in the `research` service; with no argument it lists them |
| `make preflight ARGS="--pair BTC/EUR --stake 8"` | Read-only Kraken feasibility check; the stoploss defaults to the strategy's |
| `make preflight-live ARGS="--pair BTC/EUR --stake 8"` | Same check with live layers; requires authenticated fee and balance reads |
| `make reconcile` | Read-only comparison of the trade database with Kraken; needs secrets |
| `make forward-report ARGS="…"` | Read-only forward paper-trading report from the trade database and public Kraken candles; exit 0 CONTINUE, 4 STOP, 1 error. No credentials with the default config |
| `make backup` | `ops/backup.sh`: every `user_data/runtime/*.sqlite`, the Jev records, the tracked config and the forward reports |
| `make retention` | `ops/retention.sh`: removes superseded Freqtrade images other than the pinned digest (dry-run unless `ARGS=--apply`) |
| `make pull` | Pulls the Compose images for the `tools` and `jev` profiles (`--ignore-buildable`); needs Docker |
| `make format` | Formats the code in place (`ruff format .`); `make check` only verifies it |
| `make up`, `make down`, `make logs`, `make status` | Local container lifecycle |
| `sh pages/build.sh` | Assembles the demo from the tracked records in `build/pages/` (published only by manually running `.github/workflows/pages.yml` on `main`). `equity-curves.json` itself cannot be rebuilt: the raw backtest exports of the recorded runs are not in the repository |

`make up` starts only the bot, whose state is `stopped` until `/start`. Every
other in-image command runs as `docker compose run --rm <tools|research> …`
(Compose profile `tools`). The Jev worker starts only with
`docker compose --profile jev up -d jev-worker`.

## Forward test

While the bot runs in dry-run (and later in the live pilot), `make
forward-report` judges it against the criteria F1 to F4 fixed in advance in
[forward test](forward-test.md). On the VPS, `sq-forward-report.timer` runs it
daily through `ops/forward_report.sh`; a STOP fails the unit and reaches the
dead-man's switch ([runbook](../ops/README.md)). Like the other in-image
commands, it has not yet been run against a real database.

## Secrets and local overlays

1. Copy `config/examples/secrets.example.json` to `config/local/secrets.json`.
2. Copy `compose.override.example.yaml` to `compose.override.yaml`.

Both copies are ignored by git. Compose replaces the whole `command` list, so
the override restates it with the extra `--config`. Replace every placeholder,
including the API `jwt_secret_key`. Never commit credentials, databases,
account exports or market data, and never paste secrets into terminals,
tickets or chat.

## What checks do not show

Static and configuration validation do not show exchange connectivity, order
acceptance, partial-fill handling, exchange-side stops, restart reconciliation
with real orders, VPS behavior or profitability. Those need the soak and the
live pilot.

## Glossary

| Term | Meaning here |
| --- | --- |
| Pinned image | The Freqtrade Docker image fixed by its digest in `compose.yaml`, so every run uses identical software. |
| Overlay | A config file layered on top of `config/base.json`; later layers override earlier ones. |
| Dry-run | Freqtrade's simulation mode: no orders are sent. |
| `stopped` state | The bot runs but opens no trades until `/start`. |
| Preflight | A read-only check that a stake can enter and still exit at the stop after fees, minimums and precision. |
| Reconciliation | A read-only comparison of the bot's trade database with the exchange. |
| Compose profile | A named group of Compose services that only start when that profile is requested. |
| Soak | A 14-day unattended dry-run on the VPS, with drills. |
