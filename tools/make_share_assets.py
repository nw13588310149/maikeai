"""生成网站图标和分享图，放到 web/public 下（生成好的文件随代码提交，构建时不再跑）。

用法（项目根目录）：.venv\\Scripts\\python.exe tools/make_share_assets.py

- icon-192.png、icon-512.png、icon-maskable-512.png：安卓「添加到主屏幕」、manifest 用
- apple-touch-icon.png（180）：iPhone 添加到主屏幕
- favicon.ico（16/32/48）：老浏览器和百度等爬虫会直接请求 /favicon.ico
- og.png（1200×630）：分享到微信、QQ、社交平台时的预览图

标志的画法和 web/src/components/brand/BrandMark.tsx 一致：蓝色圆角方块、白色脉搏线、暖橙色的点。
中文字体用 api/media/fonts.py 找到的那个（可以用 MEDIA_FONT 指定）。
"""
from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from api.media.fonts import find_font, load_font  # noqa: E402

OUT = ROOT / "web" / "public"
BRAND = (31, 94, 255)
INK = (11, 47, 158)
NAVY = (14, 26, 51)
NAVY2 = (74, 88, 115)
WASH = (242, 246, 255)
SUN = (255, 122, 26)
WHITE = (255, 255, 255)

# BrandMark 的脉搏线（28×28 的坐标）
PULSE = [(5.4, 15), (8.7, 15), (10.9, 9.8), (14.0, 18.4), (16.5, 12.6), (17.9, 15), (19.4, 15)]
SS = 4  # 先画大再缩小，边缘更平滑


def mark(size: int, *, pad: float = 0.0, radius: float = 8 / 28, square: bool = False) -> Image.Image:
    """画一个标志。pad 是四周留白占边长的比例（maskable 图标要留安全区）。"""
    big = size * SS
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    if square:
        d.rectangle((0, 0, big, big), fill=BRAND)
    else:
        d.rounded_rectangle((0, 0, big - 1, big - 1), radius=int(big * radius), fill=BRAND)
    inner = big * (1 - pad * 2)
    off = big * pad
    scale = inner / 28
    pts = [(off + x * scale, off + y * scale) for x, y in PULSE]
    width = max(1, int(2.2 * scale))
    d.line(pts, fill=WHITE, width=width, joint="curve")
    for x, y in (pts[0], pts[-1]):  # 圆头
        r = width / 2
        d.ellipse((x - r, y - r, x + r, y + r), fill=WHITE)
    cx, cy, r = off + 22.3 * scale, off + 15 * scale, 2.1 * scale
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=SUN)
    return img.resize((size, size), Image.LANCZOS)


def og(path: str) -> Image.Image:
    w, h = 1200, 630
    img = Image.new("RGB", (w, h), WHITE)
    d = ImageDraw.Draw(img)
    d.rectangle((0, h - 120, w, h), fill=WASH)
    img.paste(m := mark(132), (96, 96), m)
    d.text((96 + 132 + 36, 112), "脉客星球", font=load_font(path, 76), fill=NAVY)
    d.text((96, 290), "给小商家的", font=load_font(path, 64), fill=NAVY)
    d.text((96 + 64 * 5 + 8, 290), "AI 营销团队", font=load_font(path, 64), fill=BRAND)
    d.text((96, 392), "说几句你的生意：选题、做内容、发布、找客户，一支团队替你做完。", font=load_font(path, 30), fill=NAVY2)
    d.text((96, h - 84), "不用注册就能先聊 · 支持小红书和抖音", font=load_font(path, 30), fill=INK)
    d.text((w - 96 - 230, h - 84), "maikeai.cn", font=load_font(path, 34), fill=BRAND)
    return img


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    mark(192).save(OUT / "icon-192.png")
    mark(512).save(OUT / "icon-512.png")
    mark(512, pad=0.12, square=True).save(OUT / "icon-maskable-512.png")
    # iOS 自己会切圆角，这里给方的
    mark(180, square=True).convert("RGB").save(OUT / "apple-touch-icon.png")
    mark(48).save(OUT / "favicon.ico", sizes=[(16, 16), (32, 32), (48, 48)])
    og(find_font()).save(OUT / "og.png", optimize=True)
    for name in ("icon-192.png", "icon-512.png", "icon-maskable-512.png", "apple-touch-icon.png", "favicon.ico", "og.png"):
        print(name, (OUT / name).stat().st_size, "bytes")


if __name__ == "__main__":
    main()
