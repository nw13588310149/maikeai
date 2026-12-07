"""大字封面和换行规则。"""

from __future__ import annotations

import io

import pytest
from PIL import Image, ImageDraw

import api.media as media
import api.media.cover as cover
import api.media.fonts as fonts
import api.media.text as text
from api.media.tests.helpers import jpeg_bytes

LONG_TITLE = "为什么你的小红书笔记没有流量？这五个原因九成的人都踩过而且一直不知道问题出在哪里真的太可惜了"
MIXED_TITLE = "iPhone 15 Pro Max 对比 Mate 60：到底怎么选？（附 2024 实测数据）"


def opened(data: bytes) -> Image.Image:
    picture = Image.open(io.BytesIO(data))
    assert picture.format == "JPEG"
    return picture.convert("RGB")


def photo(width=900, height=600) -> bytes:
    """一张上亮下也亮的横图，用来看压暗和渐变有没有生效。"""
    picture = Image.new("RGB", (width, height), (230, 225, 210))
    ImageDraw.Draw(picture).rectangle([0, 0, width // 2, height], fill=(200, 215, 235))
    buffer = io.BytesIO()
    picture.save(buffer, format="JPEG", quality=92)
    return buffer.getvalue()


def units(line: str) -> float:
    """测试用的量法：一个字符算 1。"""
    return float(len(line))


# ---------- 封面：尺寸与两种版式 ----------


def test_cover_default_size_without_background():
    picture = opened(media.render_cover("夏日防晒别踩坑", subtitle="3 个步骤选对防晒霜", seed="a"))
    assert picture.size == (1242, 1660)


@pytest.mark.parametrize("size", [(1242, 1660), (1080, 1920), (1080, 1080), (1920, 1080), (600, 800)])
def test_cover_sizes_with_and_without_background(size):
    plain = opened(media.render_cover("三步搞定早餐，上班族也能吃好", size=size, seed="s"))
    with_photo = opened(media.render_cover("三步搞定早餐，上班族也能吃好", background=photo(), size=size, seed="s"))
    assert plain.size == size
    assert with_photo.size == size


def test_cover_is_deterministic_for_same_seed():
    first = media.render_cover("同一个标题", subtitle="副标题", seed="seed-1")
    again = media.render_cover("同一个标题", subtitle="副标题", seed="seed-1")
    assert first == again


def test_cover_seed_picks_palette():
    corners = set()
    for index in range(40):
        picture = opened(media.render_cover("换个配色", size=(300, 400), seed=f"seed-{index}"))
        corners.add(picture.getpixel((3, 200)))
    # 40 个不同的 seed 至少落在 4 组以上的底色里
    assert len(corners) >= 4
    backgrounds = {palette.background for palette in cover.PALETTES}
    for corner in corners:
        assert any(all(abs(corner[channel] - color[channel]) <= 6 for channel in range(3)) for color in backgrounds)


def test_cover_without_seed_uses_title():
    assert media.render_cover("标题甲", size=(300, 400)) == media.render_cover("标题甲", size=(300, 400))


def test_palettes_are_enough_and_readable():
    assert len(cover.PALETTES) >= 6
    for palette in cover.PALETTES:
        # 标题和底色的对比度不低于 4.5（正文可读的通用标准）
        assert cover.contrast_ratio(palette.title, palette.background) >= 4.5
        # 点缀色要能从底色里分辨出来
        assert cover.contrast_ratio(palette.accent, palette.background) >= 1.5
    assert cover.contrast_ratio((0, 0, 0), (255, 255, 255)) == pytest.approx(21.0)


def test_cover_draws_title_in_title_color():
    size = (600, 800)
    blank = opened(media.render_cover("", size=size, seed="x"))
    titled = opened(media.render_cover("封面大字", size=size, seed="x"))
    changed = sum(1 for before, after in zip(blank.getdata(), titled.getdata()) if sum(abs(a - b) for a, b in zip(before, after)) > 60)
    # 画上去的字占了相当一片面积，而且都在画面的上面三分之二
    assert changed > 5000
    lower = titled.crop((0, 600, 600, 800))
    lower_blank = blank.crop((0, 600, 600, 800))
    assert list(lower.getdata()) == list(lower_blank.getdata())


def test_cover_with_background_is_darkened_and_text_is_in_lower_half():
    size = (600, 800)
    source = photo()
    without_text = opened(media.render_cover("", background=source, size=size))
    with_text = opened(media.render_cover("封面大字", subtitle="副标题", background=source, size=size))
    # 整体压暗：最上面比原图暗一些；下面叠了渐变，比上面暗得多
    top = without_text.getpixel((500, 20))
    bottom = without_text.getpixel((500, 780))
    assert sum(top) < 230 + 225 + 210 - 40
    assert sum(bottom) < sum(top) * 0.5
    # 文字只出现在下半部分，并且是白色的
    upper_before = list(without_text.crop((0, 0, 600, 380)).getdata())
    upper_after = list(with_text.crop((0, 0, 600, 380)).getdata())
    assert upper_before == upper_after
    lower = with_text.crop((0, 400, 600, 800))
    white = sum(1 for pixel in lower.getdata() if min(pixel) > 235)
    assert white > 2000


def test_cover_background_is_cropped_to_fill():
    # 左半蓝、右半米色的横图裁成竖图：居中裁切，所以左右两边仍然各占一半
    picture = opened(media.render_cover("", background=photo(), size=(400, 800)))
    left = picture.getpixel((60, 100))
    right = picture.getpixel((340, 100))
    assert left[2] > left[0]
    assert right[0] > right[2]


def test_cover_background_exif_orientation():
    source = jpeg_bytes(300, 200, color=(120, 160, 90), exif_orientation=6)
    assert opened(media.render_cover("方向", background=source, size=(300, 400))).size == (300, 400)


def test_cover_bad_background():
    with pytest.raises(media.MediaFailed) as caught:
        media.render_cover("标题", background=b"not an image")
    assert str(caught.value) == "封面的底图打不开，换一张再试"


@pytest.mark.parametrize("title", [LONG_TITLE, MIXED_TITLE, "A" * 300, "探店", "", "带表情的标题\U0001f525\U0001f600", "第一行\n第二行"])
def test_cover_handles_all_kinds_of_titles(title):
    for background in (None, photo()):
        picture = opened(media.render_cover(title, subtitle="副标题也可能很长" * 8, background=background, size=(600, 800), seed="t"))
        assert picture.size == (600, 800)


@pytest.mark.parametrize("size", [(0, 0), (99999, 99999), ("a", "b"), None])
def test_cover_odd_sizes_are_clamped(size):
    picture = opened(media.render_cover("标题", size=size, seed="q"))
    assert 240 <= picture.width <= 4096 and 240 <= picture.height <= 4096


# ---------- 封面：标题的排版 ----------


def layout(title: str, subtitle: str = "", width: int = 1242, height: int = 1660):
    base = min(width, height * 0.75)
    margin = round(base * cover.MARGIN_RATIO)
    block = cover._layout(title, subtitle, fonts.find_font(), base, width - margin * 2, round(height * 0.6), cover.TITLE_MAX_RATIO)
    return block, width - margin * 2, base


def test_short_title_uses_the_largest_size_on_one_line():
    block, max_width, base = layout("探店")
    assert block.title_lines == ("探店",)
    assert block.title_size == round(base * cover.TITLE_MAX_RATIO)


def test_title_never_exceeds_three_lines_or_the_width():
    for title in ["三步搞定早餐，上班族也能吃好", "月入过万的副业，其实只需要每天 2 小时", LONG_TITLE, MIXED_TITLE, "A" * 300]:
        block, max_width, _ = layout(title)
        assert 1 <= len(block.title_lines) <= 3
        for line in block.title_lines:
            assert block.title_font.getlength(line) <= max_width


def test_medium_title_shrinks_instead_of_truncating():
    block, _, base = layout("月入过万的副业，其实只需要每天两个小时就够了")
    assert "".join(block.title_lines).replace(" ", "") == "月入过万的副业，其实只需要每天两个小时就够了"
    assert block.title_size < round(base * cover.TITLE_MAX_RATIO)
    assert block.overflow is False


def test_overlong_title_is_truncated_with_ellipsis_at_minimum_size():
    block, _, base = layout(LONG_TITLE)
    assert len(block.title_lines) == 3
    assert block.title_lines[-1].endswith("…")
    assert block.title_size == round(base * cover.TITLE_MIN_RATIO)
    assert LONG_TITLE.startswith(block.title_lines[0])


def test_title_breaks_after_punctuation_when_possible():
    block, _, _ = layout("三步搞定早餐，上班族也能吃好")
    assert block.title_lines == ("三步搞定早餐，", "上班族也能吃好")


def test_title_lines_do_not_start_with_closing_punctuation():
    for title in [LONG_TITLE, MIXED_TITLE, "今天吃什么？明天吃什么！后天还吃什么，大后天呢。", "好物分享、平价替代、学生党必看、不踩雷"]:
        block, _, _ = layout(title)
        for line in block.title_lines:
            assert line[0] not in "，。！？；：、）》」』”’…,.!?;:)"


def test_english_words_and_numbers_stay_whole():
    block, _, _ = layout(MIXED_TITLE)
    joined = " ".join(block.title_lines)
    for word in ["iPhone", "15", "Pro", "Max", "Mate", "60"]:
        assert any(word in line for line in block.title_lines), word
    assert "iPho ne" not in joined


def test_subtitle_is_smaller_and_at_most_two_lines():
    block, max_width, _ = layout("主标题", "副标题" * 40)
    assert block.sub_font.size < block.title_font.size
    assert len(block.sub_lines) == 2
    assert block.sub_lines[-1].endswith("…")
    assert all(block.sub_font.getlength(line) <= max_width for line in block.sub_lines)


def test_characters_missing_from_font_are_dropped():
    path = fonts.find_font()
    assert fonts.can_render(path, "国") is True
    assert fonts.can_render(path, "A") is True
    assert fonts.can_render(path, "\U0001f600") is False
    assert fonts.printable(path, "夏日\U0001f525防晒  必看") == "夏日防晒 必看"
    # 封面在排版之前先把画不出来的字符去掉，不会留下方框
    block, _, _ = layout(fonts.printable(path, "夏日\U0001f525防晒"))
    assert block.title_lines == ("夏日防晒",)


# ---------- 字体 ----------


def test_find_font_is_cached_and_exists():
    import os

    path = media.find_font()
    assert os.path.isfile(path)
    assert media.find_font() == path


def test_find_font_prefers_environment_variable(monkeypatch, tmp_path):
    import shutil

    copy = tmp_path / "custom-font.ttc"
    shutil.copyfile(media.find_font(), copy)
    monkeypatch.setenv("MEDIA_FONT", str(copy))
    assert media.find_font() == str(copy)
    # 环境变量指向的文件不存在时，继续按系统字体找
    monkeypatch.setenv("MEDIA_FONT", str(tmp_path / "missing.ttf"))
    assert media.find_font() != str(tmp_path / "missing.ttf")


def test_no_chinese_font_is_unavailable(monkeypatch):
    monkeypatch.setattr(fonts, "CANDIDATES", ())
    with pytest.raises(media.MediaUnavailable) as caught:
        media.find_font()
    assert str(caught.value) == "服务器没有安装中文字体"
    # 封面不退回到画不出中文的默认字体
    with pytest.raises(media.MediaUnavailable):
        media.render_cover("标题")


def test_font_candidates_cover_three_systems():
    joined = " ".join(fonts.CANDIDATES)
    for name in ["msyhbd.ttc", "msyh.ttc", "simhei.ttf", "NotoSansCJK-Bold.ttc", "NotoSansCJK-Regular.ttc", "PingFang.ttc"]:
        assert name in joined


# ---------- 换行规则 ----------


def test_wrap_chinese_by_character():
    assert text.wrap("一二三四五六七八九十", 4, units) == ["一二三四", "五六七八", "九十"]


def test_wrap_keeps_english_words_and_numbers_whole():
    assert text.wrap("hello wonderful world 2024", 11, units) == ["hello", "wonderful", "world 2024"]
    assert text.wrap("买了iPhone15真香", 8, units) == ["买了", "iPhone15", "真香"]
    assert text.wrap("打折 3.5% 起", 5, units) == ["打折", "3.5%", "起"]
    assert text.wrap("早上10:30开门", 5, units) == ["早上", "10:30", "开门"]
    assert text.wrap("月销1,000件", 6, units) == ["月销", "1,000件"]


def test_wrap_closing_punctuation_never_starts_a_line():
    lines = text.wrap("今天真好，明天更好。后天呢？", 4, units)
    # 第一行本来还放得下一个字，但「好」后面跟着逗号，逗号不能落到下一行的行首，所以两个一起换行
    assert lines == ["今天真", "好，明天", "更好。后", "天呢？"]
    for line in lines:
        assert line[0] not in "，。？"


def test_wrap_opening_punctuation_never_ends_a_line():
    lines = text.wrap("推荐一本书《活着》很好看", 6, units)
    # 第一行还有一格空位，但书名号不能留在行尾，跟着「活」一起到下一行
    assert lines == ["推荐一本书", "《活着》很好", "看"]
    assert text.wrap('他说"好的"然后走了', 4, units) == ["他说", '"好的"', "然后走了"]
    assert text.wrap("关注 #好物分享 话题", 6, units) == ["关注", "#好物分享", "话题"]


def test_wrap_overlong_word_is_split_as_last_resort():
    assert text.wrap("abcdefghij", 4, units) == ["abcd", "efgh", "ij"]


def test_wrap_respects_newlines_and_collapses_spaces():
    assert text.wrap("第一行\n\n第二行   后半", 20, units) == ["第一行", "第二行 后半"]
    assert text.wrap("", 10, units) == []
    assert text.wrap("   ", 10, units) == []


def test_wrap_balanced_evens_out_lines():
    assert text.wrap("一二三四五六七八九", 8, units) == ["一二三四五六七八", "九"]
    assert text.wrap_balanced("一二三四五六七八九", 8, units) == ["一二三四五", "六七八九"]
    assert text.wrap_balanced("短", 8, units) == ["短"]


def test_wrap_phrases_only_breaks_after_punctuation():
    assert text.wrap_phrases("三步搞定早餐，上班族也能吃好", 8, units) == ["三步搞定早餐，", "上班族也能吃好"]
    assert text.wrap_phrases("一句很长很长没有标点的话", 8, units) is None
    assert text.wrap_phrases("好，很好，非常好", 5, units) == ["好，很好，", "非常好"]


def test_wrap_natural_prefers_punctuation():
    assert text.wrap_natural("夏天到了，防晒一定要做好。", 14, text.display_units) == ["夏天到了，防晒一定要做好。"]
    assert text.wrap_natural("夏天到了，防晒一定要做好。", 8, text.display_units) == ["夏天到了，", "防晒一定要做好。"]
    lines = text.wrap_natural("这是一句特别特别长而且完全没有任何标点符号的话", 10, text.display_units)
    assert all(text.display_units(line) <= 10 for line in lines)
    assert "".join(lines) == "这是一句特别特别长而且完全没有任何标点符号的话"


def test_truncate_adds_ellipsis_within_width():
    lines = ["一二三四", "五六七八", "九十一二"]
    assert text.truncate(lines, 3, 4, units) == lines
    assert text.truncate(lines, 2, 4, units) == ["一二三四", "五六七…"]
    assert text.truncate(["你好，", "世界，", "再见"], 2, 3, units) == ["你好，", "世界…"]


def test_display_units():
    assert text.display_units("汉字") == 2.0
    assert text.display_units("ab") == pytest.approx(1.1)
    assert text.display_units("，") == 1.0
