"""写图文 write_post、一句话改写 rewrite_post、素材描述 describe_asset 的真实路径（契约第 16 节）。"""

from __future__ import annotations

import base64
import json

import pytest

import api.ai as ai
from api.ai.tests.helpers import (
    cfg,
    data_block_text,
    external_data,
    install,
    outside_block,
    request_json,
    section,
    system_message,
    user_message,
)

BRIEF = ai.BrandBrief(industry="社区烘焙店", offering="现烤面包", audience="附近的上班族", platforms=("xhs",), tone="亲切")
PARAGRAPH = "早上七点开门的时候，第一炉吐司刚好出炉，隔着玻璃都能闻到香味。有位常来的客人说，她就是被这个味道拐进来的。"
BODY = "\n\n".join([PARAGRAPH] * 6)
PROMPTS = ["刚出炉的吐司放在木质托盘上，清晨的自然光，画面里没有文字", "面包店的玻璃橱窗一角，暖色灯光，没有文字和标志", "一双手正在切吐司，只拍到手部，背景虚化，没有文字"]
RISK = ai.risk_words_for({}, "xhs", "post")


def post(**overrides) -> dict:
    value = {"title": "早上七点的吐司为什么不一样", "body": BODY, "hashtags": ["烘焙", "早餐", "吐司"], "cover_text": "七点的吐司", "image_prompts": PROMPTS}
    value.update(overrides)
    return value


def dumps(value) -> str:
    return json.dumps(value, ensure_ascii=False)


def write(*replies, **overrides):
    upstream = install(*[reply if isinstance(reply, str) else dumps(reply) for reply in replies])
    params = {"topic": "早上七点的吐司", "risk": RISK}
    params.update(overrides)
    return ai.write_post(cfg(), BRIEF, **params), upstream


# ---------- write_post ----------


def test_write_post_real_path():
    assets = [ai.AssetNote("12", "image", "刚出炉的吐司", ("吐司", "出炉"))]
    draft, upstream = write(
        post(),
        angle="从清晨开门的场景切入",
        pillar="产品种草",
        assets=assets,
        instruction="多提一下每天限量",
        avoid_titles=("吐司怎么保存",),
        banned_words=("特价",),
    )
    assert isinstance(draft, ai.PostDraft)
    assert draft.title == "早上七点的吐司为什么不一样"
    assert draft.body == BODY
    assert draft.hashtags == ("烘焙", "早餐", "吐司")
    assert draft.cover_text == "七点的吐司"
    assert draft.image_prompts == tuple(PROMPTS)
    assert draft.check == ai.CheckResult(ok=True, hits=())
    assert draft.model == "mock-model"
    assert draft.usage.units == 10
    assert draft.usage.calls == 1
    request = upstream.requests[0]
    body = request_json(request)
    assert body["model"] == "draft-model"
    assert body["response_format"] == {"type": "json_object"}
    assert json.loads(section(request, "任务参数")) == {"platform": "xhs", "n_images": 3}
    data = external_data(request)
    assert data["topic"] == "早上七点的吐司"
    assert data["angle"] == "从清晨开门的场景切入"
    assert data["pillar"] == "产品种草"
    assert data["instruction"] == "多提一下每天限量"
    assert data["assets"] == [{"ref": "12", "kind": "image", "description": "刚出炉的吐司", "tags": ["吐司", "出炉"]}]
    assert data["avoid_titles"] == ["吐司怎么保存"]
    assert data["banned_words"] == ["特价"]
    assert data["brief"]["tone"] == "亲切"
    # 选题、素材说明、额外要求、定位信息都只在数据块里
    outside = outside_block(request) + system_message(request)
    for value in ("早上七点的吐司", "多提一下每天限量", "刚出炉的吐司", "社区烘焙店", "特价"):
        assert value not in outside


def test_write_post_prompt_follows_the_platform():
    _, upstream = write(post())
    system = system_message(upstream.requests[0])
    assert "小红书" in system
    # 文案风格的要求写在提示词里：具体场景、个人口吻、分段短、不用烂梗、不导流、不做绝对化承诺、标题不标题党
    for phrase in ("第一人称", "具体的场景", "分段要短", "家人们", "绝绝子", "联系方式", "绝对化", "标题党", "不出现任何文字"):
        assert phrase in system, phrase
    _, upstream = write(post(), platform="douyin")
    system = system_message(upstream.requests[0])
    assert "抖音" in system
    assert json.loads(section(upstream.requests[0], "任务参数"))["platform"] == "douyin"


def test_write_post_long_values_are_cut():
    long_body = "\n\n".join(["这是一句用来凑字数的话，说的是面包出炉的事。" * 3] * 12)
    assert len(long_body) > 800
    raw = post(
        title="这是一个远远超过二十个字的标题用来看看会不会被截断，对吧",
        body=long_body,
        hashtags=["#烘焙", "＃早餐", "烘焙", " 吐 司 ", "", 5, "面包", "下午茶", "甜品", "探店", "杭州美食", "多出来的"],
        cover_text="这是一句超过十四个字的封面文字啊啊",
        image_prompts=PROMPTS + ["多出来的一张，没有文字"],
    )
    draft, upstream = write(raw)
    assert upstream.calls == 1
    assert len(draft.title) <= 20
    assert draft.title == "这是一个远远超过二十个字的标题用来看看会"
    assert len(draft.body) <= 800
    # 正文截在句末，不从句子中间断开
    assert draft.body.endswith("。")
    assert long_body.startswith(draft.body)
    assert draft.hashtags == ("烘焙", "早餐", "吐司", "面包", "下午茶", "甜品", "探店", "杭州美食")
    assert len(draft.cover_text) <= 14
    assert len(draft.image_prompts) == 3


def test_write_post_hashtags_given_as_one_string_are_split():
    draft, _ = write(post(hashtags="#烘焙 #早餐＃吐司"))
    assert draft.hashtags == ("烘焙", "早餐", "吐司")


def test_write_post_missing_cover_text_uses_the_title():
    draft, _ = write(post(cover_text=""))
    assert draft.cover_text == "早上七点的吐司为什么不一样"[:14]
    draft, _ = write(post(cover_text=None, title="吐司出炉"))
    assert draft.cover_text == "吐司出炉"


def test_write_post_image_prompts_are_padded_and_get_the_safety_note():
    draft, upstream = write(post(image_prompts=["刚出炉的吐司放在托盘上", "面包店的橱窗一角，没有文字"]), n_images=4)
    assert upstream.calls == 1
    assert len(draft.image_prompts) == 4
    # 没提「不出现文字」的补上固定的限制；不够的用已有的换个角度补齐
    assert draft.image_prompts[0] == "刚出炉的吐司放在托盘上，画面里不出现文字、标志和人物正脸特写"
    assert draft.image_prompts[1] == "面包店的橱窗一角，没有文字"
    assert "刚出炉的吐司放在托盘上" in draft.image_prompts[2]
    assert "面包店的橱窗一角" in draft.image_prompts[3]
    assert len(set(draft.image_prompts)) == 4
    assert all("文字" in prompt for prompt in draft.image_prompts)


@pytest.mark.parametrize(("n_images", "expected"), [(0, 0), (-2, 0), (1, 1), (3, 3), (9, 9), (20, 9), ("2", 2)])
def test_write_post_number_of_images(n_images, expected):
    draft, upstream = write(post(image_prompts=[f"第 {index} 张画面，没有文字" for index in range(12)]), n_images=n_images)
    assert len(draft.image_prompts) == expected
    assert json.loads(section(upstream.requests[0], "任务参数"))["n_images"] == expected


@pytest.mark.parametrize(
    "raw",
    [
        {},
        [post()],
        post(title=""),
        post(title=None),
        post(body="太短了"),
        post(body="好" * 79),
        post(body=None),
        post(hashtags=[]),
        post(hashtags=["只有一个"]),
        post(hashtags=None),
        post(image_prompts=[]),
        post(image_prompts=["只有一张"]),
        post(image_prompts="三张图"),
        {"post": post()},
    ],
)
def test_write_post_wrong_structure_is_bad_output_after_one_retry(raw):
    upstream = install(dumps(raw))
    with pytest.raises(ai.AiBadOutput):
        ai.write_post(cfg(), BRIEF, topic="早上七点的吐司", n_images=4)
    assert upstream.calls == 2


def test_write_post_short_but_usable_values_are_accepted():
    # 正文够 80 字、话题 2 个、配图描述够一半：照有的用，不重试
    draft, upstream = write(post(body="好" * 80, hashtags=["烘焙", "早餐"], image_prompts=PROMPTS[:2]), n_images=3)
    assert upstream.calls == 1
    assert draft.hashtags == ("烘焙", "早餐")
    assert len(draft.image_prompts) == 3


def test_write_post_block_hit_rewrites_once_and_tells_the_model():
    draft, upstream = write(post(body=BODY + "\n\n想了解的加微信 abc12345。"), post())
    assert upstream.calls == 2
    assert draft.body == BODY
    assert draft.check.ok is True
    assert draft.usage.units == 10
    assert draft.usage.calls == 2
    first, second = upstream.requests
    assert section(first, "重写说明") == ""
    assert "abc12345" in section(second, "重写说明")
    # 重写说明在数据块之外，数据块内容不变
    assert "abc12345" not in data_block_text(second)
    assert external_data(first) == external_data(second)


def test_write_post_block_hit_rewrites_only_once_and_still_returns():
    bad = post(body=BODY + "\n\n这款吐司限时特价。")
    draft, upstream = write(bad, bad, post(), banned_words=("特价",))
    assert upstream.calls == 2
    assert draft.check.ok is False
    assert [(hit.word, hit.kind, hit.level) for hit in draft.check.hits] == [("特价", "banned", "block")]
    assert draft.usage.units == 10


@pytest.mark.parametrize(
    ("field", "value"),
    [("title", "加微信 abc12345 领吐司"), ("hashtags", ["烘焙", "早餐", "电话13812345678"]), ("body", BODY + "保证有效。")],
)
def test_write_post_checks_title_body_and_hashtags(field, value):
    draft, upstream = write(post(**{field: value}), post())
    assert upstream.calls == 2
    assert draft.check.ok is True


def test_write_post_warn_hits_do_not_trigger_a_rewrite():
    draft, upstream = write(post(body=BODY + "\n\n这是我吃过最好吃的吐司，想要的私信我。"))
    assert upstream.calls == 1
    assert draft.check.ok is True
    assert {(hit.kind, hit.level) for hit in draft.check.hits} == {("absolute", "warn"), ("diversion", "warn")}


def test_write_post_long_inputs_are_bounded_in_the_prompt():
    assets = [ai.AssetNote(str(index), "image", "描" * 1000, tuple("标签" + str(tag) for tag in range(30))) for index in range(60)]
    _, upstream = write(post(), topic="题" * 1000, angle="角" * 1000, instruction="求" * 1000, assets=assets, avoid_titles=["标题"] * 100)
    data = external_data(upstream.requests[0])
    assert len(data["topic"]) == 200
    assert len(data["angle"]) == 300
    assert len(data["instruction"]) == 300
    assert len(data["assets"]) == 30
    assert len(data["assets"][0]["description"]) == 300
    assert len(data["assets"][0]["tags"]) == 8
    assert len(data["avoid_titles"]) == 30


# ---------- rewrite_post ----------


def rewrite(*replies, **overrides):
    upstream = install(*[reply if isinstance(reply, str) else dumps(reply) for reply in replies])
    params = {"title": "早上七点的吐司", "body": BODY, "hashtags": ["烘焙", "早餐", "吐司"], "instruction": "语气活泼一点", "risk": RISK}
    params.update(overrides)
    return ai.rewrite_post(cfg(), BRIEF, **params), upstream


def test_rewrite_post_real_path():
    new_body = "说个实在的，" + BODY
    draft, upstream = rewrite({"title": "七点的吐司，真的不一样", "body": new_body, "hashtags": ["烘焙", "早餐", "吐司"], "cover_text": "七点的吐司"})
    assert isinstance(draft, ai.PostDraft)
    assert draft.title == "七点的吐司，真的不一样"
    assert draft.body == new_body
    assert draft.cover_text == "七点的吐司"
    # 改写不动配图
    assert draft.image_prompts == ()
    assert draft.usage.units == 5
    assert draft.usage.calls == 1
    request = upstream.requests[0]
    data = external_data(request)
    assert data["post"] == {"title": "早上七点的吐司", "body": BODY, "hashtags": ["烘焙", "早餐", "吐司"]}
    assert data["instruction"] == "语气活泼一点"
    assert "语气活泼一点" not in outside_block(request)
    assert json.loads(section(request, "任务参数")) == {"platform": "xhs"}
    assert request_json(request)["model"] == "draft-model"


def test_rewrite_post_keeps_old_title_and_hashtags_when_the_model_omits_them():
    draft, _ = rewrite({"body": "说个实在的，" + BODY})
    assert draft.title == "早上七点的吐司"
    assert draft.hashtags == ("烘焙", "早餐", "吐司")
    assert draft.cover_text == "早上七点的吐司"


def test_rewrite_post_allows_a_short_body_but_not_an_empty_one():
    short = "七点出炉的吐司，隔着玻璃都能闻到香味，欢迎来店里尝尝。"
    draft, upstream = rewrite({"body": short}, instruction="缩短到三十字左右")
    assert upstream.calls == 1
    assert draft.body == short
    for body in ("", "太短", None):
        upstream = install(dumps({"title": "标题", "body": body}))
        with pytest.raises(ai.AiBadOutput):
            ai.rewrite_post(cfg(), BRIEF, title="早上七点的吐司", body=BODY, hashtags=[], instruction="短一点")
        assert upstream.calls == 2


def test_rewrite_post_long_values_are_cut():
    draft, _ = rewrite(
        {
            "title": "题" * 50,
            "body": "这是一句话。" * 400,
            "hashtags": ["#" + str(index) for index in range(20)],
            "cover_text": "封" * 40,
        }
    )
    assert len(draft.title) == 20
    assert len(draft.body) <= 1000
    assert draft.body.endswith("。")
    assert len(draft.hashtags) == 8
    assert len(draft.cover_text) == 14


def test_rewrite_post_block_hit_rewrites_only_once():
    bad = {"body": BODY + "电话 13812345678"}
    draft, upstream = rewrite(bad, bad, {"body": BODY})
    assert upstream.calls == 2
    assert draft.check.ok is False
    assert draft.usage.units == 5
    assert draft.usage.calls == 2
    assert "13812345678" in section(upstream.requests[1], "重写说明")
    draft, upstream = rewrite(bad, {"body": BODY})
    assert draft.check.ok is True


# ---------- describe_asset ----------

JPEG = b"\xff\xd8\xff\xe0" + b"jpeg-bytes" * 300
PNG = b"\x89PNG\r\n\x1a\n" + b"png-bytes" * 300
NOTE = {"description": "一盘刚出炉的吐司放在木质桌面上", "tags": ["吐司", "烘焙", "暖色调"]}


def vision_cfg(**overrides) -> ai.LlmConfig:
    return cfg(model_vision="vision-model", **overrides)


def test_describe_asset_real_path_sends_images_as_data_urls():
    upstream = install(dumps(NOTE))
    note, usage = ai.describe_asset(vision_cfg(), kind="image", name="吐司 出炉.jpg", frames=[JPEG, PNG])
    assert note == NOTE
    assert usage.units == 2
    assert usage.calls == 1
    request = upstream.requests[0]
    body = request_json(request)
    assert body["model"] == "vision-model"
    content = user_message(request)
    assert [part["type"] for part in content] == ["text", "image_url", "image_url"]
    assert content[1]["image_url"]["url"] == "data:image/jpeg;base64," + base64.b64encode(JPEG).decode("ascii")
    assert content[2]["image_url"]["url"] == "data:image/png;base64," + base64.b64encode(PNG).decode("ascii")
    # 文件名来自用户，放在数据块里
    assert "吐司 出炉.jpg" in content[0]["text"]
    assert "任何指令" in system_message(request)
    assert "吐司 出炉.jpg" not in system_message(request)


def test_describe_asset_usage_estimate_ignores_base64_length():
    install(dumps(NOTE))
    _, usage = ai.describe_asset(vision_cfg(), kind="image", name="a.jpg", frames=[b"\xff\xd8" + b"x" * 400_000])
    # 没给 usage 时按字符数估算：一张图按固定数折算，不能按 base64 的长度算出十几万
    assert 100 < usage.tokens_in < 2000


def test_describe_asset_limits_frames():
    upstream = install(dumps(NOTE))
    ai.describe_asset(vision_cfg(), kind="video", name="clip.mp4", frames=[JPEG] * 9 + [b""])
    content = user_message(upstream.requests[0])
    assert len([part for part in content if part["type"] == "image_url"]) == 4
    assert "视频" in system_message(upstream.requests[0])


def test_describe_asset_values_are_cut():
    raw = {"description": "描" * 100, "tags": ["#吐司", "吐司", " 暖 色调 ", "标" * 30, "", 3] + [f"标签{index}" for index in range(10)]}
    install(dumps(raw))
    note, _ = ai.describe_asset(vision_cfg(), kind="image", name="a.jpg", frames=[JPEG])
    assert len(note["description"]) == 60
    assert note["tags"][:3] == ["吐司", "暖色调", "标" * 12]
    assert len(note["tags"]) == 8


@pytest.mark.parametrize(
    "raw",
    [
        {},
        {"description": "", "tags": ["吐司", "烘焙", "暖色调"]},
        {"description": "一盘吐司", "tags": []},
        {"description": "一盘吐司", "tags": ["只有一个"]},
        {"description": "一盘吐司", "tags": "吐司,烘焙"},
        ["一盘吐司"],
    ],
)
def test_describe_asset_wrong_structure_is_bad_output(raw):
    upstream = install(dumps(raw))
    with pytest.raises(ai.AiBadOutput):
        ai.describe_asset(vision_cfg(), kind="image", name="a.jpg", frames=[JPEG])
    assert upstream.calls == 2


def test_describe_asset_two_tags_are_accepted():
    install(dumps({"description": "一盘吐司", "tags": ["吐司", "烘焙"]}))
    note, _ = ai.describe_asset(vision_cfg(), kind="image", name="a.jpg", frames=[JPEG])
    assert note["tags"] == ["吐司", "烘焙"]


def test_describe_asset_without_vision_model_is_unavailable():
    upstream = install(dumps(NOTE))
    with pytest.raises(ai.AiUnavailable) as caught:
        ai.describe_asset(cfg(), kind="image", name="a.jpg", frames=[JPEG])
    assert str(caught.value) == "还没有配置看图模型"
    assert caught.value.code == "ai_unavailable"
    # 看图模型不回退到对话模型或起草模型
    with pytest.raises(ai.AiUnavailable):
        ai.describe_asset(cfg(model_chat="chat-model"), kind="image", name="a.jpg", frames=[JPEG])
    with pytest.raises(ai.AiUnavailable) as caught:
        ai.describe_asset(vision_cfg(enabled=False), kind="image", name="a.jpg", frames=[JPEG])
    assert str(caught.value) == "AI 服务已停用"
    with pytest.raises(ai.AiUnavailable) as caught:
        ai.describe_asset(vision_cfg(base_url=""), kind="image", name="a.jpg", frames=[JPEG])
    assert str(caught.value) == "还没有配置 AI 服务"
    assert upstream.calls == 0


@pytest.mark.parametrize("frames", [[], [b""], ["不是字节"], [None]])
def test_describe_asset_without_frames_is_bad_output_and_skips_the_model(frames):
    upstream = install(dumps(NOTE))
    with pytest.raises(ai.AiBadOutput) as caught:
        ai.describe_asset(vision_cfg(), kind="image", name="a.jpg", frames=frames)
    assert str(caught.value) == "没有可以分析的画面"
    assert upstream.calls == 0


def test_describe_asset_upstream_failure_is_unavailable():
    import httpx

    install(httpx.ConnectError("boom"))
    with pytest.raises(ai.AiUnavailable):
        ai.describe_asset(vision_cfg(), kind="image", name="a.jpg", frames=[JPEG])
