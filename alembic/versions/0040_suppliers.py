"""Suppliers with their own models; the catalogue points at them (additions only).

What exists moves over unchanged: the kind of provider most models use becomes one
supplier with the annual total and its dates; any other key becomes a supplier that is
switched off until an admin says otherwise.
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa
from ulid import ULID

from alembic import op

revision: str = "0040_suppliers"
down_revision: str | Sequence[str] | None = "0039_price_surcharge"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NAMES = {"azure": "Azure", "openai": "OpenAI", "anthropic": "Anthropic", "gemini": "Gemini"}


def upgrade() -> None:
    when = sa.DateTime(timezone=True)
    suppliers = op.create_table(
        "suppliers",
        sa.Column("id", sa.String(26), primary_key=True),
        sa.Column("name", sa.String(64), nullable=False, unique=True),
        sa.Column("amount", sa.Numeric(14, 2), nullable=True),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=True),
        sa.Column("end_date", sa.Date(), nullable=True),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("points_per_usd", sa.Numeric(12, 4), nullable=True),
        sa.Column("twd_per_point", sa.Numeric(12, 6), nullable=True),
        sa.Column("created_at", when, nullable=False),
        sa.Column("updated_at", when, nullable=False),
    )
    models = op.create_table(
        "supplier_models",
        sa.Column("id", sa.String(26), primary_key=True),
        sa.Column("provider_credential_id", sa.String(32), nullable=False),
        sa.Column("upstream_model", sa.String(160), nullable=False),
        sa.Column("created_at", when, nullable=False),
        sa.UniqueConstraint(
            "provider_credential_id", "upstream_model", name="uq_supplier_models_key_model"
        ),
    )
    op.add_column("provider_credentials", sa.Column("supplier_id", sa.String(26), nullable=True))
    op.add_column("model_catalog", sa.Column("supplier_model_id", sa.String(26), nullable=True))
    op.add_column("model_catalog", sa.Column("price_changed_at", when, nullable=True))
    op.add_column("call_records", sa.Column("supplier_id", sa.String(26), nullable=True))

    db, now = op.get_bind(), datetime.now(UTC)
    keys = db.execute(
        sa.text("SELECT id, provider, label FROM provider_credentials ORDER BY created_at")
    ).all()
    catalog = db.execute(
        sa.text("SELECT slug, provider, provider_credential_id FROM model_catalog")
    ).all()
    kinds = Counter(m.provider for m in catalog)
    main = max({k.provider for k in keys}, key=lambda p: kinds[p], default=None)
    # Typed, so that both databases give the dates and amounts back as such.
    config = sa.table(
        "budget_config", sa.column("total_amount", sa.Numeric(14, 2)), sa.column("currency", sa.String),
        sa.column("start_date", sa.Date), sa.column("end_date", sa.Date),
    )
    budget = db.execute(sa.select(config)).first()

    made: dict[str, str] = {}  # name → id
    for k in keys:
        name = NAMES.get(main, main) if k.provider == main else k.label
        if name in made and k.provider != main:
            name = f"{name[:30]} ({k.id[-6:]})"
        if name not in made:
            made[name] = str(ULID())
            money = budget if k.provider == main else None
            db.execute(suppliers.insert().values(
                id=made[name], name=name, enabled=kinds[k.provider] > 0,
                amount=money.total_amount if money else None,
                currency=money.currency if money else "TWD",
                start_date=money.start_date if money else None,
                end_date=money.end_date if money else None,
                created_at=now, updated_at=now,
            ))
        db.execute(
            sa.text("UPDATE provider_credentials SET supplier_id = :s WHERE id = :k"),
            {"s": made[name], "k": k.id},
        )
    for m in catalog:
        if m.provider_credential_id not in {k.id for k in keys}:
            continue
        source = str(ULID())
        db.execute(models.insert().values(
            id=source, provider_credential_id=m.provider_credential_id, created_at=now,
            upstream_model=m.slug if "/" in m.slug else f"{m.provider}/{m.slug}",
        ))
        db.execute(
            sa.text("UPDATE model_catalog SET supplier_model_id = :s WHERE slug = :m"),
            {"s": source, "m": m.slug},
        )
    if main is not None:
        db.execute(
            sa.text("UPDATE call_records SET supplier_id = :s WHERE cost_usd IS NOT NULL"),
            {"s": made[NAMES.get(main, main)]},
        )
    op.create_index("idx_callrecord_supplier_time", "call_records", ["supplier_id", "started_at"])


def downgrade() -> None:
    op.drop_index("idx_callrecord_supplier_time", table_name="call_records")
    op.drop_column("call_records", "supplier_id")
    op.drop_column("model_catalog", "price_changed_at")
    op.drop_column("model_catalog", "supplier_model_id")
    op.drop_column("provider_credentials", "supplier_id")
    op.drop_table("supplier_models")
    op.drop_table("suppliers")
