from __future__ import annotations

import base64
import os
import secrets
import tempfile
from pathlib import Path

import pytest

_tmp = Path(tempfile.mkdtemp(prefix="wsj-test-"))
os.environ.setdefault("APP_ENV", "test")
os.environ["APP_MASTER_KEY"] = base64.b64encode(secrets.token_bytes(32)).decode()
os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL") or f"sqlite:///{(_tmp / 'test.db').as_posix()}"
os.environ["ENABLE_MOCK_PAY"] = "1"

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import BigInteger, Boolean, Integer, SmallInteger, String, event, inspect, text  # noqa: E402
from sqlalchemy.orm import Session as OrmSession  # noqa: E402

from api.core.db import Base, get_engine, new_session  # noqa: E402
from api.core.ratelimit import limiter  # noqa: E402
from api.db_init import upgrade  # noqa: E402
from api.seed import seed  # noqa: E402

_engine = get_engine()
if _engine.url.get_backend_name() == "postgresql":
    with _engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public"))
upgrade(_engine)

_INT_RANGE = {SmallInteger: 2 ** 15, BigInteger: 2 ** 63, Integer: 2 ** 31}


def _pg_strict(session, _ctx, _instances):
    """SQLite 不校验长度和类型，PostgreSQL 会直接报错；在 SQLite 上跑测试时按 PostgreSQL 的规则提前拦下。"""
    for obj in list(session.new) + list(session.dirty):
        mapper = inspect(obj).mapper
        for attr in mapper.column_attrs:
            col = attr.columns[0]
            v = getattr(obj, attr.key, None)
            if v is None or hasattr(v, "__clause_element__"):
                continue
            t, where = col.type, f"{mapper.class_.__name__}.{attr.key}"
            if isinstance(t, String) and t.length and isinstance(v, str) and len(v) > t.length:
                raise AssertionError(f"{where} 超长：{len(v)} > {t.length}")
            if isinstance(t, Boolean) and not isinstance(v, bool):
                raise AssertionError(f"{where} 需要 bool，实际 {type(v).__name__}")
            if isinstance(t, Integer) and not isinstance(t, Boolean):
                if isinstance(v, bool) or not isinstance(v, int):
                    raise AssertionError(f"{where} 需要 int，实际 {type(v).__name__}")
                limit = next(n for k, n in _INT_RANGE.items() if isinstance(t, k))
                if not -limit <= v < limit:
                    raise AssertionError(f"{where} 超出范围：{v}")


if _engine.url.get_backend_name() == "sqlite":
    event.listen(OrmSession, "before_flush", _pg_strict)


def _truncate() -> None:
    with _engine.begin() as conn:
        names = [t.name for t in reversed(Base.metadata.sorted_tables)]
        if _engine.url.get_backend_name() == "postgresql":
            conn.execute(text("TRUNCATE " + ", ".join(names) + " RESTART IDENTITY CASCADE"))
        else:
            conn.execute(text("PRAGMA foreign_keys=OFF"))
            for n in names:
                conn.execute(text(f"DELETE FROM {n}"))
            conn.execute(text("PRAGMA foreign_keys=ON"))


@pytest.fixture(autouse=True)
def clean_db():
    _truncate()
    limiter.clear()
    from api.auth import router as auth_router
    auth_router._failures.clear()
    db = new_session()
    seed(db)
    # 站点默认收银台只用支付宝；原有用例要测微信、转账、余额，这里先放开，只用支付宝的情况单独测
    from api.core import site
    site.put(db, "billing", {**site.get(db, "billing"), "alipay_only": False})
    db.commit()
    db.close()
    yield


@pytest.fixture
def db():
    s = new_session()
    yield s
    s.close()


@pytest.fixture
def studio(monkeypatch, tmp_path):
    """运营工作台的用例：模型和媒体全走假实现，素材写进这条用例自己的临时目录。"""
    monkeypatch.setenv("LLM_FAKE", "1")
    monkeypatch.setenv("MEDIA_DIR", str(tmp_path / "media"))
    return tmp_path


@pytest.fixture
def client():
    from api.main import create_app
    with TestClient(create_app()) as c:
        yield c

