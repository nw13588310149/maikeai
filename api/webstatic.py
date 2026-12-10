"""没有 Nginx 时（本机单机部署）由接口进程直接提供前端页面。设置 WEB_DIST_DIR 才启用；生产仍由 Nginx 提供。
ADMIN_DIST_DIR 是独立的管理后台，挂在 /admin/ 下。

构建时预渲染出来的页面（for/<行业>/index.html）、robots.txt、sitemap.xml 都是 dist 里的真实文件，这里按文件原样返回；
找不到的路径才落到 index.html，交给前端路由。Nginx 上对应的写法是 try_files $uri $uri/index.html /index.html。
"""
from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, RedirectResponse

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "SAMEORIGIN",
    "Referrer-Policy": "strict-origin-when-cross-origin",
}

# 这几个地址必须是对应的文件，不能退回成首页 HTML（爬虫会把 HTML 当成 robots 规则或站点地图来解析）
EXACT_FILES = ("robots.txt", "sitemap.xml", "manifest.webmanifest")


def _site(dist_dir: str, env: str) -> tuple[Path, Path]:
    root = Path(dist_dir).resolve()
    index = root / "index.html"
    if not index.is_file():
        raise RuntimeError(f"{env}={dist_dir} 下没有 index.html，请先构建前端")
    return root, index


def _file(root: Path, path: str) -> Path | None:
    """dist 里对应的文件：先看路径本身，再看同名目录下的 index.html（预渲染的页面）。"""
    if not path:
        return None
    for target in ((root / path).resolve(), (root / path / "index.html").resolve()):
        if target.is_file() and target.is_relative_to(root):
            return target
    return None


def _serve(root: Path, index: Path, path: str, extra: dict[str, str] | None = None):
    target = _file(root, path.rstrip("/") if path.endswith("/") else path)
    if target is not None:
        cache = "public, max-age=31536000, immutable" if path.startswith("assets/") else "no-cache"
        headers = {"Cache-Control": cache, **SECURITY_HEADERS}
        if target.name == "index.html":
            headers.update(extra or {})
        return FileResponse(target, headers=headers)
    if path in EXACT_FILES:
        return PlainTextResponse("not found", status_code=404, headers=SECURITY_HEADERS)
    return FileResponse(index, headers={"Cache-Control": "no-cache", **SECURITY_HEADERS, **(extra or {})})


def mount_web(app: FastAPI, dist_dir: str, admin_dir: str = "") -> None:
    web = _site(dist_dir, "WEB_DIST_DIR")
    admin = _site(admin_dir, "ADMIN_DIST_DIR") if admin_dir else None

    @app.get("/{path:path}", include_in_schema=False)
    def static(path: str, request: Request):
        if path.startswith("api/"):
            return JSONResponse({"error": {"code": "not_found", "message": "接口不存在"}}, status_code=404)
        if admin and path == "admin":
            return RedirectResponse("/admin/", status_code=301)
        if admin and path.startswith("admin/"):
            return _serve(*admin, path[len("admin/"):], {"X-Robots-Tag": "noindex, nofollow"})
        return _serve(*web, path)
