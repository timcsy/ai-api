"""Deployment files that no other test executes: assert the rules that broke before."""
from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
TEMPLATES = sorted((ROOT / "deploy/helm/ai-api/templates").glob("*.yaml"))


@pytest.mark.parametrize("path", TEMPLATES, ids=lambda p: p.name)
def test_chart_commands_use_python3(path: Path) -> None:
    """The distroless runtime ships `python3` only; `python` fails at container start."""
    bare = re.findall(r"""^\s*-\s+["']?python["']?\s*$|\[\s*["']?python["']?\s*[,\]]""", path.read_text(), re.M)
    assert not bare, f"{path.name}: use python3, found {bare}"


def test_images_are_pushed_only_after_the_scan() -> None:
    doc = yaml.safe_load((ROOT / ".github/workflows/image.yml").read_text())
    for name, job in doc["jobs"].items():
        steps = job["steps"]
        scans = [i for i, s in enumerate(steps) if "image-ref" in s.get("with", {}) and "exit-code" in s["with"]]
        pushes = [i for i, s in enumerate(steps) if s.get("with", {}).get("push")]
        assert scans and pushes, name
        assert max(scans) < min(pushes), f"{name}: push must come after the scan"
        for i in scans:
            assert steps[i]["with"]["exit-code"] == "1"
            assert not steps[i].get("continue-on-error")
        for i in pushes:
            # always()/failure() would run the push even though the scan failed.
            assert not re.search(r"always|failure|cancelled", str(steps[i].get("if", "")))
