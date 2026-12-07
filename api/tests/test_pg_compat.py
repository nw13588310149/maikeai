"""PostgreSQL 兼容性：本机没有 PostgreSQL 时也能发现的问题。完整验证用 TEST_DATABASE_URL 指向真实 PostgreSQL 跑全部测试。"""
from __future__ import annotations

import io

import pytest
from alembic import command
from alembic.config import Config

from api.db_init import INI
from api.models import User


def test_migrations_render_as_postgresql_ddl():
    buf = io.StringIO()
    cfg = Config(str(INI), output_buffer=buf)
    cfg.attributes["url"] = "postgresql://offline/check"
    command.upgrade(cfg, "head", sql=True)
    ddl = buf.getvalue()
    assert "CREATE TABLE users" in ddl
    assert "BIGSERIAL" in ddl or "BIGINT" in ddl
    assert "CREATE UNIQUE INDEX uq_action_once" in ddl
    assert "WHERE origin = 'outreach'" in ddl


def test_migrations_upgrade_downgrade_on_empty_sqlite(tmp_path):
    from sqlalchemy import create_engine, inspect

    engine = create_engine(f"sqlite:///{(tmp_path / 'mig.db').as_posix()}")
    cfg = Config(str(INI))
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "head")
        command.downgrade(cfg, "0002_studio")
        command.upgrade(cfg, "head")
    tables = set(inspect(engine).get_table_names())
    assert {"chat_sessions", "chat_messages", "generations"} <= tables
    engine.dispose()


def test_strict_guard_rejects_what_postgresql_would(db):
    if db.get_bind().dialect.name != "sqlite":
        pytest.skip("PostgreSQL 自己会拦")
    u = db.get(User, 1) or User(phone="13000000000", password_hash="x", invite_code="ZZZZ2222")
    u.nickname = "长" * 61
    db.add(u)
    length_rejected = False
    with pytest.raises(AssertionError, match="超长"):
        db.flush()
        length_rejected = True
    db.rollback()
    u = User(phone="13000000001", password_hash="x", invite_code="ZZZZ3333", balance_cents="100")
    db.add(u)
    type_rejected = False
    with pytest.raises(AssertionError, match="需要 int"):
        db.flush()
        type_rejected = True
    db.rollback()
    assert not length_rejected and not type_rejected
