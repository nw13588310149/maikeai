"""找一个能画中文的字体文件（封面和字幕都用它）。"""

from __future__ import annotations

import functools
import os

from PIL import Image, ImageDraw, ImageFont

from .types import MediaUnavailable

MSG_NO_FONT = "服务器没有安装中文字体"

# 按顺序找，粗体优先（封面大字和字幕用粗体更醒目）
CANDIDATES: tuple[str, ...] = (
    r"C:\Windows\Fonts\msyhbd.ttc",
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\simhei.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    "/System/Library/Fonts/PingFang.ttc",
)

_MAX_FACES = 16


def find_font() -> str:
    """返回中文字体文件的路径：先看环境变量 MEDIA_FONT，再按系统依次找微软雅黑、Noto Sans CJK、苹方。

    都找不到时抛 MediaUnavailable，不退回到不支持中文的默认字体（那样会画出一排方框）。结果有缓存。
    """
    return _find(os.environ.get("MEDIA_FONT", "").strip(), CANDIDATES)


@functools.lru_cache(maxsize=16)
def _find(env_font: str, candidates: tuple[str, ...]) -> str:
    paths = ([env_font] if env_font else []) + list(candidates)
    for path in paths:
        if path and os.path.isfile(path):
            return path
    raise MediaUnavailable(MSG_NO_FONT)


@functools.lru_cache(maxsize=16)
def font_face(path: str) -> tuple[int, str]:
    """字体文件里用哪一个字形（序号，字体族名）。

    Noto Sans CJK 的 .ttc 里按日、韩、简、繁排列，默认第一个是日文字形；这里优先挑族名以 SC 结尾的简体字形。
    """
    faces: list[tuple[int, str]] = []
    for index in range(_MAX_FACES):
        try:
            family = ImageFont.truetype(path, 24, index=index).getname()[0] or ""
        except (OSError, ValueError):
            break
        faces.append((index, family))
        if not path.lower().endswith((".ttc", ".otc")):
            break
    if not faces:
        raise MediaUnavailable(MSG_NO_FONT)
    for index, family in faces:
        if family.upper().endswith(" SC"):
            return index, family
    return faces[0]


_GLYPH_TEST_SIZE = 32
_GLYPH_BOX = 72
# 一个任何字体都不会收录的码位，画出来的就是「缺字」的方框，拿它和别的字比对
_MISSING_SAMPLE = "\U0010ffff"


def _glyph_bitmap(font: ImageFont.FreeTypeFont, char: str) -> bytes:
    box = Image.new("L", (_GLYPH_BOX, _GLYPH_BOX), 0)
    ImageDraw.Draw(box).text((12, 12), char, font=font, fill=255)
    return box.tobytes()


@functools.lru_cache(maxsize=8192)
def can_render(path: str, char: str) -> bool:
    """这个字体里有没有某个字（表情符号、生僻符号多半没有，画出来是方框）。"""
    if char.isspace():
        return True
    font = load_font(path, _GLYPH_TEST_SIZE)
    missing = _glyph_bitmap(font, _MISSING_SAMPLE)
    # 个别字体的缺字符号是空白，这时没法比对，一律当作有
    if not any(missing):
        return True
    return _glyph_bitmap(font, char) != missing


def printable(path: str, content: str) -> str:
    """去掉字体里没有的字符（表情符号等），免得画出一个个方框；顺手把因此多出来的连续空格压成一个。"""
    kept = "".join(char for char in str(content or "") if char == "\n" or can_render(path, char))
    lines = [" ".join(line.split()) for line in kept.replace("\r", "\n").split("\n")]
    return "\n".join(line for line in lines if line)


@functools.lru_cache(maxsize=128)
def load_font(path: str, size: int) -> ImageFont.FreeTypeFont:
    """按字号加载字体（带缓存；同一张封面会用多个字号反复试）。"""
    index, _ = font_face(path)
    try:
        return ImageFont.truetype(path, max(1, int(size)), index=index)
    except (OSError, ValueError) as exc:
        raise MediaUnavailable(MSG_NO_FONT) from exc
