"""营销域的全部路由。`api/routers.py` 逐个挂载 `all_routers` 里的路由器。"""

from __future__ import annotations

from fastapi import APIRouter

from .admin_routes import router as admin_router
from .ai_admin_routes import router as ai_admin_router
from .content_routes import router as content_router
from .merchant_routes import router as merchant_router
from .media_admin_routes import router as media_admin_router
from .runner_routes import router as runner_router

all_routers: list[APIRouter] = [merchant_router, content_router, runner_router, admin_router, ai_admin_router, media_admin_router]
