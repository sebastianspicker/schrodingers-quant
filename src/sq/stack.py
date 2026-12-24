"""Check the composed stack that `docker compose up` would run.

Reads `docker compose config --format json` on stdin and prints the freqtrade
service's `--config` list for `sq.config`. Standard library only, so it runs on
the host. Environment values are never printed.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parents[2]
COMPOSE_FILE = PROJECT_DIR / "compose.yaml"
# The files the bot reads must be the validated ones: container path -> repository folder.
READ_ONLY_MOUNTS = {
    "/freqtrade/config": "config",
    "/freqtrade/strategies": "user_data/strategies",
}
# Also keeps the printed list safe to expand unquoted in the shell.
CONFIG_PATH = re.compile(r"/[A-Za-z0-9_./-]+")


def pinned_image(compose_text: str) -> str:
    """The digest-pinned image behind compose.yaml's `freqtrade-image` anchor."""
    match = re.search(r"&freqtrade-image\s+(\S+@sha256:[0-9a-f]+)\s*$", compose_text, re.M)
    if not match:
        raise ValueError("compose.yaml has no digest-pinned freqtrade-image anchor.")
    return match.group(1)


def check_mounts(volumes: object, project_dir: Path | str) -> None:
    """Raise ValueError unless config and strategies come read-only from the repository."""
    mounts = [item for item in volumes if isinstance(item, dict)] if volumes else []
    for target, folder in READ_ONLY_MOUNTS.items():
        own = [item for item in mounts if item.get("target") == target]
        if (
            len(own) != 1
            or Path(str(own[0].get("source"))).resolve() != (Path(project_dir) / folder).resolve()
            or own[0].get("read_only") is not True
        ):
            raise ValueError(
                f"services.freqtrade.volumes must mount ./{folder} read-only at {target}."
            )
        for item in mounts:
            other = str(item.get("target", "")).rstrip("/")
            if other != target and (
                f"{other}/".startswith(f"{target}/") or f"{target}/".startswith(f"{other}/")
            ):
                raise ValueError(f"services.freqtrade.volumes: {other} overlaps {target}.")


def config_paths(
    composed: object, image: str, *, project_dir: Path | str = PROJECT_DIR
) -> list[str]:
    """Return the freqtrade service's config files, raising ValueError on a violation."""
    services = composed.get("services") if isinstance(composed, dict) else None
    service = services.get("freqtrade") if isinstance(services, dict) else None
    if not isinstance(service, dict):
        raise ValueError("services.freqtrade is missing.")
    environment = service.get("environment") or {}
    if not isinstance(environment, dict):
        raise ValueError("services.freqtrade.environment must be a mapping.")
    overrides = sorted(name for name in environment if name.startswith(("FREQTRADE__", "PYTHON")))
    if overrides:
        raise ValueError(
            f"services.freqtrade.environment must not set {', '.join(overrides)}: "
            "it overrides the validated config files or code."
        )
    for key in ("configs", "secrets", "tmpfs", "volumes_from"):
        if service.get(key):
            raise ValueError(f"services.freqtrade.{key} must not be set: it can replace files.")
    if service.get("entrypoint"):
        raise ValueError("services.freqtrade.entrypoint must stay the image's own.")
    if service.get("network_mode") not in (None, "bridge"):
        # Host networking would expose the API without a published port.
        raise ValueError("services.freqtrade.network_mode must not be set.")
    check_mounts(service.get("volumes"), project_dir)
    for index, port in enumerate(service.get("ports") or []):
        if not isinstance(port, dict) or port.get("host_ip") != "127.0.0.1":
            raise ValueError(f"services.freqtrade.ports[{index}].host_ip must be 127.0.0.1.")
    if service.get("image") != image:
        raise ValueError("services.freqtrade.image must be the digest pinned in compose.yaml.")
    # Any other argument (--strategy, --db-url, ...) would override the files.
    command = service.get("command")
    if not isinstance(command, list) or command[:1] != ["trade"]:
        raise ValueError("services.freqtrade.command must start with trade.")
    flags, paths = command[1::2], command[2::2]
    if (
        not paths
        or len(flags) != len(paths)
        or any(flag != "--config" for flag in flags)
        or not all(isinstance(path, str) and CONFIG_PATH.fullmatch(path) for path in paths)
    ):
        raise ValueError(
            "services.freqtrade.command may only pass --config with plain absolute paths."
        )
    return paths


def main() -> int:
    try:
        try:
            composed = json.load(sys.stdin)
        except ValueError:
            # The input holds the environment, so none of the parser's message is shown.
            raise ValueError("stdin is not the JSON of docker compose config.") from None
        paths = config_paths(composed, pinned_image(COMPOSE_FILE.read_text(encoding="utf-8")))
    except (ValueError, OSError) as exc:
        print(f"sq.stack: {exc}", file=sys.stderr)
        return 1
    print(" ".join(f"--config {path}" for path in paths))
    return 0


if __name__ == "__main__":
    sys.exit(main())
