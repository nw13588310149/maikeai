"""写内容的部分：图文、一句话改写、视频分镜脚本、一句话重剪、素材描述（契约第 16 节）。

写稿和脚本用起草模型（cfg.model_draft），素材描述用看图模型（cfg.model_vision）。
模型的输出先做结构校验和取值收敛，再过一遍文本检查：有 block 命中时只重写一次，重写后仍有命中照常返回（check.ok=False）。
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from functools import partial
from typing import Any

from .checking import check_post, check_script_texts
from .client import MSG_BAD_STRUCTURE, MSG_DISABLED, chat_json
from .common import clean_text, clip, enough, fake_usage, fit_paragraphs, fit_plain, one_line, to_int
from .fake_content import fake_asset_note, fake_post, fake_revise, fake_rewrite, fake_script
from .prompts_studio import asset_messages, post_messages, revise_messages, rewrite_messages, script_messages
from .types import (
    AiBadOutput,
    AiUnavailable,
    AssetNote,
    BrandBrief,
    CheckResult,
    LlmConfig,
    PostDraft,
    RiskWords,
    ScriptDraft,
    Shot,
    Usage,
    add_usage,
    usage_with_units,
)

# 计费单位（契约第 13.4 节）：写一条图文或脚本 10，一句话改写或重剪 5，素材分析 2
_UNITS_WRITE = 10
_UNITS_REWRITE = 5
_UNITS_TAG = 2

MSG_NO_ASSETS = "没有可用的素材"
MSG_BAD_MODE = "不支持这种视频形式"
MSG_NO_VISION = "还没有配置看图模型"
MSG_NO_FRAMES = "没有可以分析的画面"

_TITLE_MAX = 20
_COVER_MAX = 14
_TAG_MAX = 20
_TAGS_MIN = 3
_TAGS_MAX = 8
# 图文正文：要求 300–800 字。超过 800 截断；不足 80 字算没写出来
_POST_BODY_MAX = 800
_POST_BODY_MIN = 80
# 改写后的正文：商家可能就是要一个很短的版本，所以只拦几乎没写的；上限同文本检查的 1000 字
_REWRITE_BODY_MAX = 1000
_REWRITE_BODY_MIN = 20
# 视频的发布文案最长留这么多字
_SCRIPT_BODY_MAX = 500
_MAX_IMAGES = 9
_IMAGE_PROMPT_MAX = 200
_IMAGE_SAFE = "画面里不出现文字、标志和人物正脸特写"

# 镜头：每个 2–8 秒；字幕不超过 18 字；旁白按每秒 4 个字
_SHOT_MIN_MS = 2000
_SHOT_MAX_MS = 8000
_CAPTION_MAX = 18
_CHARS_PER_SECOND = 4
_SHOT_PROMPT_MAX = 300
_MAX_SHOTS = 40
# 成片时长的取值范围（与工作流里 create.video_seconds 的范围一致）；与目标相差超过 20% 时调整各镜头时长
_SECONDS_MIN = 10
_SECONDS_MAX = 60
_TOTAL_TOLERANCE = 0.2
_SCRIPT_MODES = ("mix_cut", "ai_video")
_NARRATION_BREAKS = "，。！？、；,.!?; "

# 素材描述：一句不超过 60 字的说明，3–8 个标签；最多看 4 张画面，单张超过 8 MB 的不传
_ASSET_DESC_MAX = 60
_ASSET_TAG_MAX = 12
_MAX_FRAMES = 4
_MAX_FRAME_BYTES = 8 * 1024 * 1024


def write_post(
    cfg: LlmConfig,
    brief: BrandBrief,
    *,
    topic: str,
    angle: str = "",
    pillar: str = "",
    platform: str = "xhs",
    n_images: int = 3,
    assets: Sequence[AssetNote] = (),
    instruction: str = "",
    avoid_titles: Sequence[str] = (),
    banned_words: Sequence[str] = (),
    risk: RiskWords = RiskWords(),
    workflow_instruction: str = "",
) -> PostDraft:
    """写一篇图文：标题不超过 20 字，正文分段、不超过 800 字，话题 3–8 个，封面字不超过 14 字，配图描述 n_images 条。

    生成后过 check_post，有 block 命中时把命中的片段告诉模型、只重写一次；仍有命中照常返回（check.ok=False）。
    """
    n_images = max(0, min(to_int(n_images), _MAX_IMAGES))
    parse = partial(_parse_post, n_images)

    def generate(avoid: tuple[str, ...]) -> tuple[dict, Usage, str]:
        if cfg.fake:
            raw = fake_post(
                brief,
                topic=topic,
                angle=angle,
                pillar=pillar,
                n_images=n_images,
                assets=assets,
                instruction=instruction,
                avoid_titles=avoid_titles,
                avoid=avoid,
            )
            return parse(raw), fake_usage(0, topic + angle + instruction, raw["body"]), "fake"
        prompt = partial(
            post_messages,
            brief,
            topic=topic,
            angle=angle,
            pillar=pillar,
            platform=platform,
            n_images=n_images,
            assets=assets,
            instruction=instruction,
            avoid_titles=avoid_titles,
            banned_words=banned_words,
            workflow_instruction=workflow_instruction,
            rewrite_note=_rewrite_note(avoid),
        )
        return chat_json(cfg, model=cfg.model_draft, prompt=prompt, parse=parse)

    def check(fields: dict) -> CheckResult:
        return check_post(fields["title"], fields["body"], fields["hashtags"], platform=platform, banned_words=banned_words, risk=risk)

    fields, checked, usage, model_name = _checked(generate, check)
    return _post_draft(fields, checked, usage_with_units(usage, _UNITS_WRITE), model_name)


def rewrite_post(
    cfg: LlmConfig,
    brief: BrandBrief,
    *,
    title: str,
    body: str,
    hashtags: Sequence[str],
    instruction: str,
    platform: str = "xhs",
    banned_words: Sequence[str] = (),
    risk: RiskWords = RiskWords(),
) -> PostDraft:
    """按一句话的要求改写图文，返回改好的标题、正文、话题和封面字。配图不动，所以 image_prompts 为空。

    同样过 check_post，有 block 命中时只重写一次。
    """
    parse = partial(_parse_rewrite, title, hashtags)

    def generate(avoid: tuple[str, ...]) -> tuple[dict, Usage, str]:
        if cfg.fake:
            raw = fake_rewrite(title=title, body=body, hashtags=hashtags, instruction=instruction, avoid=avoid)
            return parse(raw), fake_usage(0, body + instruction, raw["body"]), "fake"
        prompt = partial(
            rewrite_messages,
            brief,
            title=title,
            body=body,
            hashtags=hashtags,
            instruction=instruction,
            platform=platform,
            banned_words=banned_words,
            rewrite_note=_rewrite_note(avoid),
        )
        return chat_json(cfg, model=cfg.model_draft, prompt=prompt, parse=parse)

    def check(fields: dict) -> CheckResult:
        return check_post(fields["title"], fields["body"], fields["hashtags"], platform=platform, banned_words=banned_words, risk=risk)

    fields, checked, usage, model_name = _checked(generate, check)
    return _post_draft(fields, checked, usage_with_units(usage, _UNITS_REWRITE), model_name)


def write_script(
    cfg: LlmConfig,
    brief: BrandBrief,
    *,
    topic: str,
    angle: str = "",
    mode: str,
    seconds: int,
    assets: Sequence[AssetNote] = (),
    instruction: str = "",
    platform: str = "douyin",
    banned_words: Sequence[str] = (),
    risk: RiskWords = RiskWords(),
    workflow_instruction: str = "",
) -> ScriptDraft:
    """写一条短视频的分镜脚本。

    mode="mix_cut" 用商家上传的素材剪：每个镜头的 asset_ref 取自 assets，没有可用的素材时直接抛 AiBadOutput，不调模型。
    mode="ai_video" 每个镜头给画面描述。镜头收敛到合法范围的规则见 _parse_script。
    生成后检查标题、发布文案和全部旁白、字幕，有 block 命中时只重写一次。
    """
    usable = _usable_assets(mode, assets)
    # 成片时长收在 10–60 秒之内
    seconds = max(_SECONDS_MIN, min(to_int(seconds) or _SECONDS_MIN, _SECONDS_MAX))
    parse = partial(_parse_script, mode, usable, seconds * 1000)

    def generate(avoid: tuple[str, ...]) -> tuple[dict, Usage, str]:
        if cfg.fake:
            raw = fake_script(
                brief,
                topic=topic,
                angle=angle,
                mode=mode,
                seconds=seconds,
                assets=usable,
                instruction=instruction,
                avoid=avoid,
            )
            return parse(raw), fake_usage(0, topic + angle + instruction, str(raw["shots"])), "fake"
        prompt = partial(
            script_messages,
            brief,
            topic=topic,
            angle=angle,
            mode=mode,
            seconds=seconds,
            assets=usable,
            instruction=instruction,
            platform=platform,
            banned_words=banned_words,
            workflow_instruction=workflow_instruction,
            rewrite_note=_rewrite_note(avoid),
        )
        return chat_json(cfg, model=cfg.model_draft, prompt=prompt, parse=parse)

    check = partial(_check_script, platform, banned_words, risk)
    fields, checked, usage, model_name = _checked(generate, check)
    return _script_draft(fields, checked, usage_with_units(usage, _UNITS_WRITE), model_name)


def revise_script(
    cfg: LlmConfig,
    brief: BrandBrief,
    *,
    script: ScriptDraft,
    instruction: str,
    mode: str,
    assets: Sequence[AssetNote] = (),
    banned_words: Sequence[str] = (),
    risk: RiskWords = RiskWords(),
) -> ScriptDraft:
    """按一句话的要求重剪脚本，返回修改后的完整脚本。

    镜头的收敛规则与 write_script 相同，只是没有目标时长（商家可能就是要改长短）：总时长超过 72 秒时才压回 60 秒。
    没有平台参数，文本检查只用传入的 banned_words 和 risk。
    """
    usable = _usable_assets(mode, assets)
    parse = partial(_parse_script, mode, usable, 0)

    def generate(avoid: tuple[str, ...]) -> tuple[dict, Usage, str]:
        if cfg.fake:
            raw = fake_revise(script, instruction=instruction, avoid=avoid)
            return parse(raw), fake_usage(0, instruction, str(raw["shots"])), "fake"
        prompt = partial(
            revise_messages,
            brief,
            script=script,
            instruction=instruction,
            mode=mode,
            assets=usable,
            banned_words=banned_words,
            rewrite_note=_rewrite_note(avoid),
        )
        return chat_json(cfg, model=cfg.model_draft, prompt=prompt, parse=parse)

    check = partial(_check_script, "", banned_words, risk)
    fields, checked, usage, model_name = _checked(generate, check)
    return _script_draft(fields, checked, usage_with_units(usage, _UNITS_REWRITE), model_name)


def describe_asset(cfg: LlmConfig, *, kind: str, name: str, frames: Sequence[bytes]) -> tuple[dict, Usage]:
    """看图给素材写说明：返回 {description, tags}，一句不超过 60 字的描述和 3–8 个标签。

    视频传抽出来的几帧。没有配置看图模型时抛 AiUnavailable，由调用方按文件名给标签。
    """
    if cfg.fake:
        note = _parse_asset_note(fake_asset_note(kind, name, list(frames)))
        return note, fake_usage(_UNITS_TAG, name or "", note["description"])
    # 停用优先于未配置，与其他函数的提示一致
    if not cfg.enabled:
        raise AiUnavailable(MSG_DISABLED)
    if not (cfg.model_vision or "").strip():
        raise AiUnavailable(MSG_NO_VISION)
    images = [bytes(frame) for frame in frames if isinstance(frame, (bytes, bytearray)) and 0 < len(frame) <= _MAX_FRAME_BYTES]
    if not images:
        raise AiBadOutput(MSG_NO_FRAMES)
    prompt = partial(asset_messages, kind, name, images[:_MAX_FRAMES])
    note, usage, _ = chat_json(cfg, model=cfg.model_vision, prompt=prompt, parse=_parse_asset_note)
    return note, usage_with_units(usage, _UNITS_TAG)


# ---------- 生成、检查、重写一次 ----------


def _checked(
    generate: Callable[[tuple[str, ...]], tuple[dict, Usage, str]],
    check: Callable[[dict], CheckResult],
) -> tuple[dict, CheckResult, Usage, str]:
    """生成后做文本检查；有 block 命中时把命中的片段交给生成方、只重写一次，重写后仍有命中照常返回。"""
    usage_total = Usage()
    avoid: tuple[str, ...] = ()
    while True:
        fields, usage, model_name = generate(avoid)
        usage_total = add_usage(usage_total, usage)
        checked = check(fields)
        # 写进重写说明的片段截短：它来自模型上一版的输出，不让一长串内容借这个口子进到数据块之外
        block_words = tuple(hit.word[:40] for hit in checked.hits if hit.level == "block")[:8]
        if block_words and not avoid:
            avoid = block_words
            continue
        return fields, checked, usage_total, model_name


def _rewrite_note(avoid: Sequence[str]) -> str:
    if not avoid:
        return ""
    return "上一版出现了不能出现的内容，请避开：" + "、".join(avoid) + "。"


def _check_script(platform: str, banned_words: Sequence[str], risk: RiskWords, fields: dict) -> CheckResult:
    # 脚本要检查标题、发布文案，以及全部旁白和字幕
    spoken: list[str] = []
    for shot in fields["shots"]:
        spoken.append(shot.narration)
        spoken.append(shot.caption)
    return check_script_texts(
        fields["title"],
        fields["body"],
        fields["hashtags"],
        spoken,
        platform=platform,
        banned_words=banned_words,
        risk=risk,
    )


def _post_draft(fields: dict, checked: CheckResult, usage: Usage, model_name: str) -> PostDraft:
    return PostDraft(
        title=fields["title"],
        body=fields["body"],
        hashtags=fields["hashtags"],
        cover_text=fields["cover_text"],
        image_prompts=fields["image_prompts"],
        check=checked,
        usage=usage,
        model=model_name,
    )


def _script_draft(fields: dict, checked: CheckResult, usage: Usage, model_name: str) -> ScriptDraft:
    return ScriptDraft(
        title=fields["title"],
        body=fields["body"],
        hashtags=fields["hashtags"],
        cover_text=fields["cover_text"],
        shots=fields["shots"],
        check=checked,
        usage=usage,
        model=model_name,
    )


# ---------- 图文的校验与收敛 ----------


def _parse_post(n_images: int, value: Any) -> dict:
    """校验并收敛模型写的图文。

    标题截到 20 字，正文超过 800 字截到最近的句末，话题去掉 # 号、去重、最多 8 个，封面字截到 14 字（没给用标题），
    配图描述多了裁掉、少了用已有的换个角度补齐到 n_images 条。
    标题为空、正文不足 80 字、话题不到 2 个、配图描述不到要求的一半，按结构不对处理。
    """
    if not isinstance(value, dict):
        raise AiBadOutput(MSG_BAD_STRUCTURE)
    title = _title(value.get("title"))
    body = fit_paragraphs(clean_text(value.get("body")), _POST_BODY_MAX)
    hashtags = _hashtags(value.get("hashtags"))
    prompts = _image_prompts(value.get("image_prompts"), n_images)
    if not title or _text_len(body) < _POST_BODY_MIN:
        raise AiBadOutput(MSG_BAD_STRUCTURE)
    if not enough(len(hashtags), _TAGS_MIN) or not enough(len(prompts), n_images):
        raise AiBadOutput(MSG_BAD_STRUCTURE)
    return {
        "title": title,
        "body": body,
        "hashtags": hashtags,
        "cover_text": _cover_text(value.get("cover_text"), title),
        "image_prompts": _pad_prompts(prompts, n_images),
    }


def _parse_rewrite(old_title: str, old_tags: Sequence[str], value: Any) -> dict:
    """校验并收敛改写后的图文。模型没返回标题或话题时沿用原来的；正文几乎没写（不足 20 字）按结构不对处理。"""
    if not isinstance(value, dict):
        raise AiBadOutput(MSG_BAD_STRUCTURE)
    title = _title(value.get("title")) or _title(old_title)
    body = fit_paragraphs(clean_text(value.get("body")), _REWRITE_BODY_MAX)
    if not title or _text_len(body) < _REWRITE_BODY_MIN:
        raise AiBadOutput(MSG_BAD_STRUCTURE)
    return {
        "title": title,
        "body": body,
        "hashtags": _hashtags(value.get("hashtags")) or _hashtags(list(old_tags)),
        "cover_text": _cover_text(value.get("cover_text"), title),
        "image_prompts": (),
    }


def _title(value: Any) -> str:
    return fit_plain(one_line(value).lstrip("#＃ "), _TITLE_MAX)


def _cover_text(value: Any, title: str) -> str:
    return fit_plain(one_line(value) or title, _COVER_MAX)


def _text_len(text: str) -> int:
    """正文的字数：不算空白。"""
    return sum(1 for char in text if not char.isspace())


def _hashtags(raw: Any) -> tuple:
    """话题：去掉 # 号和里面的空白，去重，每个最长 20 字，最多 8 个。模型给了一整串时按 # 和空白拆开。"""
    if isinstance(raw, str):
        raw = raw.replace("＃", "#").replace("#", " ").split()
    if not isinstance(raw, (list, tuple)):
        return ()
    tags: list[str] = []
    for item in raw:
        if not isinstance(item, str):
            continue
        tag = "".join(item.replace("＃", "").replace("#", "").split())[:_TAG_MAX]
        if tag and tag not in tags:
            tags.append(tag)
        if len(tags) >= _TAGS_MAX:
            break
    return tuple(tags)


def _image_prompts(raw: Any, n_images: int) -> list[str]:
    """配图描述：只留非空的字符串，每条最长 200 字，最多 n_images 条；没提不出现文字的，补上固定的限制。"""
    if n_images <= 0:
        return []
    prompts: list[str] = []
    if not isinstance(raw, (list, tuple)):
        return prompts
    for item in raw:
        text = one_line(item)
        if not text:
            continue
        if "文字" not in text:
            text = f"{text.rstrip('，。,. ')}，{_IMAGE_SAFE}"
        prompts.append(clip(text, _IMAGE_PROMPT_MAX))
        if len(prompts) >= n_images:
            break
    return prompts


def _pad_prompts(prompts: list[str], n_images: int) -> tuple:
    """配图描述不够 n_images 条时，轮流拿已有的换个拍摄角度补上。"""
    padded = list(prompts)
    angles = ("换一个拍摄角度", "拉远一些拍全景", "靠近一些拍细节")
    index = 0
    while len(padded) < n_images and prompts:
        base = prompts[index % len(prompts)]
        padded.append(clip(f"{angles[index % len(angles)]}：{base}", _IMAGE_PROMPT_MAX))
        index += 1
    return tuple(padded)


# ---------- 脚本的校验与收敛 ----------


def _usable_assets(mode: str, assets: Sequence[AssetNote]) -> list[AssetNote]:
    """混剪能用的素材：有编号的图片，以及时长够截出一个最短镜头（2 秒）的视频。没有可用的直接报错，不调模型。"""
    if mode not in _SCRIPT_MODES:
        raise AiBadOutput(MSG_BAD_MODE)
    if mode != "mix_cut":
        return []
    usable = []
    for asset in assets:
        if not str(asset.ref or "").strip():
            continue
        if asset.kind == "image" or (asset.kind == "video" and to_int(asset.duration_ms) >= _SHOT_MIN_MS):
            usable.append(asset)
    if not usable:
        raise AiBadOutput(MSG_NO_ASSETS)
    return usable


def _parse_script(mode: str, usable: list[AssetNote], target_ms: int, value: Any) -> dict:
    """校验并收敛模型写的脚本，镜头收到合法范围里（契约第 16 节）。

    - 混剪：asset_ref 不在可用素材里的镜头丢弃；图片素材 start_ms 记 0；视频素材截取的范围超出素材时长的截到素材时长。
      AI 视频：没有画面描述的镜头丢弃。
    - 每个镜头 2000–8000 毫秒；字幕截到 18 字。
    - 有目标时长（write_script）：总时长与它相差超过 20% 时按比例缩放各镜头；镜头多到每个压到 2 秒仍超出时，从倒数第二个起往前丢。
      没有目标时长（revise_script）：总时长超过 72 秒时压回 60 秒。
    - 旁白按每秒 4 个字：时长不够先在镜头自己的上限内延长，仍放不下的截到放得下的最近一处停顿。
    - 镜头为空按结构不对处理；AI 视频的总时长不到目标的一半也算（素材不受限，是模型没写够）。
    """
    if not isinstance(value, dict) or not isinstance(value.get("shots"), list):
        raise AiBadOutput(MSG_BAD_STRUCTURE)
    title = _title(value.get("title"))
    shots = _clean_shots(mode, {str(asset.ref).strip(): asset for asset in usable}, value["shots"])
    if not title or not shots:
        raise AiBadOutput(MSG_BAD_STRUCTURE)
    _stretch_for_narration(shots)
    if target_ms:
        _fit_total(shots, target_ms)
        if mode == "ai_video" and sum(shot["duration_ms"] for shot in shots) * 2 < target_ms:
            raise AiBadOutput(MSG_BAD_STRUCTURE)
    elif sum(shot["duration_ms"] for shot in shots) > _SECONDS_MAX * 1000 * (1 + _TOTAL_TOLERANCE):
        _fit_total(shots, _SECONDS_MAX * 1000)
    for shot in shots:
        shot["narration"] = _fit_narration(shot["narration"], shot["duration_ms"])
    body = clip(clean_text(value.get("body")), _SCRIPT_BODY_MAX)
    if not body:
        # 模型没写发布文案：用旁白连起来顶上
        body = clip("".join(shot["narration"] for shot in shots), 300) or title
    return {
        "title": title,
        "body": body,
        "hashtags": _hashtags(value.get("hashtags")),
        "cover_text": _cover_text(value.get("cover_text"), title),
        "shots": tuple(
            Shot(
                source=shot["source"],
                asset_ref=shot["asset_ref"],
                prompt=shot["prompt"],
                start_ms=shot["start_ms"],
                duration_ms=shot["duration_ms"],
                caption=shot["caption"],
                narration=shot["narration"],
            )
            for shot in shots
        ),
    }


def _clean_shots(mode: str, assets: dict[str, AssetNote], raw: list) -> list[dict]:
    """逐个镜头校验。每个镜头另外记下 cap：这个镜头最长能有多长（8 秒，视频素材还受剩余时长限制）。"""
    shots: list[dict] = []
    for item in raw[:_MAX_SHOTS]:
        if not isinstance(item, dict):
            continue
        start = to_int(item.get("start_ms"))
        duration = to_int(item.get("duration_ms"))
        # 模型偶尔把毫秒写成秒：60 以内的数不可能是毫秒数，按秒换算
        if 0 < duration <= 60:
            duration *= 1000
            start *= 1000
        shot = {
            "source": "ai",
            "asset_ref": "",
            "prompt": "",
            "start_ms": 0,
            "cap": _SHOT_MAX_MS,
            "caption": fit_plain(one_line(item.get("caption")), _CAPTION_MAX),
            "narration": clip(one_line(item.get("narration")), 200),
        }
        if mode == "mix_cut":
            asset = assets.get(_ref_key(item.get("asset_ref")))
            # 不在传入素材里的镜头丢弃
            if asset is None:
                continue
            shot["source"] = "asset"
            shot["asset_ref"] = asset.ref
            if asset.kind == "video":
                length = to_int(asset.duration_ms)
                # 起点最晚也要给这个镜头留出 2 秒；从起点到素材结尾就是这个镜头能用的最长时长
                shot["start_ms"] = max(0, min(start, length - _SHOT_MIN_MS))
                shot["cap"] = min(_SHOT_MAX_MS, length - shot["start_ms"])
        else:
            shot["prompt"] = clip(one_line(item.get("prompt")), _SHOT_PROMPT_MAX)
            if not shot["prompt"]:
                continue
        shot["duration_ms"] = max(_SHOT_MIN_MS, min(duration, shot["cap"]))
        shots.append(shot)
    return shots


def _ref_key(ref: Any) -> str:
    # 模型可能把数字样子的编号写成数字，统一成去掉首尾空白的字符串再比对
    if isinstance(ref, bool) or not isinstance(ref, (str, int)):
        return ""
    return str(ref).strip()


def _stretch_for_narration(shots: list[dict]) -> None:
    """旁白念不完的镜头，先在它自己的上限内延长。"""
    for shot in shots:
        needed = math.ceil(_spoken_len(shot["narration"]) / _CHARS_PER_SECOND) * 1000
        if needed > shot["duration_ms"]:
            shot["duration_ms"] = min(needed, shot["cap"])


def _fit_total(shots: list[dict], target_ms: int) -> None:
    """把镜头的总时长调到 target_ms 附近（相差在 20% 以内就不动）。"""
    if abs(sum(shot["duration_ms"] for shot in shots) - target_ms) <= target_ms * _TOTAL_TOLERANCE:
        return
    # 镜头太多：每个都压到 2 秒还是超出，从倒数第二个起往前丢，保住开头的钩子和结尾
    while len(shots) > 2 and len(shots) * _SHOT_MIN_MS > target_ms * (1 + _TOTAL_TOLERANCE):
        del shots[-2]
    # 按比例缩放，再收回每个镜头自己的范围；收回之后还有差距，就在还没到边界的镜头之间再按比例分一次
    for _ in range(6):
        diff = target_ms - sum(shot["duration_ms"] for shot in shots)
        if abs(diff) < 100:
            break
        if diff > 0:
            free = [shot for shot in shots if shot["duration_ms"] < shot["cap"]]
        else:
            free = [shot for shot in shots if shot["duration_ms"] > _SHOT_MIN_MS]
        if not free:
            break
        free_total = sum(shot["duration_ms"] for shot in free)
        for shot in free:
            scaled = shot["duration_ms"] + diff * shot["duration_ms"] / free_total
            shot["duration_ms"] = max(_SHOT_MIN_MS, min(int(round(scaled / 100.0)) * 100, shot["cap"]))


def _spoken_len(text: str) -> int:
    """旁白念出来有几个字：只数字母、数字和汉字，标点和空白不算。"""
    return sum(1 for char in text if char.isalnum())


def _fit_narration(text: str, duration_ms: int) -> str:
    """旁白按每秒 4 个字控制：放不下时截到放得下的最近一处停顿，没有合适的停顿就直接截。"""
    capacity = duration_ms * _CHARS_PER_SECOND // 1000
    if _spoken_len(text) <= capacity:
        return text
    count = 0
    end = 0
    for index, char in enumerate(text):
        if char.isalnum():
            count += 1
            if count > capacity:
                break
        end = index + 1
    head = text[:end]
    # 停顿要落在后半段，不然截掉的太多
    pause = max(head.rfind(mark) for mark in _NARRATION_BREAKS)
    if pause > 0 and _spoken_len(head[:pause]) * 2 >= capacity:
        head = head[:pause]
    return head.rstrip(_NARRATION_BREAKS)


# ---------- 素材描述的校验 ----------


def _parse_asset_note(value: Any) -> dict:
    """校验并收敛素材说明：描述截到 60 字；标签每个最长 12 字、去重、最多 8 个。描述为空或标签不到 2 个按结构不对处理。"""
    if not isinstance(value, dict):
        raise AiBadOutput(MSG_BAD_STRUCTURE)
    description = fit_plain(one_line(value.get("description")), _ASSET_DESC_MAX)
    tags: list[str] = []
    raw_tags = value.get("tags") if isinstance(value.get("tags"), (list, tuple)) else []
    for item in raw_tags:
        tag = "".join(one_line(item).replace("#", "").split())[:_ASSET_TAG_MAX]
        if tag and tag not in tags:
            tags.append(tag)
        if len(tags) >= _TAGS_MAX:
            break
    if not description or not enough(len(tags), _TAGS_MIN):
        raise AiBadOutput(MSG_BAD_STRUCTURE)
    return {"description": description, "tags": tags}
