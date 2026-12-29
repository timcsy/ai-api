# ruff: noqa: S608 — SQL built from constants in this file
"""063: migration 0033 turns tags into groups without changing who can use what (Postgres)."""
from __future__ import annotations

import asyncio
import importlib.util
import json
from pathlib import Path

from sqlalchemy.ext.asyncio import create_async_engine

from ai_api.config import get_settings
from tests.integration.test_device_migration import _alembic_config

NOW = "'2026-01-01'"


def _convert():
    path = Path(__file__).parents[2] / "alembic/versions/0033_groups.py"
    spec = importlib.util.spec_from_file_location("m0033", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.convert


def _model(slug: str, access: str, allowed: list[str], denied: list[str]) -> str:
    return (
        "INSERT INTO model_catalog (slug, provider, display_name, family, description, modality_input, "
        "modality_output, capabilities, context_window, cost_tier, recommended_for, tags, example_request, "
        "status, created_at, updated_at, default_access, allowed_tags, denied_tags, self_service_enabled, "
        f"is_install_default) VALUES ('{slug}', 'azure', 'x', 'x', '', '[]', '[]', '[]', 1, 'low', '[]', "
        f"'[]', '{{}}', 'active', {NOW}, {NOW}, '{access}', '{json.dumps(allowed)}', "
        f"'{json.dumps(denied)}', true, false)"
    )


def _rule(i: int, matcher: str, pattern: str, tag: str) -> str:
    return (
        "INSERT INTO tag_rules (id, order_index, matcher_type, pattern, tag, enabled, created_at, created_by) "
        f"VALUES ('r{i}', {i}, '{matcher}', '{pattern}', '{tag}', true, {NOW}, 'x')"
    )


def _allows(m: dict, mine: set[str], kind: str) -> bool:
    if set(m[f"denied_{kind}"]) & mine:
        return False
    return m["default_access"] == "open" or bool(set(m[f"allowed_{kind}"]) & mine)


def test_migration_0033(postgres_url: str) -> None:
    from alembic import command

    async def run(*steps) -> list[dict]:
        engine = create_async_engine(postgres_url)
        out: list[dict] = []
        async with engine.begin() as conn:
            for q in steps:
                if callable(q):
                    await conn.run_sync(q)
                    continue
                r = await conn.exec_driver_sql(q)
                if r.returns_rows:
                    out = [dict(x) for x in r.mappings()]
        await engine.dispose()
        return out

    def sql(*steps) -> list[dict]:
        return asyncio.run(run(*steps))

    wipe = ("DROP SCHEMA public CASCADE", "CREATE SCHEMA public")
    cfg = _alembic_config(postgres_url)
    try:
        sql(*wipe)
        command.upgrade(cfg, "0032_monthly_quota")
        tags = {"m1": ["s", "vip"], "m2": ["s"], "m3": []}
        sql(
            *(
                "INSERT INTO members (id, email, display_name, provider, status, created_at, created_by, is_admin) "
                f"VALUES ('{m}', '{m}@x', '{m}', 'google_oidc', 'active', {NOW}, 'x', false)"
                for m in tags
            ),
            *(
                "INSERT INTO member_tags (member_id, tag, added_by, added_at, source, rule_id) "
                f"VALUES ('{m}', '{t}', 'x', {NOW}, 'auto', {repr('r0') if t == 's' else 'NULL'})"
                for m, ts in tags.items()
                for t in ts
            ),
            _model("open", "open", [], []),
            _model("vip", "restricted", ["vip"], []),
            _model("not-s", "open", [], ["s", "never-used"]),
            _rule(0, "email_localpart_regex", "^(?:s.*)$", "s"),
        )
        command.upgrade(cfg, "0033_groups")

        def compare() -> None:
            names = {r["id"]: r["name"] for r in sql("SELECT id, name FROM groups")}
            assert sorted(names.values()) == ["never-used", "s", "vip"]
            inside: dict[str, set[str]] = {m: set() for m in tags}
            for r in sql("SELECT group_id, member_id FROM group_members"):
                inside[r["member_id"]].add(r["group_id"])
            assert {m: sorted(names[g] for g in gs) for m, gs in inside.items()} == tags
            for model in sql("SELECT * FROM model_catalog"):
                for m in tags:
                    assert _allows(model, inside[m], "groups") == _allows(model, set(tags[m]), "tags")

        compare()
        rule = sql("SELECT * FROM join_rules")[0]
        assert (rule["conditions"], rule["enabled"]) == ({"name_pattern": "^(?:s.*)$"}, True)
        sources = sql("SELECT DISTINCT source, source_id FROM group_members ORDER BY 1")
        assert [tuple(r.values()) for r in sources] == [("rule", "r0"), ("tag", None)]

        sql(_convert(), _convert())  # repeating changes nothing
        compare()
        assert sql("SELECT count(*) AS n FROM join_rules") == [{"n": 1}]

        # The previous version knows nothing of groups and must still be able to add a model.
        sql(_model("later", "open", [], []))
        assert sql("SELECT allowed_groups FROM model_catalog WHERE slug = 'later'") == [{"allowed_groups": []}]

        # Several live rules used to mean "the first that matches": switched off for review.
        command.downgrade(cfg, "0032_monthly_quota")
        assert len(sql("SELECT * FROM member_tags")) == 3
        sql(_rule(1, "always", "", "vip"), _rule(2, "identifier_regex", "^x$", "s"))
        command.upgrade(cfg, "0033_groups")
        rules = sql("SELECT id, conditions, enabled FROM join_rules ORDER BY id")
        assert [r["enabled"] for r in rules] == [False] * 3
        assert [r["conditions"] for r in rules][1:] == [{"everyone": True}, {"login_pattern": "^x$"}]
    finally:
        sql(*wipe)
        get_settings.cache_clear()
