"""确定性的帖子和评论。同一关键词每次生成同一批内容。"""

from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone

from mkrunner.reltime import BJ, to_iso

PEOPLE = [
    ("u-1001", "林晓"),
    ("u-1002", "周琪"),
    ("u-1003", "陈舟"),
    ("u-1004", "苏晚"),
    ("u-1005", "何清"),
    ("u-1006", "赵一诺"),
    ("u-1007", "孙澄"),
    ("u-1008", "吴桐"),
    ("u-1009", "郑夏"),
    ("u-1010", "钱越"),
    ("u-1011", "冯宁"),
    ("u-1012", "许安"),
]

ME = {"uid": "me-001", "nickname": "陈麦"}

INTENT = [
    "这个多少钱啊",
    "怎么买，求个链接",
    "求链接，想入手",
    "有没有推荐的型号",
    "在哪买比较靠谱",
]

FILLERS = [
    "哈哈哈哈笑死了",
    "这也太真实了吧",
    "路过围观一下",
    "先标记，回头再看",
    "说得挺有道理",
    "前排占个位置",
    "看完了，写得清楚",
    "不知道说什么好",
    "楼主好会讲故事",
    "笑不活了家人们",
]

LOCS = ["北京", "上海", "广东", "浙江", "四川", None, None, "江苏"]

POST_COUNT = 12
COMMENT_COUNT = 30
PAGE_SIZE = 10


def keyword_key(keyword: str) -> str:
    return hashlib.sha256((keyword or "").encode("utf-8")).hexdigest()[:8]


def person(index: int) -> tuple[str, str]:
    return PEOPLE[index % len(PEOPLE)]


def avatar(base: str, uid: str) -> str:
    return f"{base}/avatar/{uid}.svg"


def user_ref(base: str, uid: str, nickname: str | None = None) -> dict:
    if not nickname:
        for pid, name in PEOPLE:
            if pid == uid:
                nickname = name
                break
        nickname = nickname or uid
    return {
        "platform_uid": uid,
        "nickname": nickname,
        "avatar_url": avatar(base, uid),
        "extra": {},
    }


def relative_text(moment: datetime, now: datetime) -> str:
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    delta = now - moment
    local = moment.astimezone(BJ)
    now_local = now.astimezone(BJ)
    seconds = delta.total_seconds()
    if seconds < 60:
        return "刚刚"
    if seconds < 3600:
        return f"{max(1, int(seconds // 60))}分钟前"
    if seconds < 86400:
        return f"{max(1, int(seconds // 3600))}小时前"
    days = (now_local.date() - local.date()).days
    if days <= 0:
        return f"{max(1, int(seconds // 3600))}小时前"
    if days == 1:
        return f"昨天 {local:%H:%M}"
    if days == 2:
        return f"前天 {local:%H:%M}"
    if days < 7:
        return f"{days}天前"
    return f"{local:%m-%d}"


def comment_moment(index: int, now: datetime) -> datetime:
    days = (index * 2) % 50
    hours = index % 5
    return now - timedelta(days=days, hours=hours, minutes=(index * 3) % 50)


def posts_for(keyword: str, base: str, now: datetime | None = None) -> list[dict]:
    now = now or datetime.now(timezone.utc)
    key = keyword_key(keyword)
    posts = []
    for i in range(POST_COUNT):
        uid, name = person(i + 1)
        pid = f"p-{key}-{i}"
        published = now - timedelta(days=i + 1, hours=i % 6)
        posts.append(
            {
                "platform_item_id": pid,
                "url": f"{base}/post/{pid}",
                "title": f"{keyword or '话题'} 使用体验分享 {i + 1}",
                "content": f"关于{keyword or '这件事'}的第 {i + 1} 条记录，写下使用了两周后的真实感受。",
                "author_uid": uid,
                "author_name": name,
                "like_count": 8 + i * 3,
                "comment_count": COMMENT_COUNT,
                "published_at": to_iso(published),
                "extra": {"keyword": keyword},
            }
        )
    return posts


FEED_TITLES = [
    "三个容易忽略的细节",
    "新手最常问的问题",
    "用了一个月之后的变化",
    "店里今天的小故事",
    "一张图看明白",
    "老顾客的真实反馈",
    "踩过的坑和补救办法",
]
FEED_PAGE_SIZE = 6
FEED_PAGES = 8


def feed_for(topic: str, page: int, base: str, now: datetime | None = None) -> tuple[list[dict], bool]:
    """推荐流里某个话题的第 page 批内容（每批 6 条，共 8 批），以及后面还有没有。话题为空就是不分话题的推荐。"""
    now = now or datetime.now(timezone.utc)
    page = max(1, int(page))
    if page > FEED_PAGES:
        return [], False
    key = keyword_key("feed:" + (topic or ""))
    label = topic or "推荐"
    posts = []
    for i in range(FEED_PAGE_SIZE):
        number = (page - 1) * FEED_PAGE_SIZE + i
        uid, name = person(number + 2)
        pid = f"f-{key}-{number}"
        published = now - timedelta(hours=number * 3 + 1)
        posts.append(
            {
                "platform_item_id": pid,
                "url": f"{base}/post/{pid}",
                "title": f"{label}｜{FEED_TITLES[number % len(FEED_TITLES)]}（{number + 1}）",
                "content": f"和{label}有关的第 {number + 1} 条内容：说了做法、花费和实际效果，评论区有人在问细节。",
                "author_uid": uid,
                "author_name": name,
                "like_count": 5 + number * 2,
                "comment_count": COMMENT_COUNT,
                "published_at": to_iso(published),
                "extra": {"topic": topic or "", "kind": "video" if number % 4 == 3 else "post"},
            }
        )
    return posts, page < FEED_PAGES


def comments_for(post_id: str, base: str, now: datetime | None = None) -> list[dict]:
    """30 条一级评论，约三分之一是购买意向；每 5 条带一条二级回复。"""
    now = now or datetime.now(timezone.utc)
    rows: list[dict] = []
    for i in range(COMMENT_COUNT):
        uid, name = person(i + 3)
        cid = f"c-{post_id}-{i}"
        if i % 3 == 0:
            content = INTENT[i % len(INTENT)]
        else:
            content = FILLERS[i % len(FILLERS)]
        moment = comment_moment(i, now)
        parent = {
            "platform_comment_id": cid,
            "parent_comment_id": None,
            "user": user_ref(base, uid, name),
            "content": content,
            "created_text": relative_text(moment, now),
            "like_count": i % 7,
            "ip_location": LOCS[i % len(LOCS)],
            "extra": {},
        }
        rows.append(parent)
        if i % 5 == 0:
            ruid, rname = person(i + 8)
            reply_at = moment + timedelta(hours=2)
            reply_text = "同问，我也想看看" if i % 3 == 0 else "哈哈同感，写得挺实在"
            rows.append(
                {
                    "platform_comment_id": f"{cid}-r1",
                    "parent_comment_id": cid,
                    "user": user_ref(base, ruid, rname),
                    "content": reply_text,
                    "created_text": relative_text(reply_at, now),
                    "like_count": 0,
                    "ip_location": LOCS[(i + 1) % len(LOCS)],
                    "extra": {},
                }
            )
    return rows


def page_slice(rows: list, page: int, size: int = PAGE_SIZE) -> tuple[list, bool]:
    page = max(1, page)
    start = (page - 1) * size
    chunk = rows[start : start + size]
    return chunk, start + size < len(rows)
