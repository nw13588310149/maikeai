"""按这一次的情况挑 skill 包里的内容：判断场景和目标模型，装出系统提示，或者不调模型直接拼一条提示词。

三种用法：
- `system_prompt(plan)`：给起草模型当系统提示，让它按 skill 把商家的一句话编成提示词（生成工作台的「帮我写好」）。
- `compose(plan, subject)`：不调模型，按 skill 的结构把一段画面描述补成可以提交的提示词（内容流水线出图、出镜头，以及联调时的假实现）。
- `inline_rules(kind, scene)`：一小段写法要求，嵌进写图文、写分镜脚本的提示词里，让写稿时顺手写出合格的画面描述。

场景靠关键词判断，只在自己的几段固定文字里做选择；商家写的内容不会被拼进系统提示。
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass

from .loader import SCENES, load_pack

MODES: dict[str, tuple[str, ...]] = {"image": ("t2i", "i2i"), "video": ("t2v", "i2v", "frames")}
ROLES: dict[str, tuple[str, ...]] = {"image": ("cover", "inner"), "video": ("shot",)}
# Seedream 的官方建议是中文不超过 300 字；视频按时长给上限（越短越要写得少，写多了模型会把动作挤在一起），时长没给时按 10 秒算
IMAGE_LIMIT = 300
SHOT_LIMIT = 500
_VIDEO_LIMITS = ((5, 400), (10, 600))
_VIDEO_LIMIT_MAX = 800
_SHOT_RANGES = ((5, "1-2"), (10, "2-3"), (15, "3-4"))
_SHOT_RANGE_MAX = "4-6"
_SHOT_WORDS = {"2-3": "两到三", "3-4": "三到四", "4-6": "四到六"}
_NO_SCENE_MODES = ("i2i", "frames")

# 判断场景用的词。原话里出现一次算 3 分，行业和主营里出现一次算 1 分；分数一样时按 SCENES 的先后
_SCENE_WORDS: dict[str, tuple[str, ...]] = {
    "food": (
        "餐饮", "餐厅", "饭店", "餐馆", "小吃", "火锅", "烧烤", "烤肉", "烘焙", "面包", "蛋糕", "甜品", "甜点", "可颂", "欧包", "吐司",
        "饼干", "奶茶", "茶饮", "咖啡", "拿铁", "手冲", "饮品", "果汁", "早餐", "午餐", "晚餐", "夜宵", "外卖", "炒菜", "招牌菜", "新菜",
        "菜品", "一桌菜", "面条", "拉面", "米饭", "盖饭", "饺子", "馄饨", "包子", "汉堡", "披萨", "寿司", "牛排", "炸鸡", "串串", "麻辣烫",
        "卤味", "海鲜", "小龙虾", "汤底", "出炉", "现烤", "现做", "肉桂卷", "酒吧", "精酿", "鸡尾酒", "冰淇淋", "水果", "零食", "美食",
        "料理", "食材", "糖水", "粥", "煲", "卤", "烤鸭", "牛肉", "鸡肉", "豆浆", "油条", "月饼", "粽子", "泡芙", "贝果", "奶油",
    ),
    "service": (
        "美甲", "美睫", "美容", "美发", "理发", "发型", "染发", "烫发", "皮肤管理", "纹绣", "按摩", "推拿", "足疗", "养生馆", "健身",
        "瑜伽", "普拉提", "私教", "培训", "课程", "上课", "教室", "辅导", "编程", "早教", "画室", "舞蹈", "琴行", "家政", "保洁", "维修",
        "洗车", "贴膜", "搬家", "写真", "宠物洗护", "宠物美容", "洗衣", "干洗", "托管", "家教", "月嫂", "开锁", "疏通", "驾校", "补习",
    ),
    "people": (
        "穿搭", "上身", "试穿", "模特", "女装", "男装", "童装", "连衣裙", "外套", "大衣", "卫衣", "衬衫", "牛仔裤", "半身裙", "汉服",
        "旗袍", "毛衣", "羽绒服", "西装", "服装", "服饰", "口播", "出镜", "买手店",
    ),
    "store": (
        "门店", "店面", "门头", "店里", "店内", "进店", "探店", "吧台", "包间", "橱窗", "开业", "新店", "民宿", "客房", "大堂", "露台",
        "店铺", "装修", "店内环境", "门店环境", "用餐环境", "环境图", "店门口", "院子",
    ),
    "product": (
        "商品", "产品", "新品", "包装", "礼盒", "开箱", "数码", "手机壳", "耳机", "家电", "家居", "收纳", "护肤品", "面膜", "口红", "香水",
        "彩妆", "饰品", "项链", "耳环", "手链", "戒指", "包包", "玩具", "文具", "手作", "陶瓷", "杯子", "花束", "鲜花", "绿植", "猫粮",
        "狗粮", "宠物用品", "母婴", "电商", "网店", "蜡烛", "香薰", "眼镜", "手表", "球鞋", "运动鞋", "鞋子", "茶叶",
    ),
}

_USAGE = {"xhs": "小红书图文配图", "douyin": "抖音图文配图"}
_EMPTY_SUBJECT = "与商家内容相关的真实场景"
_COMPOSITION = "主体清楚，前景和背景有层次"
_ENDING = "最后停在主体上，保持一秒不动"
_IMAGE_SAFE = "画面里不出现文字、标志、水印和二维码，人物不做正脸特写"
_IMAGE_SAFE_SHORT = "画面里不出现标志、水印和二维码，人物不做正脸特写"
_IMAGE_SAFE_REST = "画面里也不出现水印和二维码"
_VIDEO_SAFE = "画面不出现字幕和任何文字，主体的颜色和形状保持不变"
# 描述里已经说了风格、光线、构图、镜头时，不再补一句可能与它打架的
_STYLED = re.compile(r"插画|手绘|漫画|卡通|水彩|油画|国风|国潮|3D|三维|像素|扁平|海报|矢量|线稿|素描|动漫|二次元|渲染|实拍|照片|摄影|写实", re.I)
_HAS_LIGHT = re.compile(r"光|灯")
_HAS_COMPOSITION = re.compile(r"俯视|俯拍|平视|仰拍|特写|近景|中景|全景|远景|构图|留白|机位|视角")
_HAS_CAMERA = re.compile(r"镜头|推近|推进|拉远|横移|平移|跟拍|环绕|机位|手持|航拍|一镜到底")
_TRAILING = "。.；;，,、：: \t\r\n"


@dataclass(frozen=True)
class Plan:
    """这一次用包里的哪些内容。refs 是装进系统提示的补充文件名，按装入的先后排。"""

    kind: str
    scene: str
    dialect: str
    mode: str
    role: str
    seconds: int
    shots: str
    limit: int
    refs: tuple[str, ...]


def detect_scene(*texts: str, hints: Sequence[str] = ()) -> str:
    """按关键词判断场景。texts 是商家这一次写的话，hints 是行业、主营、选题这些旁证；都对不上时是 generic。"""
    text = _norm(" ".join(str(item or "") for item in texts))
    hint = _norm(" ".join(str(item or "") for item in hints))
    best, best_score = "generic", 0
    for scene in SCENES:
        words = _SCENE_WORDS.get(scene, ())
        score = 3 * sum(1 for word in words if word in text) + sum(1 for word in words if word in hint)
        if score > best_score:
            best, best_score = scene, score
    return best


def dialect_of(kind: str, model: str) -> str:
    """目标模型的写法。model 是服务商侧的型号名；认不出来的都按通用模型写。"""
    name = (model or "").lower()
    if kind == "video":
        return "seedance" if "seedance" in name else "generic"
    return "seedream" if "seedream" in name else "generic"


def make_plan(
    kind: str,
    text: str = "",
    *,
    mode: str = "",
    model: str = "",
    seconds: int = 0,
    role: str = "",
    hints: Sequence[str] = (),
    limit: int = 0,
) -> Plan:
    """定下这一次的场景、写法、生成方式、镜头数量和字数上限。认不出的取值都退到默认，不报错。"""
    kind = "video" if kind == "video" else "image"
    pack = load_pack(kind)
    scene = detect_scene(text, hints=hints)
    dialect = dialect_of(kind, model)
    if pack.ref(f"dialect-{dialect}") is None:
        dialect = "generic"
    mode = mode if mode in MODES[kind] else MODES[kind][0]
    role = role if role in ROLES[kind] else ""
    seconds = max(0, int(seconds or 0)) if kind == "video" else 0
    shots = _shot_range(seconds) if kind == "video" else ""
    cap = _limit(kind, seconds, role)
    # 生成方式放在最后：它的要求优先于前面的写法。改图和首尾帧由图片决定主体和场景，不再装场景的要点
    scene_ref = "" if mode in _NO_SCENE_MODES else f"scene-{scene}"
    names = (f"dialect-{dialect}", f"role-{role}", scene_ref, f"mode-{mode}")
    return Plan(
        kind=kind,
        scene=scene,
        dialect=dialect,
        mode=mode,
        role=role,
        seconds=seconds,
        shots=shots,
        limit=min(limit, cap) if limit > 0 else cap,
        refs=tuple(name for name in names if pack.ref(name) is not None),
    )


def system_prompt(plan: Plan) -> str:
    """skill 的主体加上这一次挑中的补充，原样拼起来。里面没有任何商家写的内容。"""
    pack = load_pack(plan.kind)
    return "\n\n".join([pack.skill.body, *(pack.refs[name].body for name in plan.refs)])


def task_params(plan: Plan) -> dict:
    """放进【任务参数】的那几项。"""
    params: dict = {"mode": plan.mode, "scene": load_pack(plan.kind).scene(plan.scene).get("title"), "limit": plan.limit}
    if plan.kind == "video":
        params["shots"] = plan.shots
    return params


def scene_tips(kind: str, scene: str) -> str:
    """某个场景的要点，嵌进别的提示词里用；通用场景没有额外的要点，返回空字符串。"""
    if scene not in SCENES or scene == "generic":
        return ""
    doc = load_pack(kind).scene(scene)
    return f"这一条的内容属于「{doc.get('title')}」，画面另外注意：\n{doc.tips}\n"


def inline_rules(kind: str, scene: str = "") -> str:
    """写图文、写分镜脚本时用的画面描述写法；给了场景就接上那个场景的要点。"""
    rules = load_pack(kind).refs["inline"].body
    tips = scene_tips(kind, scene)
    return f"{rules}\n{tips}" if tips else rules


def compose(plan: Plan, subject: str, *, context: str = "", platform: str = "") -> str:
    """不调模型，把一段画面描述按 skill 的结构补成可以提交的提示词。

    描述本身原样保留；补的只有：用途、参考图的用法、构图或镜头、光线、收尾、声音和安全要求。
    描述里已经说到的那一项不再补。超过字数上限时先去掉可有可无的补充，还放不下才截短描述。
    """
    pack = load_pack(plan.kind)
    subject = _sentence(subject) or _EMPTY_SUBJECT
    lead = lead_line(plan)
    # 带了参考图时，主体长什么样、光线怎样由图决定：不按场景去补光线和镜头，免得和图对不上
    with_ref = bool(lead)
    scene = pack.scene("generic" if with_ref else plan.scene)
    # 每一项：（文字，重要程度）。0 必须留，数字越大越先被去掉，-1 是描述本身（最后才截）
    if plan.kind == "image":
        role = pack.ref(f"role-{plan.role}") if plan.role else None
        style = "" if with_ref or _STYLED.search(subject) else "实拍质感的照片"
        head = "，".join(part for part in (_USAGE.get(platform, ""), style) if part)
        framing = role.get("fallback") if role else ""
        if plan.role != "cover" and _HAS_COMPOSITION.search(subject):
            framing = ""
        elif not framing:
            framing = _COMPOSITION
        light = "" if with_ref or _HAS_LIGHT.search(subject) else scene.get("fallback")
        # 描述里已经说过不要文字、不拍正脸的，不再重复那半句
        safe = _IMAGE_SAFE
        if "文字" in subject and re.search(r"不出现|没有|不要|不带", subject):
            safe = _IMAGE_SAFE_REST if "正脸" in subject else _IMAGE_SAFE_SHORT
        parts = [(head, 0), (lead, 0), (subject, -1), (_sentence(context), 3), (framing, 1), (light, 2), (safe, 0)]
    else:
        sound = sound_line(plan, "generic" if with_ref else plan.scene)
        camera = "" if with_ref or _HAS_CAMERA.search(subject) else scene.get("fallback")
        parts = [(lead, 0), (subject, -1), (_sentence(context), 3), (_shot_line(plan), 0), (camera, 2), (_ENDING, 1)]
        parts += [(sound, 0), (_VIDEO_SAFE, 0)]
    return _join(parts, plan.limit)


def lead_line(plan: Plan) -> str:
    """带参考图的生成方式，正文开头交代参考图怎么用的那一句；不带参考图时是空字符串。"""
    mode = load_pack(plan.kind).ref(f"mode-{plan.mode}")
    return mode.get("lead") if mode else ""


def keep_line(plan: Plan) -> str:
    """带参考图时，交代「主体保持不变」的那一句。"""
    mode = load_pack(plan.kind).ref(f"mode-{plan.mode}")
    return mode.get("keep") if mode else ""


def reminder(plan: Plan) -> str:
    """这一次需要特别提醒起草模型的话（目前只有带参考图的生成方式有），接在任务说明的后面。"""
    mode = load_pack(plan.kind).ref(f"mode-{plan.mode}")
    return mode.get("remind") if mode else ""


def sound_line(plan: Plan, scene: str = "") -> str:
    """视频里交代声音的那一句：只要现场的声音，不要音乐和人声。说法跟着目标模型走，声音的内容跟着场景走。"""
    pack = load_pack(plan.kind)
    dialect = pack.ref(f"dialect-{plan.dialect}") or pack.refs["dialect-generic"]
    return dialect.get("sound").replace("{sound}", pack.scene(scene or plan.scene).get("sound") or "现场的环境声")


def _shot_line(plan: Plan) -> str:
    if plan.role == "shot" or plan.shots not in _SHOT_WORDS:
        return "一个连续镜头，开场就在动作里"
    return f"分成{_SHOT_WORDS[plan.shots]}个镜头，开场就在动作里，每个镜头只做一件事"


def _shot_range(seconds: int) -> str:
    if seconds <= 0:
        return "2-3"
    for top, value in _SHOT_RANGES:
        if seconds <= top:
            return value
    return _SHOT_RANGE_MAX


def _limit(kind: str, seconds: int, role: str) -> int:
    if kind == "image":
        return IMAGE_LIMIT
    if role == "shot":
        return SHOT_LIMIT
    if seconds <= 0:
        return SHOT_LIMIT
    for top, value in _VIDEO_LIMITS:
        if seconds <= top:
            return value
    return _VIDEO_LIMIT_MAX


def _join(parts: list[tuple[str, int]], limit: int) -> str:
    kept = [(text, rank) for text, rank in parts if text]

    def render() -> str:
        return "。".join(text for text, _ in kept) + "。"

    while len(render()) > limit:
        droppable = max((rank for _, rank in kept), default=0)
        if droppable <= 0:
            break
        kept = [(text, rank) for text, rank in kept if rank != droppable]
    over = len(render()) - limit
    if over > 0:
        kept = [(text[: max(1, len(text) - over)].rstrip(_TRAILING) if rank == -1 else text, rank) for text, rank in kept]
    return render()[:limit]


def _sentence(value: str) -> str:
    """收成一句：空白并成一个空格，末尾的标点去掉（拼接时统一加句号）。"""
    return re.sub(r"\s+", " ", str(value or "")).strip().rstrip(_TRAILING)


def _norm(value: str) -> str:
    return unicodedata.normalize("NFKC", value or "").lower()
