"""Keep the newest Codex installer and plugin list on our disk (spec 069) — runs as a K8s CronJob."""
from __future__ import annotations

import sys
from collections.abc import Callable

import httpx

from ai_api.api.install import setup_program
from ai_api.services import codex_package, codex_plugins


def main() -> int:
    program = setup_program()
    if program is None:
        print("codex_package: no helper made for this address")
        return 0
    failed = 0
    with httpx.Client(timeout=60, headers={"User-Agent": "codex-helper"}) as client:
        jobs: dict[str, Callable[[], str]] = {
            "codex_plugins": lambda: codex_plugins.renew(client),
            "neon_plugin": lambda: codex_plugins.renew_neon(client),
            "codex_package": lambda: codex_package.renew(program, client),
        }
        for name, renew in jobs.items():
            try:
                print(f"{name}: {renew()}")
            except Exception as exc:  # one must not hold up the other
                print(f"{name} failed: {exc}", file=sys.stderr)
                failed = 1
    return failed


if __name__ == "__main__":
    sys.exit(main())
