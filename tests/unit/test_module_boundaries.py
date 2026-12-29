"""Spec 061 FR-014: each module owns its tables; others ask it instead of reading them.

`module_boundaries.txt` lists the crossings that already existed. It may only
shrink: a new crossing fails, and so does an entry that is no longer needed.
Regenerate after removing some: python tests/unit/test_module_boundaries.py
"""
from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).parents[2] / "src" / "ai_api"
BASELINE = Path(__file__).with_name("module_boundaries.txt")

# Model file → the module that owns its tables.
OWNER = {
    "identity": "member credential session invitation password_attempt oidc_state oauth_authorization "
    "oauth_config device_authorization",
    "organization": "organization group access_control",
    "allowance": "budget pool_config rebalance_log",
    "catalog": "model_catalog price_list provider_credential",
    "access": "allocation credential_allocation self_service_lock",
    "ledger": "call_record stored_response anomaly_config",
    "notify": "notification",
    "audit": "auth_audit",
}
# Service file → its module. Files not listed (api, proxy, cli, …) own no tables.
SERVICE = {
    "identity": "members people credentials device_flow oauth crypto",
    "organization": "organizations org_rules groups join_codes join_rules rule_writer access_control",
    "allowance": "org_budget budget budget_gate budget_math group_allowance quota quota_pool",
    "catalog": "model_catalog model_access model_kind model_roles pricing provider_credentials "
    "litellm_registry responses_support model_test catalog_estimates",
    "access": "access allocations self_service",
    "ledger": "records usage spending habits stored_responses anomaly upstream_burst_detector key_upkeep",
    "notify": "notifications notifier notifier_email notifier_hook spending_alerts",
}


def _tables() -> dict[str, str]:
    """ORM class → owning module."""
    module_of = {f: m for m, files in OWNER.items() for f in files.split()}
    out = {}
    for path in (ROOT / "models").glob("*.py"):
        if path.stem == "__init__":
            continue
        assert path.stem in module_of, f"models/{path.name}: say which module owns it"
        for node in ast.parse(path.read_text()).body:
            if isinstance(node, ast.ClassDef) and any(
                isinstance(b, ast.Name) and b.id == "Base" for b in node.bases
            ):
                out[node.name] = module_of[path.stem]
    return out


def crossings() -> set[str]:
    tables = _tables()
    service_of = {f: m for m, files in SERVICE.items() for f in files.split()}
    found = set()
    for path in ROOT.rglob("*.py"):
        rel = path.relative_to(ROOT)
        if rel.parts[0] == "models":
            continue
        mine = service_of.get(path.stem) if rel.parts[0] == "services" else None
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("ai_api.models"):
                for alias in node.names:
                    owner = tables.get(alias.name)
                    if owner not in (None, "audit", mine):
                        found.add(f"{rel} {alias.name}")
    return found


def test_no_new_crossings() -> None:
    known = set(BASELINE.read_text().split("\n")) - {""}
    now = crossings()
    assert not now - known, "ask the owning module's service instead of reading its table"
    assert not known - now, "no longer needed: remove from module_boundaries.txt"


if __name__ == "__main__":
    BASELINE.write_text("\n".join(sorted(crossings())) + "\n")
