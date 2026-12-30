"""Keep the newest Codex installer and plugin list on our disk (spec 069) — runs as a K8s CronJob."""
from __future__ import annotations

import sys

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
        for name in ("codex_plugins", "codex_package"):
            try:
                done = codex_plugins.renew(client) if name == "codex_plugins" else codex_package.renew(program, client)
                print(f"{name}: {done}")
            except Exception as exc:  # one must not hold up the other
                print(f"{name} failed: {exc}", file=sys.stderr)
                failed = 1
    return failed


if __name__ == "__main__":
    sys.exit(main())
