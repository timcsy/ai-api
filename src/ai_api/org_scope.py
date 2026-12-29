"""Keeps an organisation admin's request inside one organisation (spec 064 R1).

While `only_org(x)` is in force, every ORM query of every session is limited to
rows of that organisation, wherever the table appears in the statement. A query
that forgets to filter therefore shows too little, never too much. Tables that
belong to nobody in particular cannot be read at all, nor can raw SQL.

Whose a table is follows from its columns, so a new table needs no code here.
"""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

from sqlalchemy import Column, ColumnElement, Subquery, Table, event, inspect, select
from sqlalchemy.orm import Mapper, ORMExecuteState, Session, with_loader_criteria
from sqlalchemy.sql import visitors
from starlette.types import ASGIApp, Receive, Scope, Send

from ai_api.db import Base

_org: ContextVar[str | None] = ContextVar("org_scope", default=None)

# Same for everybody: which models exist and what they cost.
SHARED = frozenset({"model_catalog", "price_list"})


class OrgScopeError(RuntimeError):
    """A bug, not a user's mistake: code open to organisation admins reached outside."""


def current_org() -> str | None:
    """The organisation this request is limited to; None → the whole platform."""
    return _org.get()


def limit_to(org_id: str | None) -> None:
    """For the rest of this request."""
    _org.set(org_id)


@contextmanager
def only_org(org_id: str | None) -> Iterator[None]:
    token = _org.set(org_id)
    try:
        yield
    finally:
        _org.reset(token)


def whole_platform() -> Any:
    """For the few steps that need platform tables and show nothing of them."""
    return only_org(None)


class OrgScopeMiddleware:
    """Every request starts without a limit and leaves none behind."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        with only_org(None):
            await self.app(scope, receive, send)


def how_owned(mapper: Mapper[Any]) -> str | None:
    """org | member | group | credential | shared; None → the platform's own."""
    table = mapper.local_table
    assert isinstance(table, Table)
    if table.name == "organizations" or "org_id" in table.c:
        return "org"
    if table.name in SHARED:
        return "shared"
    return next((k for k in ("member", "group", "credential") if f"{k}_id" in table.c), None)


_PARENT = {"member": "members", "group": "groups"}


def _criteria(mapper: Mapper[Any], org_id: str) -> ColumnElement[bool]:
    cls, tables = mapper.class_, Base.metadata.tables
    how = how_owned(mapper)
    if how == "org":
        column = cls.id if mapper.local_table is tables["organizations"] else cls.org_id
        return column == org_id  # type: ignore[no-any-return]
    people = select(tables["members"].c.id).where(tables["members"].c.org_id == org_id)
    if how == "credential":
        keys = tables["credentials"]
        return cls.credential_id.in_(select(keys.c.id).where(keys.c.member_id.in_(people)))  # type: ignore[no-any-return]
    assert how is not None
    parent = tables[_PARENT[how]]
    return getattr(cls, f"{how}_id").in_(select(parent.c.id).where(parent.c.org_id == org_id))  # type: ignore[no-any-return]


def _mapper_of(table: Table) -> Mapper[Any]:
    for mapper in Base.registry.mappers:
        if mapper.local_table is table:
            return mapper
    raise OrgScopeError(f"{table.name} has no model class")


def _tables_in(statement: Any, *, from_relationship: bool) -> set[Table]:
    """Every table a statement touches. Refuses what `with_loader_criteria` cannot
    limit: raw SQL, and tables used without their model class. Relationship loads
    join through such tables, but start from rows that were already limited."""
    found: set[Table] = set()
    mapped: set[str] = set()
    bare: set[str] = set()
    for el in visitors.iterate(statement):
        if el.__visit_name__ in ("textclause", "text_select"):
            raise OrgScopeError("raw SQL cannot be limited to an organisation")
        if isinstance(el, Table):
            found.add(Base.metadata.tables[el.name])
        bare |= {x.name for x in getattr(el, "_raw_columns", ()) if type(x) is Table}
        if isinstance(el, Table | Column):
            table = el if isinstance(el, Table) else el.table
            if isinstance(table, Subquery):  # its inside is visited on its own
                continue
            name = str(getattr(table, "name", None))
            if "parententity" in el._annotations:
                mapped.add(name)
            elif isinstance(el, Column):  # `Session.get` compares bare columns
                bare.add(name)
    if bare - mapped and not from_relationship:
        raise OrgScopeError(f"{bare - mapped}: used without a model class")
    return found


@event.listens_for(Session, "do_orm_execute")
def _limit_query(state: ORMExecuteState) -> None:
    org_id = _org.get()
    if org_id is None:
        return
    used = {_mapper_of(table) for table in _tables_in(state.statement, from_relationship=state.is_relationship_load)}
    for mapper in used:
        how = how_owned(mapper)
        if how is None:
            raise OrgScopeError(f"{mapper.local_table} belongs to the platform")
    # Classes reached through relationships are loaded by later statements, which
    # come through here again.
    state.statement = state.statement.options(
        *(
            with_loader_criteria(m.class_, _criteria(m, org_id), include_aliases=True)
            for m in used
            if how_owned(m) != "shared"
        )
    )


@event.listens_for(Session, "before_flush")
def _check_writes(session: Session, _ctx: Any, _instances: Any) -> None:
    org_id = _org.get()
    if org_id is None:
        return
    for obj in [*session.new, *session.dirty]:
        mapper = inspect(obj).mapper
        how = how_owned(mapper)
        name = mapper.local_table.name
        if how in (None, "shared") or name == "organizations":
            if obj in session.new or session.is_modified(obj):
                raise OrgScopeError(f"{name} is not an organisation's to change")
        elif how == "org":
            if name == "members" and obj.is_admin and session.is_modified(obj):
                raise OrgScopeError("platform admins are not an organisation's to change")
            if obj.org_id is None:
                obj.org_id = org_id
            elif obj.org_id != org_id:
                raise OrgScopeError(f"{name}: another organisation's row")
        elif obj in session.new:
            _check_parents(session, obj, mapper, org_id)


def _check_parents(session: Session, obj: Any, mapper: Mapper[Any], org_id: str) -> None:
    tables = Base.metadata.tables
    for key, parent in _PARENT.items():
        value = getattr(obj, f"{key}_id", None)
        if value is None:
            continue
        waiting = [
            o for o in session.new if inspect(o).mapper.local_table is tables[parent] and o.id == value
        ]
        if waiting:
            continue  # itself checked in this flush
        t = tables[parent]
        owner = session.connection().scalar(select(t.c.org_id).where(t.c.id == value))
        if owner != org_id:
            raise OrgScopeError(f"{mapper.local_table}: belongs to another organisation")
