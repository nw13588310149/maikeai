"""内容流水线出图、出镜头之前的那一步：不调模型，按 skill 包的结构把写稿时写好的画面描述补齐。"""

import re

from api.ai.media_prompts import optimize_image_prompt, optimize_video_prompt
from api.ai.skills.director import IMAGE_LIMIT, SHOT_LIMIT

SEEDREAM = "doubao-seedream-5-5-261028"
SEEDANCE = "doubao-seedance-2-5-260628"
PARAMS = re.compile(r"9\s*[:：]\s*16|16\s*[:：]\s*9|3\s*[:：]\s*4|\d+\s*秒|1080|720|\dK", re.I)


def test_image_prompt_keeps_the_description_and_adds_what_is_missing():
    result = optimize_image_prompt(
        "刚出炉的天然酵种欧包放在木托盘上",
        title="早上七点的欧包",
        topic="社区早餐",
        angle="展示出炉后的细节",
        platform="xhs",
        model=SEEDREAM,
        index=1,
        industry="社区烘焙店",
    )

    assert "刚出炉的天然酵种欧包放在木托盘上" in result
    assert "社区早餐" in result
    assert result.startswith("小红书图文配图，实拍质感的照片。")
    # 描述里没说光线：按餐饮场景补一句
    assert "暖色的自然光从侧面照过来" in result
    assert "画面里不出现文字、标志、水印和二维码" in result
    assert len(result) <= IMAGE_LIMIT


def test_image_prompt_does_not_write_parameters_into_the_text():
    # 画幅、像素由接口参数决定，写进正文反而会被模型画成字
    for index in (0, 1):
        result = optimize_image_prompt("一杯手冲咖啡放在窗边的木桌上", platform="xhs", model=SEEDREAM, index=index)
        assert not PARAMS.search(result), result
        assert "竖版" not in result


def test_first_image_is_composed_as_the_cover_base():
    cover = optimize_image_prompt("切开的欧包，45 度俯视", platform="xhs", index=0, industry="烘焙店")
    inner = optimize_image_prompt("切开的欧包，45 度俯视", platform="xhs", index=2, industry="烘焙店")

    # 标题叠在封面的下半部分：第一张不管描述里怎么写构图，都留出下方的位置
    assert "下方三分之一保持简洁" in cover
    assert "下方三分之一" not in inner
    # 其余各张：描述里已经有机位，不再补构图
    assert "前景和背景有层次" not in inner


def test_image_prompt_does_not_repeat_what_the_description_already_says():
    described = "原木桌上的粗陶盘里放着切开的欧包，45 度俯视，暖色的晨光从左侧的窗户照进来"
    result = optimize_image_prompt(described, platform="xhs", index=2, industry="烘焙店")

    assert result.count("光") == described.count("光")
    assert "前景和背景有层次" not in result


def test_image_prompt_keeps_the_style_the_writer_asked_for():
    result = optimize_image_prompt("手绘插画风格的面包店门头，暖黄色", platform="xhs", index=1)

    assert "手绘插画风格" in result
    assert "实拍" not in result


def test_image_scene_follows_the_shop_when_the_description_is_neutral():
    nail = optimize_image_prompt("一只手放在浅色的毛巾上", industry="美甲店", index=1)
    food = optimize_image_prompt("一只手放在浅色的毛巾上", industry="面包店", index=1)

    assert nail != food
    assert "食物" in food and "食物" not in nail


def test_long_image_description_is_cut_last_and_safety_line_survives():
    result = optimize_image_prompt("欧包" + "很香的切面" * 80, topic="社区早餐", angle="出炉", platform="xhs", index=1)

    assert len(result) <= IMAGE_LIMIT
    assert result.startswith("小红书图文配图")
    assert "画面里不出现文字、标志、水印和二维码" in result
    # 放不下时先去掉可有可无的补充
    assert "社区早餐" not in result


def test_empty_image_description_falls_back_to_title_then_topic():
    assert "早上七点的欧包" in optimize_image_prompt("", title="早上七点的欧包", topic="社区早餐")
    assert "社区早餐" in optimize_image_prompt("  ", title="", topic="社区早餐")
    assert "真实场景" in optimize_image_prompt("")


def test_video_prompt_is_one_shot_with_sound_and_no_subtitles():
    result = optimize_video_prompt(
        "烘焙师把面团从案板拿起，展示内部组织",
        title="面包出炉前的一步",
        topic="天然酵种",
        angle="让顾客看懂慢发酵",
        model=SEEDANCE,
        seconds=4,
        industry="社区烘焙店",
    )

    assert result.startswith("烘焙师把面团从案板拿起，展示内部组织。")
    assert "一个连续镜头，开场就在动作里" in result
    assert "保持一秒不动" in result
    # Seedance 会自己配声音：只要现场的声音，旁白和音乐由后期合成
    assert "声音：现场的环境声和食物本身的声音，不要背景音乐，不要旁白，人物不说话" in result
    assert "画面不出现字幕和任何文字" in result
    assert not PARAMS.search(result), result
    assert "竖屏" not in result
    assert len(result) <= SHOT_LIMIT


def test_video_prompt_speaks_plainly_to_other_models():
    result = optimize_video_prompt("美甲师给顾客的指甲刷上裸粉色的甲油，镜头缓慢推近到指尖", model="wan2.7-t2v", seconds=5, industry="美甲店")

    assert "没有背景音乐，没有人说话" in result
    assert "声音：" not in result
    # 描述里已经有镜头运动，不再补一种
    assert result.count("镜头缓慢") == 1


def test_long_video_description_is_cut_last_and_safety_lines_survive():
    result = optimize_video_prompt("烘焙师把面团拿起" + "再放下" * 300, topic="天然酵种", model=SEEDANCE, seconds=5)

    assert len(result) <= SHOT_LIMIT
    assert "不要背景音乐" in result
    assert "画面不出现字幕和任何文字" in result


def test_prompts_have_no_emoji_or_markdown():
    for result in (optimize_image_prompt("一杯咖啡", platform="xhs"), optimize_video_prompt("倒一杯咖啡", model=SEEDANCE)):
        assert not re.search("[\U0001f000-\U0001faff\u2600-\u27bf]", result)
        assert "#" not in result and "*" not in result and "`" not in result
