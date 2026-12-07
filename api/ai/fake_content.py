"""假实现：图文、改写、视频脚本、重剪、素材描述（LLM_FAKE=1 或 fake=True 时用，不发网络请求）。

规则都是确定性的：同样的输入得到同样的输出，不同的输入结果不同。每个函数返回的结构与真实模型的输出相同，
由 content.py 里同一套校验、收敛和文本检查来处理。avoid 是上一版里被文本检查拦下的片段，重写时把它们去掉。
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Sequence

from .common import clip, fit_plain, keyword, one_line, stable_index, text_key
from .types import AssetNote, BrandBrief, ScriptDraft

_IMAGE_SCENES = (
    "{o}的整体展示，放在干净的木质桌面上，自然光从侧面照进来，背景简洁",
    "{o}的细节特写，能看清材质和做工，浅色背景，光线柔和",
    "{a}使用{o}的场景，只拍到手部和背影，生活化的环境，暖色调",
    "{i}的工作环境一角，物品摆放整齐，清晨的光线，画面安静",
    "{o}和日常用品摆在一起的俯拍画面，颜色搭配协调，留出一些空白",
)
_IMAGE_ANGLES = ("平视角度", "四十五度俯拍", "近距离拍摄", "稍远一点的全景")
_IMAGE_SAFE = "画面里没有文字和标志，不出现人物正脸"

_SHOT_SCENES = (
    "{o}的近景，放在自然光下的桌面上，镜头缓慢推近，背景虚化",
    "一双手正在整理{o}，动作从容，侧面的暖光，镜头固定",
    "{i}的环境全景，物品摆放整齐，镜头从左向右平移",
    "{o}的细节特写，能看清质感，光线柔和，镜头缓慢拉远",
    "{a}的背影走进画面，停在{o}前面，日常的生活场景",
)
_MIDDLE_LINES = (
    "先想清楚是给谁用的",
    "再看平时在什么场合用",
    "预算不用一步到位",
    "把细节做好比说得好听重要",
    "拿不准就先小范围试试",
    "用上一两周再做决定",
    "合适的东西经得起比较",
    "别被花哨的说法带着走",
    "多问一句不吃亏",
    "看得见过程才放心",
)
_HOOKS = (
    "{s}，很多人一开始就做错了",
    "{s}，其实没那么复杂",
    "关于{s}，先看完这一条",
)
_CLOSING = "你现在卡在哪一步，评论区说说"

_SHORTEN_WORDS = ("短", "精简", "简洁", "压缩", "紧凑", "快一点")
_LENGTHEN_WORDS = ("长一点", "详细", "展开", "多写", "慢一点", "舒缓")
_LIVELY_WORDS = ("活泼", "轻松", "俏皮", "有趣", "口语")
_FORMAL_WORDS = ("正式", "专业", "严谨", "稳重")
_ADD_RE = re.compile(r"(?:加上|加入|补充|提到|提一下|强调|突出)(?:一下)?\s*([^，。,.！？!?；;]{1,40})")
_SECONDS_RE = re.compile(r"(\d{1,3})\s*秒")
_DROP_SHOT_RE = re.compile(r"(?:去掉|删掉|删除|不要)第\s*(\d{1,2})\s*个?镜头")


# ---------- 图文 ----------


def fake_post(
    brief: BrandBrief,
    *,
    topic: str,
    angle: str,
    pillar: str,
    n_images: int,
    assets: Sequence[AssetNote],
    instruction: str,
    avoid_titles: Sequence[str],
    avoid: Sequence[str],
) -> dict:
    """由选题、定位和素材说明拼出一篇图文：正文分段、不少于 300 字，选题不同内容就不同。"""
    subject = keyword(topic, 30) or "这件事"
    industry = keyword(brief.industry, 12, "我们这一行")
    offering = keyword(brief.offering, 12, "我们的产品")
    audience = keyword(brief.audience, 14, "来咨询的客人")
    openers = (
        f"今天想聊的是「{subject}」。这是上周一位客人当面问我的，类似的问题我听过不下几十遍，干脆写下来，一次说清楚。",
        f"前几天整理聊天记录，发现「{subject}」是被问得很多的一件事。趁今天有空，把我的做法完整写一遍。",
        f"做{industry}这些年，关于「{subject}」，我自己也踩过坑。今天不讲大道理，只说亲身试过、确实有用的办法。",
    )
    focus = "这篇只讲三件事，都是平时被反复问到的。"
    if one_line(angle):
        focus = f"这篇想说的重点是：{clip(one_line(angle), 80).rstrip('。.!！；; ')}。"
    points = clip(one_line(brief.selling_points), 60)
    practice = f"我们一直在意的是这几点：{points}。" if points else "我们的做法很简单：把过程讲明白，把细节做到位，不夸大，也不藏着。"
    paragraphs = [
        openers[stable_index(topic + angle + pillar + brief.industry + brief.offering, len(openers))],
        f"先交代一下背景。我们做的是{industry}，平时打交道的主要是{audience}。{focus}",
        "先说需求。很多人一上来就问价格，其实更该先想清楚三件事：给谁用，在什么场合用，打算用多久。"
        "这三件事想明白了，后面的选择会简单很多，也不容易被各种说法带着走。",
        f"再说{offering}本身。{practice}有位老客户跟我说过，让她放心的不是介绍得多好听，而是每一步都看得见、问什么都有人答。",
        "还有一点容易被忽略：别急着做决定。可以先小范围试一试，用上一两周，看看是不是真的适合自己，"
        "再考虑要不要长期用。合适的东西，经得起慢慢比较。",
    ]
    described = [clip(one_line(asset.description), 40) for asset in assets if one_line(asset.description)]
    if described:
        paragraphs.append(f"这次配的图是平时随手拍的：{'；'.join(described[:3])}。没有摆拍，实际就是这个样子。")
    if one_line(instruction):
        paragraphs.append(f"另外补充一句：{clip(one_line(instruction), 80).rstrip('。.!！')}。")
    paragraphs.append(f"关于「{subject}」，你现在卡在哪一步？在评论区说说你的情况，我看到都会回。")
    return _without(
        {
            "title": _fake_title(topic, avoid_titles),
            "body": "\n\n".join(paragraphs),
            "hashtags": _fake_tags(brief, pillar),
            "cover_text": keyword(topic, 14, "一次说清楚"),
            "image_prompts": _fake_image_prompts(n_images, offering, audience, industry),
        },
        avoid,
    )


def _fake_title(topic: str, avoid_titles: Sequence[str]) -> str:
    """标题就用选题本身（超长截到 20 字）；与已有的标题撞了就换一种说法。"""
    base = one_line(topic) or "一次说清楚"
    taken = {text_key(title) for title in avoid_titles}
    candidates = [base, f"{base[:13]}，我的做法", f"{base[:12]}，说点实在的", f"聊聊{base[:16]}", f"再说一次：{base[:14]}"]
    for candidate in candidates:
        title = fit_plain(candidate, 20)
        if text_key(title) not in taken:
            return title
    return fit_plain(candidates[0], 20)


def _fake_tags(brief: BrandBrief, pillar: str) -> list[str]:
    tags: list[str] = []
    for candidate in (keyword(brief.industry, 10, ""), keyword(brief.offering, 10, ""), keyword(pillar, 10, ""), "经验分享", "真实记录", "避坑"):
        if candidate and candidate not in tags:
            tags.append(candidate)
    return tags[:6]


def _fake_image_prompts(n_images: int, offering: str, audience: str, industry: str) -> list[str]:
    prompts = []
    for index in range(max(0, n_images)):
        scene = _IMAGE_SCENES[index % len(_IMAGE_SCENES)].format(o=offering, a=audience, i=industry)
        angle = _IMAGE_ANGLES[(index // len(_IMAGE_SCENES) + index) % len(_IMAGE_ANGLES)]
        prompts.append(f"{scene}，{angle}，{_IMAGE_SAFE}")
    return prompts


def fake_rewrite(*, title: str, body: str, hashtags: Sequence[str], instruction: str, avoid: Sequence[str]) -> dict:
    """按一句话的要求改写：认得「短一点」「详细一点」「活泼 / 正式一点」「加上 X」「改标题」，认不出的换个开头。"""
    wish = one_line(instruction)
    paragraphs = [part.strip() for part in (body or "").split("\n\n") if part.strip()]
    new_title = one_line(title)
    changed = False
    if any(word in wish for word in _SHORTEN_WORDS):
        # 精简：留开头、中间挑一段、结尾
        if len(paragraphs) > 3:
            paragraphs = [paragraphs[0], paragraphs[len(paragraphs) // 2], paragraphs[-1]]
            changed = True
    elif any(word in wish for word in _LENGTHEN_WORDS):
        paragraphs.insert(max(1, len(paragraphs) - 1), "多说一个细节：同样的东西，用的人不一样、场合不一样，感受会差很多。所以别只看别人怎么说，拿到手自己试几天，心里才有数。")
        changed = True
    if any(word in wish for word in _LIVELY_WORDS):
        paragraphs.insert(0, "先说句实在话，这件事我也是踩过坑才弄明白的。")
        paragraphs.append("你们有没有类似的经历？说出来一起聊聊。")
        changed = True
    elif any(word in wish for word in _FORMAL_WORDS):
        paragraphs.insert(0, "先说结论，再讲理由。")
        changed = True
    added = _ADD_RE.search(wish)
    if added is not None:
        paragraphs.insert(max(1, len(paragraphs) - 1), f"另外想特别说一下{added.group(1).strip()}，这也是不少人来问的一点。")
        changed = True
    if "标题" in wish:
        new_title = fit_plain(f"{new_title[:13]}，说点实在的", 20)
        changed = True
    if not changed:
        paragraphs.insert(0, f"换个说法再聊一次。这次按「{clip(wish, 30) or '新的想法'}」的思路重新理了一遍。")
    return _without(
        {
            "title": new_title,
            "body": "\n\n".join(paragraphs),
            "hashtags": list(hashtags),
            "cover_text": fit_plain(new_title, 14),
        },
        avoid,
    )


# ---------- 视频脚本 ----------


def fake_script(
    brief: BrandBrief,
    *,
    topic: str,
    angle: str,
    mode: str,
    seconds: int,
    assets: Sequence[AssetNote],
    instruction: str,
    avoid: Sequence[str],
) -> dict:
    """由选题和定位拼出一条分镜脚本：大约每 5 秒一个镜头，第一个镜头是钩子，最后一个镜头收尾。"""
    industry = keyword(brief.industry, 8, "这一行")
    offering = keyword(brief.offering, 6, "产品")
    audience = keyword(brief.audience, 6, "客人")
    # 钩子要在几秒里念完：选题短就直接用选题，太长就用主打的东西代替
    subject = keyword(topic, 8, "") or keyword(brief.offering, 8, "") or "这件事"
    count = max(2, min(12, round(seconds / 5)))
    duration = max(2000, min(8000, int(seconds * 1000 / count) // 100 * 100))
    seed = topic + angle + brief.industry + brief.offering + one_line(instruction)
    lines = [_HOOKS[stable_index(seed, len(_HOOKS))].format(s=subject)]
    offset = stable_index(seed + "lines", len(_MIDDLE_LINES))
    for index in range(count - 2):
        lines.append(_MIDDLE_LINES[(offset + index) % len(_MIDDLE_LINES)])
    lines.append(_CLOSING)
    shots = []
    used: dict[str, int] = {}
    for index, line in enumerate(lines):
        shot = {"asset_ref": "", "prompt": "", "start_ms": 0, "duration_ms": duration, "caption": _caption(line), "narration": line}
        if mode == "mix_cut" and assets:
            asset = assets[index % len(assets)]
            shot["asset_ref"] = asset.ref
            # 同一段视频再用时接着上一次截的位置往后截，放不下了从头来
            start = used.get(asset.ref, 0)
            if asset.kind != "video" or start + duration > asset.duration_ms:
                start = 0
            shot["start_ms"] = start
            used[asset.ref] = start + duration
        else:
            scene = _SHOT_SCENES[index % len(_SHOT_SCENES)].format(o=offering, a=audience, i=industry)
            shot["prompt"] = f"{scene}，{_IMAGE_SAFE}"
        shots.append(shot)
    extra = f"这条按「{clip(one_line(instruction), 30)}」的要求做的。" if one_line(instruction) else ""
    headline = keyword(topic, 30) or "这件事"
    return _without(
        {
            "title": fit_plain(one_line(topic) or "一条视频说清楚", 20),
            "body": f"「{headline}」，用一条视频说清楚。我们做{industry}，平时被问到的问题都会整理出来慢慢讲。{extra}有想了解的，在评论区留言。",
            "hashtags": _fake_tags(brief, "短视频"),
            "cover_text": keyword(topic, 14, "一次说清楚"),
            "shots": shots,
        },
        avoid,
    )


def fake_revise(script: ScriptDraft, *, instruction: str, avoid: Sequence[str]) -> dict:
    """按一句话的要求重剪：认得「N 秒」「短一点 / 长一点」「去掉第 N 个镜头」「换开头」「不要字幕」，认不出的换一个钩子。"""
    wish = one_line(instruction)
    shots = [
        {
            "asset_ref": shot.asset_ref,
            "prompt": shot.prompt,
            "start_ms": shot.start_ms,
            "duration_ms": shot.duration_ms,
            "caption": shot.caption,
            "narration": shot.narration,
        }
        for shot in script.shots
    ]
    total = sum(shot["duration_ms"] for shot in shots)
    changed = False
    dropped = _DROP_SHOT_RE.search(wish)
    if dropped is not None and 1 <= int(dropped.group(1)) <= len(shots) and len(shots) > 1:
        del shots[int(dropped.group(1)) - 1]
        changed = True
    target = 0
    asked = _SECONDS_RE.search(wish)
    if asked is not None:
        target = int(asked.group(1)) * 1000
    elif any(word in wish for word in _SHORTEN_WORDS):
        target = int(total * 0.7)
    elif any(word in wish for word in _LENGTHEN_WORDS):
        target = int(total * 1.3)
    if target and shots:
        shots = _retime(shots, target)
        changed = True
    if shots and any(word in wish for word in ("开头", "钩子", "前三秒", "前 3 秒")):
        shots[0]["narration"] = "先别划走，这件事和你有关"
        shots[0]["caption"] = "先别划走"
        changed = True
    if "字幕" in wish and any(word in wish for word in ("去掉", "不要", "删掉", "关掉")):
        for shot in shots:
            shot["caption"] = ""
        changed = True
    if not changed and shots:
        shots[0]["narration"] = "换个角度，再说一次这件事"
        shots[0]["caption"] = "换个角度再说一次"
    return _without(
        {
            "title": script.title,
            "body": script.body,
            "hashtags": list(script.hashtags),
            "cover_text": script.cover_text,
            "shots": shots,
        },
        avoid,
    )


def _retime(shots: list[dict], target_ms: int) -> list[dict]:
    """把总时长调到 target_ms 附近：镜头太多就留开头、结尾和均匀挑出的中间几个，再平分时长。"""
    count = max(1, min(len(shots), round(target_ms / 4000)))
    if count >= 2 and count < len(shots):
        step = (len(shots) - 1) / (count - 1)
        shots = [shots[round(index * step)] for index in range(count)]
    elif count == 1:
        shots = shots[:1]
    each = max(2000, min(8000, int(target_ms / len(shots)) // 100 * 100))
    for shot in shots:
        shot["duration_ms"] = each
    return shots


def _caption(line: str) -> str:
    return fit_plain(line.replace("，", " "), 18)


# ---------- 素材描述 ----------


def fake_asset_note(kind: str, name: str, frames: Sequence[bytes]) -> dict:
    """看不了图，只能按文件名和画面数据的摘要给出确定性的说明和标签。"""
    stem = re.sub(r"\.[A-Za-z0-9]{1,5}$", "", one_line(name))
    words = [word for word in re.split(r"[\s_\-.,，、()（）\[\]]+", stem) if word and not word.isdigit()]
    label = {"video": "视频片段", "audio": "音频"}.get(kind, "图片")
    digest = hashlib.sha256(b"".join(bytes(frame[:64]) for frame in frames) + kind.encode("utf-8")).hexdigest()
    tone = ("暖色调", "冷色调", "明亮", "柔和")[int(digest[:4], 16) % 4]
    subject = clip("".join(words), 30) or "未命名"
    tags: list[str] = []
    for candidate in [*(word[:8] for word in words[:4]), label, tone, "上传素材"]:
        if candidate and candidate not in tags:
            tags.append(candidate)
    return {"description": f"{label}「{subject}」，{tone}，可以用作内容配图或镜头素材", "tags": tags}


# ---------- 公用 ----------


def _without(value: dict, avoid: Sequence[str]) -> dict:
    """重写：把上一版里被拦下的片段从各段文字里去掉。avoid 为空时原样返回。"""
    words = [word for word in avoid if word]
    if not words:
        return value
    return {key: _strip_words(item, words) for key, item in value.items()}


def _strip_words(item: object, words: Sequence[str]) -> object:
    if isinstance(item, str):
        for word in words:
            item = item.replace(word, "")
        return item
    if isinstance(item, list):
        return [_strip_words(part, words) for part in item]
    if isinstance(item, dict):
        return {key: _strip_words(part, words) for key, part in item.items()}
    return item
