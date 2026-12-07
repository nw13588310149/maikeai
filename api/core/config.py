"""运行配置，全部来自环境变量（或 marketing/.env）。"""
from __future__ import annotations
import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
MARKETING_DIR = Path(__file__).resolve().parents[2]

def _load(path):
    if path.exists():
        for line in path.read_text(encoding='utf-8').splitlines():
            line = line.strip()
            if line and (not line.startswith('#')) and ('=' in line):
                k, v = line.split('=', 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))

def _bool(name, default):
    return os.environ.get(name, str(int(default))).lower() in ('1', 'true', 'yes', 'on')

@dataclass(frozen=True)
class Settings:
    env: str = 'dev'
    database_url: str = ''
    master_key: str = ''
    public_base_url: str = 'http://127.0.0.1:8100'
    web_base_url: str = 'http://127.0.0.1:5273'
    artifact_dir: str = ''
    session_days: int = 30
    max_devices: int = 5
    trust_proxy: bool = False
    cors_origins: list[str] = field(default_factory=list)
    enable_mock_pay: bool = True
    app_version: str = '1.0.0'
    web_dist_dir: str = ''
    admin_dist_dir: str = ''

    @property
    def is_prod(self):
        return self.env == 'prod'

@lru_cache
def get_settings():
    _load(MARKETING_DIR / '.env')
    env = os.getenv('APP_ENV', 'dev')
    var = MARKETING_DIR / 'var'
    var.mkdir(exist_ok=True)
    db = os.getenv('DATABASE_URL') or f"sqlite:///{(var / 'app.db').as_posix()}"
    master = os.getenv('APP_MASTER_KEY', '')
    if not master:
        if env == 'prod':
            raise RuntimeError('生产环境必须设置 APP_MASTER_KEY（32 字节，base64）')
        import base64, secrets
        key = var / 'dev-master.key'
        if not key.exists():
            key.write_text(base64.b64encode(secrets.token_bytes(32)).decode(), encoding='utf-8')
        master = key.read_text(encoding='utf-8').strip()
    return Settings(
        env=env,
        database_url=db,
        master_key=master,
        public_base_url=os.getenv("PUBLIC_BASE_URL", "http://127.0.0.1:8100").rstrip("/"),
        web_base_url=os.getenv("WEB_BASE_URL", "http://127.0.0.1:5273").rstrip("/"),
        artifact_dir=os.getenv("ARTIFACT_DIR", str(var / "artifacts")),
        session_days=int(os.getenv("SESSION_DAYS", "30")),
        max_devices=int(os.getenv("MAX_DEVICES", "5")),
        trust_proxy=_bool("TRUST_PROXY", env == "prod"),
        cors_origins=[x.strip() for x in os.getenv("CORS_ORIGINS", "").split(",") if x.strip()],
        enable_mock_pay=_bool("ENABLE_MOCK_PAY", env != "prod"),
        app_version=os.getenv("APP_VERSION", "1.0.0"),
        web_dist_dir=os.getenv("WEB_DIST_DIR", ""),
        admin_dist_dir=os.getenv("ADMIN_DIST_DIR", ""),
    )
