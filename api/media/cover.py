"""大字封面（Pillow 实现，输出 JPEG）。

两种版式：
- 有底图：底图居中裁成目标比例，整体压暗，文字区域再叠一层自下而上的深色渐变，白色标题放在下半部分。
- 没有底图：由 seed 从一组预设配色里选一组，纯色底加少量几何点缀（色块、细线），标题放在中部偏上。
标题按宽度自动换行，最多 3 行；放不下先缩小字号，缩到下限还放不下就截断加省略号。
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps

from . import fonts, imaging, text
from .types import MediaFailed

DEFAULT_SIZE = (1242, 1660)
MIN_SIDE = 240
MAX_SIDE = 4096
JPEG_QUALITY = 92
TITLE_MAX_LINES = 3
SUBTITLE_MAX_LINES = 2

MSG_BAD_BACKGROUND = "封面的底图打不开，换一张再试"

# 下面的比例都相对「基准边长」：取画面宽度和 0.75 倍高度里较小的一个，横图、方图上字也不会过大
MARGIN_RATIO = 0.085
TITLE_MAX_RATIO = 0.15
TITLE_MAX_RATIO_ON_PHOTO = 0.135
TITLE_MIN_RATIO = 0.066
TITLE_LINE_PITCH = 1.24
# 「只在标点后面断行」的排法，字号不低于按字断行时的这个比例才采用
PHRASE_SIZE_FLOOR = 0.75
SUBTITLE_RATIO = 0.36
SUBTITLE_MIN_RATIO = 0.034
SUBTITLE_MAX_RATIO = 0.05
SUBTITLE_LINE_PITCH = 1.45
SHRINK_STEP = 0.94
# 用这个字量出汉字在一行里实际占的上下范围
_SAMPLE_GLYPH = "国"
_OVERSAMPLE = 2
_VARIANTS = 3


@dataclass(frozen=True)
class Palette:
    background: tuple[int, int, int]
    title: tuple[int, int, int]
    accent: tuple[int, int, int]


def _hex(value: str) -> tuple[int, int, int]:
    value = value.lstrip("#")
    return int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)


# 预设配色（底色、标题色、点缀色）。都是偏纸张、偏印刷品的颜色，标题与底色的对比度不低于 4.5（测试里核对）
PALETTES: tuple[Palette, ...] = (
    Palette(_hex("#F3EEE3"), _hex("#1E2A32"), _hex("#C4553A")),  # 米白底、墨色字、赤陶点缀
    Palette(_hex("#20403A"), _hex("#F5EFE2"), _hex("#E0A93B")),  # 墨绿底、米白字、芥黄点缀
    Palette(_hex("#A63D2F"), _hex("#FFF4E6"), _hex("#F3C777")),  # 砖红底、暖白字、杏黄点缀
    Palette(_hex("#17253D"), _hex("#F2EDE4"), _hex("#EE8A5E")),  # 藏青底、米白字、珊瑚点缀
    Palette(_hex("#EFC050"), _hex("#1F1B16"), _hex("#B5371F")),  # 暖黄底、近黑字、朱红点缀
    Palette(_hex("#DCE4D4"), _hex("#1F3A2C"), _hex("#D2683F")),  # 豆绿底、深绿字、橙赭点缀
    Palette(_hex("#242424"), _hex("#F4EEE2"), _hex("#E3A62B")),  # 炭黑底、米白字、琥珀点缀
    Palette(_hex("#EED8CF"), _hex("#3B1F1A"), _hex("#B4432F")),  # 藕粉底、深棕字、砖红点缀
)

# 有底图时标题上方那条短色条的颜色
PHOTO_ACCENTS: tuple[tuple[int, int, int], ...] = (_hex("#F3C14B"), _hex("#F08A5D"), _hex("#F4EFE4"), _hex("#9AD1B9"))


@dataclass(frozen=True)
class _Block:
    """排好版的一块文字：标题各行、副标题各行，以及画的时候要用的尺寸。"""

    title_font: ImageFont.FreeTypeFont | None
    title_lines: tuple[str, ...]
    title_size: int
    title_pitch: int
    title_top: int
    title_height: int
    sub_font: ImageFont.FreeTypeFont | None
    sub_lines: tuple[str, ...]
    sub_pitch: int
    sub_top: int
    sub_height: int
    gap: int
    overflow: bool

    @property
    def height(self) -> int:
        return self.title_height + self.gap + self.sub_height


def render_cover(
    title: str,
    *,
    subtitle: str = "",
    background: bytes | None = None,
    size: tuple[int, int] = DEFAULT_SIZE,
    seed: str = "",
) -> bytes:
    """画一张大字封面，返回 JPEG 字节。

    background 是底图的字节（有就用照片版式）；seed 决定没有底图时用哪一组配色和点缀，同一个 seed 画出来的样子不变。
    服务器没有中文字体时抛 MediaUnavailable。
    """
    width, height = _canvas_size(size)
    font_path = fonts.find_font()
    heading = fonts.printable(font_path, title)
    caption = fonts.printable(font_path, subtitle)
    digest = hashlib.sha256((str(seed or "") or heading or "cover").encode("utf-8")).digest()
    if background:
        canvas = _photo_canvas(background, width, height)
        canvas = _draw_on_photo(canvas, heading, caption, font_path, PHOTO_ACCENTS[digest[1] % len(PHOTO_ACCENTS)])
    else:
        palette = PALETTES[digest[0] % len(PALETTES)]
        variant = digest[1] % _VARIANTS
        canvas = _plain_canvas(width, height, palette, variant)
        _draw_on_plain(canvas, heading, caption, font_path, palette, variant)
    return imaging.jpeg_bytes(canvas, JPEG_QUALITY, sharp=True)


def _canvas_size(size: tuple[int, int]) -> tuple[int, int]:
    try:
        width, height = int(size[0]), int(size[1])
    except (TypeError, ValueError, IndexError):
        return DEFAULT_SIZE
    return min(max(width, MIN_SIDE), MAX_SIDE), min(max(height, MIN_SIDE), MAX_SIDE)


def _base(width: int, height: int) -> float:
    return min(width, height * 0.75)


def _mix(first: tuple[int, int, int], second: tuple[int, int, int], ratio: float) -> tuple[int, int, int]:
    """两种颜色按比例调和：ratio 为 0 是 first，为 1 是 second。"""
    return tuple(round(first[index] + (second[index] - first[index]) * ratio) for index in range(3))


def _glyph_span(font: ImageFont.FreeTypeFont) -> tuple[int, int]:
    """汉字在一行里实际占的范围：（字的上沿到绘制原点的距离，字的高度）。按这个摆位置，上下留白才均匀。"""
    _, top, _, bottom = font.getbbox(_SAMPLE_GLYPH)
    return int(top), max(1, int(bottom - top))


def _layout(heading: str, caption: str, font_path: str, base: float, max_width: int, max_height: int, max_ratio: float) -> _Block:
    """给标题挑字号和断行。

    从最大字号起一直缩到「不超过 3 行、整块高度放得下」为止；缩到下限仍超行数的截断加省略号。
    标题里有标点时，再试一次「只在标点后面断行」：字号不比按字断行小太多的话用这一种，读起来不会把词拆开。
    """
    largest = round(base * max_ratio)
    smallest = max(12, round(base * TITLE_MIN_RATIO))
    block = _search(heading, caption, font_path, base, max_width, max_height, largest, smallest, False)
    if block is None:
        block = _measure(heading, caption, font_path, smallest, base, max_width, False)
    if len(block.title_lines) <= 1 or block.overflow:
        return block
    floor = max(smallest, round(block.title_size * PHRASE_SIZE_FLOOR))
    by_phrase = _search(heading, caption, font_path, base, max_width, max_height, block.title_size, floor, True)
    if by_phrase is not None and not by_phrase.overflow:
        return by_phrase
    return block


def _search(
    heading: str,
    caption: str,
    font_path: str,
    base: float,
    max_width: int,
    max_height: int,
    largest: int,
    smallest: int,
    by_phrase: bool,
) -> _Block | None:
    """从大到小试字号，返回第一个放得下的排法。按字断行时缩到下限也算数（会截断）；按标点断行时放不下返回 None。"""
    size = largest
    while True:
        block = _measure(heading, caption, font_path, size, base, max_width, by_phrase)
        if not block.overflow and block.height <= max_height:
            return block
        if size <= smallest:
            return None if by_phrase else block
        size = max(smallest, int(size * SHRINK_STEP))


def _measure(heading: str, caption: str, font_path: str, size: int, base: float, max_width: int, by_phrase: bool) -> _Block:
    title_font = None
    title_lines: list[str] = []
    title_top = 0
    title_height = 0
    title_pitch = round(size * TITLE_LINE_PITCH)
    overflow = False
    if heading:
        title_font = fonts.load_font(font_path, size)
        if by_phrase:
            title_lines = text.wrap_phrases(heading, max_width, title_font.getlength) or []
            overflow = not title_lines or len(title_lines) > TITLE_MAX_LINES
        else:
            title_lines = text.wrap(heading, max_width, title_font.getlength)
            overflow = len(title_lines) > TITLE_MAX_LINES
            if overflow:
                title_lines = text.truncate(title_lines, TITLE_MAX_LINES, max_width, title_font.getlength)
            else:
                title_lines = text.wrap_balanced(heading, max_width, title_font.getlength)
        title_top, glyph_height = _glyph_span(title_font)
        title_height = (max(len(title_lines), 1) - 1) * title_pitch + glyph_height
    sub_font = None
    sub_lines: list[str] = []
    sub_top = 0
    sub_height = 0
    sub_size = round(min(max(size * SUBTITLE_RATIO, base * SUBTITLE_MIN_RATIO), base * SUBTITLE_MAX_RATIO))
    sub_pitch = round(sub_size * SUBTITLE_LINE_PITCH)
    if caption:
        sub_font = fonts.load_font(font_path, sub_size)
        wrapped = text.wrap(caption, max_width, sub_font.getlength)
        sub_lines = text.truncate(wrapped, SUBTITLE_MAX_LINES, max_width, sub_font.getlength)
        sub_top, glyph_height = _glyph_span(sub_font)
        sub_height = (len(sub_lines) - 1) * sub_pitch + glyph_height
    gap = round(size * 0.5) if title_lines and sub_lines else 0
    return _Block(
        title_font=title_font,
        title_lines=tuple(title_lines),
        title_size=size,
        title_pitch=title_pitch,
        title_top=title_top,
        title_height=title_height,
        sub_font=sub_font,
        sub_lines=tuple(sub_lines),
        sub_pitch=sub_pitch,
        sub_top=sub_top,
        sub_height=sub_height,
        gap=gap,
        overflow=overflow,
    )


def _draw_block(
    draw: ImageDraw.ImageDraw,
    block: _Block,
    left: int,
    top: int,
    title_fill: tuple[int, ...],
    sub_fill: tuple[int, ...],
) -> None:
    """把排好的文字画上去。left、top 是整块文字左上角的位置（按字的实际上沿算）。"""
    line_top = top
    for line in block.title_lines:
        draw.text((left, line_top - block.title_top), line, font=block.title_font, fill=title_fill)
        line_top += block.title_pitch
    line_top = top + block.title_height + block.gap
    for line in block.sub_lines:
        draw.text((left, line_top - block.sub_top), line, font=block.sub_font, fill=sub_fill)
        line_top += block.sub_pitch


def _plain_canvas(width: int, height: int, palette: Palette, variant: int) -> Image.Image:
    """纯色底加几何点缀。先按两倍尺寸画再缩小，圆弧的边缘才平滑。"""
    scale = _OVERSAMPLE
    big_width, big_height = width * scale, height * scale
    canvas = Image.new("RGB", (big_width, big_height), palette.background)
    draw = ImageDraw.Draw(canvas)
    base = _base(big_width, big_height)
    margin = round(base * MARGIN_RATIO)
    # 细线用调淡了的标题色，不抢标题
    line_color = _mix(palette.title, palette.background, 0.62)
    thin = max(scale, round(base * 0.003))
    top_line = round(big_height * 0.075)
    if variant == 0:
        # 底部一条贯通的细线，右端上方压一个小方块
        line_y = round(big_height * 0.9)
        draw.rectangle([margin, line_y, big_width - margin, line_y + thin], fill=line_color)
        side = round(base * 0.045)
        lift = round(base * 0.022)
        draw.rectangle([big_width - margin - side, line_y - lift - side, big_width - margin, line_y - lift], fill=palette.accent)
    elif variant == 1:
        # 右下角一个四分之一圆，左上角一小段细线
        radius = _corner_radius(base)
        draw.ellipse([big_width - radius, big_height - radius, big_width + radius, big_height + radius], fill=palette.accent)
        draw.rectangle([margin, top_line, margin + round(base * 0.16), top_line + thin], fill=line_color)
    else:
        # 底部一条色带，顶部一条贯通的细线
        draw.rectangle([0, round(big_height * 0.88), big_width, big_height], fill=palette.accent)
        draw.rectangle([margin, top_line, big_width - margin, top_line + thin], fill=line_color)
    return canvas.resize((width, height), Image.Resampling.LANCZOS)


def _corner_radius(base: float) -> int:
    return round(base * 0.4)


def _text_bottom_limit(width: int, height: int, variant: int) -> int:
    """没有底图时文字最低能排到哪里（不压到下方的点缀）。"""
    if variant == 1:
        return height - _corner_radius(_base(width, height)) - round(height * 0.03)
    return round(height * 0.8)


def _draw_on_plain(canvas: Image.Image, heading: str, caption: str, font_path: str, palette: Palette, variant: int) -> None:
    width, height = canvas.size
    base = _base(width, height)
    margin = round(base * MARGIN_RATIO)
    top_limit = round(height * 0.17)
    bottom_limit = max(top_limit + 1, _text_bottom_limit(width, height, variant))
    block = _layout(heading, caption, font_path, base, width - margin * 2, bottom_limit - top_limit, TITLE_MAX_RATIO)
    if not block.title_lines and not block.sub_lines:
        return
    # 文字块的中心放在画面中部偏上（43% 的高度），放不下时往上挪
    top = round(height * 0.43 - block.height / 2)
    top = max(top_limit, min(top, bottom_limit - block.height))
    draw = ImageDraw.Draw(canvas)
    # 标题上方一条短而粗的色条，像刊物的栏目标记
    bar_width = round(base * 0.11)
    bar_height = max(2, round(base * 0.017))
    bar_top = top - round(base * 0.062) - bar_height
    if bar_top > round(height * 0.085):
        draw.rectangle([margin, bar_top, margin + bar_width, bar_top + bar_height], fill=palette.accent)
    _draw_block(draw, block, margin, top, palette.title, _mix(palette.title, palette.background, 0.28))


def _photo_canvas(background: bytes, width: int, height: int) -> Image.Image:
    """底图居中裁成目标比例，整体压暗，下半部分再叠一层自下而上的深色渐变。"""
    try:
        photo = imaging.open_upright(background)
    except imaging.IMAGE_ERRORS as exc:
        raise MediaFailed(MSG_BAD_BACKGROUND) from exc
    photo = ImageOps.fit(photo, (width, height), Image.Resampling.LANCZOS, centering=(0.5, 0.5))
    photo = ImageEnhance.Brightness(photo).enhance(0.84)
    # 渐变从画面 36% 的高度开始，越往下越深；用平滑曲线过渡，看不出分界
    start = 0.36
    strongest = 0.84
    steps = 256
    strip = Image.new("L", (1, steps))
    values = []
    for index in range(steps):
        position = index / (steps - 1)
        progress = max(0.0, (position - start) / (1 - start))
        eased = progress * progress * (3 - 2 * progress)
        values.append(round(255 * strongest * eased))
    strip.putdata(values)
    mask = strip.resize((width, height), Image.Resampling.BILINEAR)
    return Image.composite(Image.new("RGB", (width, height), (8, 8, 10)), photo, mask)


def _draw_on_photo(canvas: Image.Image, heading: str, caption: str, font_path: str, accent: tuple[int, int, int]) -> Image.Image:
    width, height = canvas.size
    base = _base(width, height)
    margin = round(base * MARGIN_RATIO)
    block = _layout(heading, caption, font_path, base, width - margin * 2, round(height * 0.5), TITLE_MAX_RATIO_ON_PHOTO)
    if not block.title_lines and not block.sub_lines:
        return canvas
    # 文字块贴着下边排：底部留出 8.5% 的高度
    top = max(round(height * 0.1), height - round(height * 0.085) - block.height)
    # 先画一层模糊的深色影子托住文字，底图再花也看得清
    shadow = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    offset = max(1, round(block.title_size * 0.02))
    _draw_block(ImageDraw.Draw(shadow), block, margin, top + offset, (0, 0, 0, 130), (0, 0, 0, 130))
    shadow = shadow.filter(ImageFilter.GaussianBlur(max(1.0, block.title_size * 0.05)))
    result = Image.alpha_composite(canvas.convert("RGBA"), shadow).convert("RGB")
    draw = ImageDraw.Draw(result)
    bar_width = round(base * 0.11)
    bar_height = max(2, round(base * 0.015))
    bar_top = top - round(base * 0.058) - bar_height
    if bar_top > 0:
        draw.rectangle([margin, bar_top, margin + bar_width, bar_top + bar_height], fill=accent)
    _draw_block(draw, block, margin, top, (255, 255, 255), (236, 236, 236))
    return result


def contrast_ratio(first: tuple[int, int, int], second: tuple[int, int, int]) -> float:
    """两种颜色的对比度（WCAG 的算法），1 到 21。"""

    def luminance(color: tuple[int, int, int]) -> float:
        channels = []
        for value in color:
            ratio = value / 255
            channels.append(ratio / 12.92 if ratio <= 0.03928 else ((ratio + 0.055) / 1.055) ** 2.4)
        return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]

    lighter, darker = sorted((luminance(first), luminance(second)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)
