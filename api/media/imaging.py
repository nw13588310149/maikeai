"""Pillow 的几个公共小函数：打开图片、摆正方向、去掉透明通道、存成 JPEG。"""

from __future__ import annotations

import io
import os

from PIL import Image, ImageOps

# 打开损坏或不是图片的文件时 Pillow 可能抛出的异常
IMAGE_ERRORS = (OSError, ValueError, SyntaxError, EOFError, Image.DecompressionBombError)


def open_upright(source: bytes | str | os.PathLike) -> Image.Image:
    """打开图片并完整解码，按 EXIF 方向摆正，统一成没有透明通道的 RGB。source 是字节或文件路径。

    文件损坏、不是图片时抛 IMAGE_ERRORS 里的异常，由调用方换成自己的文案。
    """
    handle = io.BytesIO(source) if isinstance(source, (bytes, bytearray)) else source
    with Image.open(handle) as opened:
        opened.load()
        upright = ImageOps.exif_transpose(opened)
        return to_rgb(upright)


def to_rgb(picture: Image.Image) -> Image.Image:
    """去掉透明通道（透明的地方铺白底），统一成 RGB。"""
    if picture.mode in ("RGBA", "LA") or (picture.mode == "P" and "transparency" in picture.info):
        rgba = picture.convert("RGBA")
        background = Image.new("RGB", rgba.size, (255, 255, 255))
        background.paste(rgba, mask=rgba.getchannel("A"))
        return background
    if picture.mode != "RGB":
        return picture.convert("RGB")
    return picture.copy()


def jpeg_bytes(picture: Image.Image, quality: int = 90, *, sharp: bool = False) -> bytes:
    """存成 JPEG 字节。sharp=True 时不做色度抽样，文字边缘更干净（封面用）。"""
    buffer = io.BytesIO()
    options: dict = {"format": "JPEG", "quality": quality, "optimize": True}
    if sharp:
        options["subsampling"] = 0
    picture.save(buffer, **options)
    return buffer.getvalue()


def parse_ratio(value: str) -> tuple[int, int] | None:
    """「9:16」拆成 (9, 16)；写法不对返回 None。"""
    left, sep, right = str(value or "").strip().partition(":")
    if not sep or not left.isdigit() or not right.isdigit() or int(left) <= 0 or int(right) <= 0:
        return None
    return int(left), int(right)


def crop_to_ratio(picture: Image.Image, ratio: str) -> Image.Image:
    """居中裁成指定的宽高比（「宽:高」）；比例写法不对或已经是这个比例时原样返回。"""
    parsed = parse_ratio(ratio)
    if parsed is None:
        return picture
    want = parsed[0] / parsed[1]
    width, height = picture.size
    if abs(width / height - want) < 0.01:
        return picture
    if width / height > want:
        new_width = max(1, round(height * want))
        left = (width - new_width) // 2
        return picture.crop((left, 0, left + new_width, height))
    new_height = max(1, round(width / want))
    top = (height - new_height) // 2
    return picture.crop((0, top, width, top + new_height))


def shrink(picture: Image.Image, max_side: int) -> Image.Image:
    """把最长边缩到 max_side 以内（不放大），保持比例。"""
    limit = max(1, int(max_side))
    if max(picture.size) <= limit:
        return picture
    ratio = limit / max(picture.size)
    size = (max(1, round(picture.width * ratio)), max(1, round(picture.height * ratio)))
    return picture.resize(size, Image.Resampling.LANCZOS)
