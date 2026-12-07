"""脉客星球 API 入口：cd marketing && uvicorn api.main:app --port 8100"""
import logging
from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from .core import errors, site
from .core.config import get_settings
from .core.db import get_db
logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(name)s %(message)s')

def create_app():
    s = get_settings()
    app = FastAPI(
        title="脉客星球 API",
        version=s.app_version,
        docs_url=None if s.is_prod else "/api/docs",
        openapi_url=None if s.is_prod else "/api/openapi.json",
    )
    errors.install(app)
    if s.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=s.cors_origins,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    @app.get('/api/v1/health')
    def health():
        return {'ok': True, 'version': s.app_version}

    @app.get('/api/v1/health/deep')
    def deep():
        from .core.db import new_session, utcnow
        from .models import CronLog
        out = {'ok': False, 'db': False, 'worker_age_s': None}
        try:
            with new_session() as db:
                db.execute(select(1))
                out['db'] = True
                last = db.scalar(select(func.max(CronLog.created_at)))
                out['worker_age_s'] = int((utcnow() - last).total_seconds()) if last else None
        except Exception:
            logging.getLogger('health').exception('deep health check failed')
        out['ok'] = out['db'] and out['worker_age_s'] is not None and (out['worker_age_s'] < 300)
        return JSONResponse(out, status_code=200 if out['ok'] else 503)

    @app.get('/api/v1/site')
    def public_site(db: Session=Depends(get_db)):
        return {**site.public(db), 'version': s.app_version}
    from .routers import include_all
    include_all(app)
    # 执行端安装包的下载目录，要排在前端页面的兜底路由之前
    from .dist import mount_download
    mount_download(app)
    if s.web_dist_dir:
        from .webstatic import mount_web
        mount_web(app, s.web_dist_dir, s.admin_dist_dir)
    return app
app = create_app()
