# ruff: noqa: S608 — SQL built from constants in this file
"""Migration 0040: every model keeps its key, the budget keeps its total (spec 070 US3)."""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from alembic import command
from tests.integration.test_device_migration import _alembic_config
from tests.integration.test_unused_tables_migration import NOW, _sql

MODEL = (
    "INSERT INTO model_catalog (slug, provider, display_name, family, description, modality_input, "
    "modality_output, capabilities, context_window, cost_tier, recommended_for, tags, example_request, "
    "status, created_at, updated_at, default_access, allowed_tags, denied_tags, self_service_enabled, "
    "provider_credential_id) VALUES ('{slug}', 'azure', 'x', 'x', '', '[]', '[]', '[]', 1, 'low', '[]', "
    f"'[]', '{{{{}}}}', 'active', {NOW}, {NOW}, 'open', '[]', '[]', true, {{key}})"
)
KEY = (
    "INSERT INTO provider_credentials (id, provider, label, enc_key, fingerprint, status, created_at, created_by) "
    f"VALUES ('{{id}}', '{{kind}}', '{{label}}', 'x', 'f', 'active', {NOW}, 'x')"
)
CALL = (
    "INSERT INTO call_records (id, request_id, model, started_at, finished_at, status_code, outcome, cost_usd) "
    f"VALUES ('{{id}}', 'r', 'azure/a', {NOW}, {NOW}, 200, 'success', {{cost}})"
)


def test_everything_moves_over_unchanged(postgres_url: str) -> None:
    wipe = ("DROP SCHEMA public CASCADE", "CREATE SCHEMA public")
    cfg = _alembic_config(postgres_url)
    try:
        _sql(postgres_url, *wipe)
        command.upgrade(cfg, "0039_price_surcharge")
        _sql(
            postgres_url,
            KEY.format(id="k1", kind="azure", label="one"),
            KEY.format(id="k2", kind="azure", label="two"),
            KEY.format(id="k3", kind="openai", label="points"),
            MODEL.format(slug="azure/a", key="'k1'"),
            MODEL.format(slug="azure/b", key="'k2'"),
            MODEL.format(slug="azure/c", key="NULL"),
            CALL.format(id="c1", cost="0.5"),
            CALL.format(id="c2", cost="NULL"),
            "INSERT INTO budget_config (id, total_amount, currency, twd_per_usd, start_date, end_date, month_weights, "
            "reserve_percent, borrow_percent, member_alerts_enabled, enforce, topup_max_count, topup_pool_percent, "
            f"updated_at) VALUES (1, 1234.50, 'TWD', 32, '2027-01-01', '2027-12-31', '[1]', 0, 0, true, true, 2, 15, {NOW})",
        )
        command.upgrade(cfg, "0040_suppliers")
        assert _sql(postgres_url, "SELECT name, amount, currency, start_date, end_date, enabled FROM suppliers ORDER BY name") == [
            ("Azure", Decimal("1234.50"), "TWD", date(2027, 1, 1), date(2027, 12, 31), True),
            ("points", None, "TWD", None, None, False),
        ]
        by_key = "SELECT c.id, s.name FROM provider_credentials c JOIN suppliers s ON s.id = c.supplier_id ORDER BY c.id"
        assert _sql(postgres_url, by_key) == [("k1", "Azure"), ("k2", "Azure"), ("k3", "points")]
        assert _sql(
            postgres_url,
            "SELECT m.slug, m.provider_credential_id, x.provider_credential_id, x.upstream_model FROM model_catalog m "
            "LEFT JOIN supplier_models x ON x.id = m.supplier_model_id ORDER BY m.slug",
        ) == [("azure/a", "k1", "k1", "azure/a"), ("azure/b", "k2", "k2", "azure/b"), ("azure/c", None, None, None)]
        calls = "SELECT c.id, s.name FROM call_records c LEFT JOIN suppliers s ON s.id = c.supplier_id ORDER BY c.id"
        assert _sql(postgres_url, calls) == [("c1", "Azure"), ("c2", None)]
        command.downgrade(cfg, "0039_price_surcharge")
        command.upgrade(cfg, "0040_suppliers")
    finally:
        _sql(postgres_url, *wipe)


def test_an_empty_platform_gets_no_supplier(postgres_url: str) -> None:
    wipe = ("DROP SCHEMA public CASCADE", "CREATE SCHEMA public")
    try:
        _sql(postgres_url, *wipe)
        command.upgrade(_alembic_config(postgres_url), "0040_suppliers")
        assert _sql(postgres_url, "SELECT * FROM suppliers") == []
    finally:
        _sql(postgres_url, *wipe)
