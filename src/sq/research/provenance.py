"""Provenance helpers shared by the research scripts: the pinned image
reference, file hashing, and the provenance blocks recorded alongside
backtest and mark-to-market summaries (not a standalone entry point)."""

import hashlib
import os
from pathlib import Path


def image_ref() -> str:
    """The pinned Freqtrade image ref this research run used.

    Read from the SQ_FREQTRADE_IMAGE environment variable, which compose.yaml
    sets (from its single `x-freqtrade-image` anchor) for every `docker
    compose run --rm research ...` invocation, so the image digest is defined
    in exactly one place. Raises rather than silently recording an empty
    string in a provenance file if the variable is unset or empty.
    """
    value = os.environ.get("SQ_FREQTRADE_IMAGE")
    if not value:
        raise RuntimeError(
            "SQ_FREQTRADE_IMAGE is unset or empty; research provenance must not record an "
            "empty image reference. Run this via `docker compose run --rm research ...` "
            "(compose.yaml's `research` service sets SQ_FREQTRADE_IMAGE from the pinned "
            "x-freqtrade-image anchor)."
        )
    return value


def sha256_file(path: Path) -> str:
    """SHA-256 hex digest of a file's bytes, streamed to bound memory use."""
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def atomic_write_text(path: Path, text: str) -> None:
    """Write `text` to `path` via a same-directory temp file and `os.replace`, so a
    crash never leaves a truncated tracked record."""
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(text)
    os.replace(tmp, path)


def _manifest_hash(manifest_path: Path | None) -> str | None:
    return sha256_file(manifest_path) if manifest_path and manifest_path.exists() else None


def _input_hashes(config: Path, base_strategy_file: Path | None) -> dict:
    """The config's hash (stake amount, protections switch, ...) and, for a
    strategy that subclasses another file, that file's hash."""
    hashes = {"config_sha256": sha256_file(config)}
    if base_strategy_file is not None:
        hashes["base_strategy_sha256"] = sha256_file(base_strategy_file)
    return hashes


def build_summary_provenance(
    strategy_stats: dict,
    *,
    period: str,
    fee: float,
    strategy_file: Path,
    manifest_path: Path | None,
    config: Path,
    base_strategy_file: Path | None = None,
) -> dict:
    """The provenance block recorded alongside a backtest's summary metrics:
    period, fee, timerange, pair, strategy identity and hash, config hash, image
    digest and data manifest hash."""
    return {
        "period": period,
        "fee": fee,
        "timerange": strategy_stats["timerange"],
        "backtest_start": strategy_stats["backtest_start"],
        "backtest_end": strategy_stats["backtest_end"],
        "pairlist": strategy_stats["pairlist"],
        "strategy_name": strategy_stats["strategy_name"],
        "strategy_file": str(strategy_file),
        "strategy_file_sha256": sha256_file(strategy_file),
        **_input_hashes(config, base_strategy_file),
        "image_digest": image_ref(),
        "data_manifest_sha256": _manifest_hash(manifest_path),
        "enable_protections": strategy_stats["enable_protections"],
        "stoploss": strategy_stats["stoploss"],
        "minimal_roi": strategy_stats["minimal_roi"],
    }


def build_mtm_provenance(
    *,
    strategy_file: Path,
    manifest_path: Path | None,
    config: Path,
    base_strategy_file: Path | None = None,
) -> dict:
    """The provenance block recorded alongside a mark-to-market summary:
    image digest, strategy file, config and data manifest hashes (no per-run
    timerange/fee; those are already in the mtm report's own fields)."""
    return {
        "image_digest": image_ref(),
        "strategy_file": str(strategy_file),
        "strategy_file_sha256": sha256_file(strategy_file),
        **_input_hashes(config, base_strategy_file),
        "data_manifest_sha256": _manifest_hash(manifest_path),
    }
