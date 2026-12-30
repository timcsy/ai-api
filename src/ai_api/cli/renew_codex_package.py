"""Keep the newest Codex installer on our disk (spec 069) — runs as a K8s CronJob."""
from __future__ import annotations

import sys

import httpx

from ai_api.api.install import setup_program
from ai_api.services import codex_package


def main() -> int:
    program = setup_program()
    if program is None:
        print("codex_package: no helper made for this address")
        return 0
    try:
        with httpx.Client(timeout=60, headers={"User-Agent": "codex-helper"}) as client:
            print(f"codex_package: {codex_package.renew(program, client)}")
        return 0
    except Exception as exc:
        print(f"codex_package failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
