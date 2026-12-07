"""没有 Nginx 时（本机单机部署）由接口进程直接提供前端页面。设置 WEB_DIST_DIR 才启用；生产仍由 Nginx 提供。
ADMIN_DIST_DIR 是独立的管理后台，挂在 /admin/ 下。"""
from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "SAMEORIGIN",
    "Referrer-Policy": "strict-origin-when-cross-origin",
}


def _site(dist_dir: str, env: str) -> tuple[Path, Path]:
    root = Path(dist_dir).resolve()
    index = root / "index.html"
    if not index.is_file():
        raise RuntimeError(f"{env}={dist_dir} 下没有 index.html，请先构建前端")
    return root, index


def _serve(root: Path, index: Path, path: str, extra: dict[str, str] | None = None) -> FileResponse:
    target = (root / path).resolve()
    if path and target.is_file() and target.is_relative_to(root):
        cache = "public, max-age=31536000, immutable" if path.startswith("assets/") else "no-cache"
        return FileResponse(target, headers={"Cache-Control": cache, **SECURITY_HEADERS})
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
