from fastapi import FastAPI


def include_all(app: FastAPI):
    from .admin.router import router as admin
    from .admin.common import router as admin_common
    from .agent.router import router as agent
    from .auth.router import me_router, router as auth
    from .billing.router import router as billing
    from .notify_router import router as messages
    from .payments.router import router as pay
    from .workspaces.router import router as workspace
    from .mk.routers import all_routers
    from .content.routers import all_routers as content_routers
    from .flow.routers import all_routers as flow_routers
    from .growth.router import admin_router as growth_admin, router as growth
    # 发布结果、领取、租约过期、取消的处理器在这个模块导入时注册。执行端上报走的是 API 进程，
    # 所以这里显式导入一次，不靠别的模块顺带把它带进来（worker 那边也有同样的一行）
    from .content import publishing as _publishing  # noqa: F401

    base = (auth, me_router, billing, pay, workspace, agent, messages, admin, admin_common, growth, growth_admin)
    for r in (*base, *all_routers, *content_routers, *flow_routers):
        app.include_router(r)
