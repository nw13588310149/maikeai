"""建库：跑 Alembic 迁移到最新，然后写入初始数据。

  cd marketing && python -m api.db_init
"""
from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config

from .core.db import get_engine, new_session
from .seed import seed

INI = Path(__file__).with_name("alembic.ini")


def upgrade(engine=None) -> None:
    engine = engine or get_engine()
    cfg = Config(str(INI))
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "head")


def main() -> None:
    upgrade()
    db = new_session()
    try:
        seed(db)
    finally:
        db.close()
    print("数据库已就绪")


if __name__ == "__main__":
    main()
